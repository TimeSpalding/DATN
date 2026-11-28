package com.imagesearch.backend_java.security;

import com.imagesearch.backend_java.auth.common.UserRole;
import com.imagesearch.backend_java.auth.common.UserStatus;
import com.imagesearch.backend_java.auth.entity.User;
import com.imagesearch.backend_java.auth.repository.UserRepository;
import com.imagesearch.backend_java.image.entity.ImageEntity;
import com.imagesearch.backend_java.image.enums.ImageIndexStatus;
import com.imagesearch.backend_java.image.repository.ImageRepository;
import com.imagesearch.backend_java.image.security.ImageUploadSecurityValidator;
import com.imagesearch.backend_java.image.service.ImageThumbnailService;
import com.imagesearch.backend_java.image.service.MinIOService;
import com.imagesearch.backend_java.search.common.SearchType;
import com.imagesearch.backend_java.search.config.SearchConfig;
import com.imagesearch.backend_java.search.controller.SearchController;
import com.imagesearch.backend_java.search.entity.SearchHistory;
import com.imagesearch.backend_java.search.exception.SearchException;
import com.imagesearch.backend_java.search.exception.SearchExceptionHandler;
import com.imagesearch.backend_java.search.repository.ImageOcrRepository;
import com.imagesearch.backend_java.search.repository.SearchHistoryRepository;
import com.imagesearch.backend_java.search.service.AiEmbeddingClient;
import com.imagesearch.backend_java.search.service.QdrantVectorService;
import com.imagesearch.backend_java.search.service.SearchHistoryService;
import com.imagesearch.backend_java.search.service.SearchService;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.http.HttpStatus;
import org.springframework.mock.web.MockMultipartFile;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;

import java.nio.charset.StandardCharsets;
import java.util.Optional;

import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.Mockito.*;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.multipart;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

@ExtendWith(MockitoExtension.class)
class SearchUploadAndHistoryPrivacyTest {

    @Mock private MinIOService minIOService;
    @Mock private ImageThumbnailService imageThumbnailService;
    @Mock private ImageRepository imageRepository;
    @Mock private ImageOcrRepository imageOcrRepository;
    @Mock private SearchHistoryRepository searchHistoryRepository;
    @Mock private UserRepository userRepository;
    @Mock private AiEmbeddingClient aiEmbeddingClient;
    @Mock private QdrantVectorService qdrantVectorService;

    private MockMvc mockMvc;
    private SearchHistoryService searchHistoryService;

    @BeforeEach
    void setUp() {
        SearchConfig searchConfig = new SearchConfig();
        ImageUploadSecurityValidator validator = new ImageUploadSecurityValidator();
        SearchService searchService = new SearchService(
                minIOService,
                imageThumbnailService,
                imageRepository,
                imageOcrRepository,
                searchHistoryRepository,
                userRepository,
                aiEmbeddingClient,
                qdrantVectorService,
                searchConfig,
                validator
        );
        searchHistoryService = new SearchHistoryService(
                searchHistoryRepository,
                userRepository,
                minIOService,
                imageRepository
        );
        mockMvc = MockMvcBuilders.standaloneSetup(new SearchController(searchService))
                .setControllerAdvice(new SearchExceptionHandler())
                .build();
    }

    @Test
    @DisplayName("POST /search/image blocks MIME-spoofed malicious payload with 415 and skips MinIO/AI")
    void searchImageRejectsSpoofedPayload() throws Exception {
        MockMultipartFile spoofed = new MockMultipartFile(
                "image", "spoofed.jpg", "image/jpeg",
                "PLAIN_TEXT_SPOOFING_IMAGE_JPEG".getBytes(StandardCharsets.UTF_8)
        );

        mockMvc.perform(multipart("/search/image").file(spoofed))
                .andExpect(status().isUnsupportedMediaType())
                .andExpect(jsonPath("$.success").value(false))
                .andExpect(jsonPath("$.error.code").value("INVALID_IMAGE_SIGNATURE"));

        verifyNoInteractions(minIOService, aiEmbeddingClient, qdrantVectorService);
    }

    @Test
    @DisplayName("POST /search/composed propagates security rejection cleanly without wrapping as 500")
    void searchComposedRejectsSvgXssWith415() throws Exception {
        MockMultipartFile svg = new MockMultipartFile(
                "image", "xss.svg", "image/svg+xml",
                "<svg><script>alert(1)</script></svg>".getBytes(StandardCharsets.UTF_8)
        );

        mockMvc.perform(multipart("/search/composed").file(svg).param("text", "blue shirt"))
                .andExpect(status().isUnsupportedMediaType())
                .andExpect(jsonPath("$.success").value(false))
                .andExpect(jsonPath("$.error.code").value("UNSUPPORTED_IMAGE_TYPE"));

        verifyNoInteractions(minIOService, aiEmbeddingClient);
    }

    @Test
    @DisplayName("SearchHistory delete purges transient query image from MinIO and blocks cross-user IDOR")
    void searchHistoryPurgesTransientQueryImageOnlyAndPreventsIdor() {
        User alice = User.builder().id(1L).username("alice").role(UserRole.USER).status(UserStatus.ACTIVE).build();
        User bob = User.builder().id(2L).username("bob").role(UserRole.USER).status(UserStatus.ACTIVE).build();

        SearchHistory aliceQuery = SearchHistory.builder()
                .id(50L)
                .userId(1L)
                .searchType(SearchType.IMAGE_TO_IMAGE)
                .queryImagePath("query-uuid.jpg")
                .queryImageId(100L)
                .build();

        ImageEntity transientImg = ImageEntity.builder()
                .id(100L)
                .storagePath("query-uuid.jpg")
                .thumbnailPath("thumbnails/q.png")
                .indexStatus(null)
                .build();

        // Bob tries to delete Alice's history -> blocked
        when(userRepository.findByUsername("bob")).thenReturn(Optional.of(bob));
        when(searchHistoryRepository.findByIdAndUserId(50L, 2L)).thenReturn(Optional.empty());
        assertThatThrownBy(() -> searchHistoryService.deleteHistory("bob", 50L))
                .isInstanceOf(SearchException.class)
                .extracting("status")
                .isEqualTo(HttpStatus.NOT_FOUND);

        // Alice deletes her own history -> purges unreferenced transient MinIO objects
        when(userRepository.findByUsername("alice")).thenReturn(Optional.of(alice));
        when(searchHistoryRepository.findByIdAndUserId(50L, 1L)).thenReturn(Optional.of(aliceQuery));
        when(searchHistoryRepository.countByQueryImagePath("query-uuid.jpg")).thenReturn(0L);
        when(imageRepository.findByStoragePath("query-uuid.jpg")).thenReturn(Optional.of(transientImg));

        searchHistoryService.deleteHistory("alice", 50L);

        verify(minIOService).deleteFileSafely("query-uuid.jpg");
        verify(minIOService).deleteFileSafely("thumbnails/q.png");

        // Shared catalog image (indexStatus == INDEXED) must NEVER be purged from MinIO
        SearchHistory catalogSearch = SearchHistory.builder()
                .id(51L)
                .userId(1L)
                .searchType(SearchType.IMAGE_TO_IMAGE)
                .queryImagePath("catalog/shirt.jpg")
                .queryImageId(200L)
                .build();
        ImageEntity catalogImg = ImageEntity.builder()
                .id(200L)
                .storagePath("catalog/shirt.jpg")
                .indexStatus(ImageIndexStatus.INDEXED)
                .build();

        when(searchHistoryRepository.findByIdAndUserId(51L, 1L)).thenReturn(Optional.of(catalogSearch));
        when(searchHistoryRepository.countByQueryImagePath("catalog/shirt.jpg")).thenReturn(0L);
        when(imageRepository.findByStoragePath("catalog/shirt.jpg")).thenReturn(Optional.of(catalogImg));

        searchHistoryService.deleteHistory("alice", 51L);
        verify(minIOService, never()).deleteFileSafely("catalog/shirt.jpg");
    }
}
