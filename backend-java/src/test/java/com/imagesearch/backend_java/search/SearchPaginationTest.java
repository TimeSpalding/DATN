package com.imagesearch.backend_java.search;

import com.imagesearch.backend_java.auth.repository.UserRepository;
import com.imagesearch.backend_java.image.entity.ImageEntity;
import com.imagesearch.backend_java.image.repository.ImageRepository;
import com.imagesearch.backend_java.image.security.ImageUploadSecurityValidator;
import com.imagesearch.backend_java.image.service.ImageThumbnailService;
import com.imagesearch.backend_java.image.service.MinIOService;
import com.imagesearch.backend_java.search.config.SearchConfig;
import com.imagesearch.backend_java.search.controller.SearchController;
import com.imagesearch.backend_java.search.dto.request.ComposedEmbeddingRequest;
import com.imagesearch.backend_java.search.dto.response.ImageSearchResponse;
import com.imagesearch.backend_java.search.dto.response.TextSearchResponse;
import com.imagesearch.backend_java.search.entity.ImageOcr;
import com.imagesearch.backend_java.search.entity.SearchHistory;
import com.imagesearch.backend_java.search.exception.SearchException;
import com.imagesearch.backend_java.search.exception.SearchExceptionHandler;
import com.imagesearch.backend_java.search.repository.ImageOcrRepository;
import com.imagesearch.backend_java.search.repository.SearchHistoryRepository;
import com.imagesearch.backend_java.search.service.AiEmbeddingClient;
import com.imagesearch.backend_java.search.service.QdrantVectorService;
import com.imagesearch.backend_java.search.service.SearchService;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.PageImpl;
import org.springframework.data.domain.PageRequest;
import org.springframework.http.HttpStatus;
import org.springframework.mock.web.MockMultipartFile;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;

import javax.imageio.ImageIO;
import java.awt.image.BufferedImage;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.util.ArrayList;
import java.util.Collection;
import java.util.List;
import java.util.Optional;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.ArgumentMatchers.isNull;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

@ExtendWith(MockitoExtension.class)
class SearchPaginationTest {

    @Mock private MinIOService minIOService;
    @Mock private ImageThumbnailService imageThumbnailService;
    @Mock private ImageRepository imageRepository;
    @Mock private ImageOcrRepository imageOcrRepository;
    @Mock private SearchHistoryRepository searchHistoryRepository;
    @Mock private UserRepository userRepository;
    @Mock private AiEmbeddingClient aiEmbeddingClient;
    @Mock private QdrantVectorService qdrantVectorService;

    private SearchConfig searchConfig;
    private SearchService searchService;
    private MockMvc mockMvc;

    @BeforeEach
    void setUp() {
        searchConfig = new SearchConfig();
        searchConfig.validateBounds();
        ImageUploadSecurityValidator validator = new ImageUploadSecurityValidator();
        searchService = new SearchService(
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
        mockMvc = MockMvcBuilders.standaloneSetup(new SearchController(searchService))
                .setControllerAdvice(new SearchExceptionHandler())
                .build();
    }

    private static List<AiEmbeddingClient.RankedItem> rankedItems(long startId, int count) {
        List<AiEmbeddingClient.RankedItem> items = new ArrayList<>(count);
        for (int i = 0; i < count; i++) {
            AiEmbeddingClient.RankedItem item = new AiEmbeddingClient.RankedItem();
            item.setImageId(startId + i);
            item.setScore(0.95f - (i * 0.001f));
            items.add(item);
        }
        return items;
    }

    private static List<ImageEntity> imageEntitiesForIds(Collection<Long> ids) {
        return ids.stream()
                .map(id -> ImageEntity.builder()
                        .id(id)
                        .originalFileName("item_" + id + ".jpg")
                        .storagePath("catalog/item_" + id + ".jpg")
                        .mimeType("image/jpeg")
                        .width(640)
                        .height(800)
                        .deleted(false)
                        .build())
                .toList();
    }

    private static byte[] createValidPngBytes() throws IOException {
        BufferedImage img = new BufferedImage(8, 8, BufferedImage.TYPE_INT_RGB);
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        ImageIO.write(img, "png", out);
        return out.toByteArray();
    }

    @Test
    @DisplayName("searchByText semantic maps 1-based page to 0-based page, requests offset = page * pageSize, and hydrates <= pageSize rows")
    void searchByTextSemanticPaginationAndBoundedHydration() throws IOException {
        AiEmbeddingClient.TextSearchResult aiResult = new AiEmbeddingClient.TextSearchResult();
        aiResult.setResults(rankedItems(201L, 20));
        aiResult.setTotalElements(45L);
        aiResult.setOffset(20);

        when(aiEmbeddingClient.searchByText("áo sơ mi", 500, 20, 20)).thenReturn(aiResult);
        when(imageRepository.findAllByIdInAndDeletedFalse(any()))
                .thenAnswer(inv -> imageEntitiesForIds(inv.getArgument(0)));

        // Request page=2 (1-based) -> internal 0-based page=1, offset=20
        TextSearchResponse resp = searchService.searchByText("áo sơ mi", "semantic", "alice", null, 2, 20);

        verify(aiEmbeddingClient).searchByText("áo sơ mi", 500, 20, 20);
        verify(searchHistoryRepository, never()).save(any());

        @SuppressWarnings("unchecked")
        ArgumentCaptor<Collection<Long>> idsCaptor = ArgumentCaptor.forClass(Collection.class);
        verify(imageRepository).findAllByIdInAndDeletedFalse(idsCaptor.capture());
        assertThat(idsCaptor.getValue()).hasSize(20);

        assertThat(resp.getPage()).isEqualTo(1);
        assertThat(resp.getSize()).isEqualTo(20);
        assertThat(resp.getTotalElements()).isEqualTo(45L);
        assertThat(resp.getTotalPages()).isEqualTo(3);
        assertThat(resp.isFirst()).isFalse();
        assertThat(resp.isLast()).isFalse();
        assertThat(resp.getResults()).hasSize(20);
        assertThat(resp.getResults().get(0).getImageId()).isEqualTo(201L);
        assertThat(resp.getResults().get(0).getRankPosition()).isEqualTo(21);
        assertThat(resp.getResults().get(19).getRankPosition()).isEqualTo(40);
    }

    @Test
    @DisplayName("searchByText page=1 saves history once and returns first=true, last=false; final page returns last=true")
    void searchByTextFirstAndLastFlags() throws IOException {
        AiEmbeddingClient.TextSearchResult page1Result = new AiEmbeddingClient.TextSearchResult();
        page1Result.setResults(rankedItems(1L, 20));
        page1Result.setTotalElements(45L);
        page1Result.setOffset(0);

        when(aiEmbeddingClient.searchByText("váy hoa", 500, 0, 20)).thenReturn(page1Result);
        when(imageRepository.findAllByIdInAndDeletedFalse(any()))
                .thenAnswer(inv -> imageEntitiesForIds(inv.getArgument(0)));
        when(searchHistoryRepository.save(any())).thenAnswer(inv -> {
            SearchHistory h = inv.getArgument(0);
            h.setId(77L);
            return h;
        });

        TextSearchResponse firstPage = searchService.searchByText("váy hoa", "semantic", null, null, 1, 20);
        assertThat(firstPage.getSearchId()).isEqualTo(77L);
        assertThat(firstPage.getPage()).isEqualTo(0);
        assertThat(firstPage.isFirst()).isTrue();
        assertThat(firstPage.isLast()).isFalse();
        assertThat(firstPage.getTotalPages()).isEqualTo(3);

        AiEmbeddingClient.TextSearchResult page3Result = new AiEmbeddingClient.TextSearchResult();
        page3Result.setResults(rankedItems(41L, 5));
        page3Result.setTotalElements(45L);
        page3Result.setOffset(40);
        when(aiEmbeddingClient.searchByText("váy hoa", 500, 40, 20)).thenReturn(page3Result);

        TextSearchResponse lastPage = searchService.searchByText("váy hoa", "semantic", null, null, 3, 20);
        assertThat(lastPage.getPage()).isEqualTo(2);
        assertThat(lastPage.isFirst()).isFalse();
        assertThat(lastPage.isLast()).isTrue();
        assertThat(lastPage.getResults()).hasSize(5);
        assertThat(lastPage.getResults().get(0).getRankPosition()).isEqualTo(41);
    }

    @Test
    @DisplayName("searchByImage passes offset and pageSize, hydrates <= pageSize rows even if AI returns extra items")
    void searchByImagePaginationAndDefensiveHydrationCap() throws Exception {
        byte[] pngBytes = createValidPngBytes();
        MockMultipartFile file = new MockMultipartFile("image", "query.png", "image/png", pngBytes);

        when(minIOService.uploadBytesWithExtension(any(), eq(".png"), eq("image/png"))).thenReturn("queries/q1.png");
        when(minIOService.getPresignedFileUrl("queries/q1.png")).thenReturn("http://minio/queries/q1.png");
        when(imageThumbnailService.createThumbnail(any(), anyInt(), anyInt(), anyString(), anyString()))
                .thenReturn(new ImageThumbnailService.ThumbnailResult("thumbs/q1.png", 8, 8));
        when(imageRepository.save(any(ImageEntity.class))).thenAnswer(inv -> {
            ImageEntity saved = inv.getArgument(0);
            saved.setId(999L);
            return saved;
        });

        // Simulate oversized AI list (25 items when pageSize=10) -> SearchService must cap hydration to <= 10
        AiEmbeddingClient.ImageSearchResult aiResult = new AiEmbeddingClient.ImageSearchResult();
        aiResult.setResults(rankedItems(1001L, 25));
        aiResult.setTotalElements(120L);
        aiResult.setOffset(30);

        when(aiEmbeddingClient.searchByImage("queries/q1.png", null, 500, 30, 10)).thenReturn(aiResult);
        when(imageRepository.findAllByIdInAndDeletedFalse(any()))
                .thenAnswer(inv -> imageEntitiesForIds(inv.getArgument(0)));

        ImageSearchResponse resp = searchService.searchByImage(file, null, null, 4, 10);

        verify(aiEmbeddingClient).searchByImage("queries/q1.png", null, 500, 30, 10);

        @SuppressWarnings("unchecked")
        ArgumentCaptor<Collection<Long>> idsCaptor = ArgumentCaptor.forClass(Collection.class);
        verify(imageRepository).findAllByIdInAndDeletedFalse(idsCaptor.capture());
        assertThat(idsCaptor.getValue()).hasSizeLessThanOrEqualTo(10);

        assertThat(resp.getPage()).isEqualTo(3);
        assertThat(resp.getSize()).isEqualTo(10);
        assertThat(resp.getTotalElements()).isEqualTo(120L);
        assertThat(resp.getTotalPages()).isEqualTo(12);
        assertThat(resp.isFirst()).isFalse();
        assertThat(resp.isLast()).isFalse();
        assertThat(resp.getResults()).hasSize(10);
        assertThat(resp.getResults().get(0).getRankPosition()).isEqualTo(31);
    }

    @Test
    @DisplayName("searchSimilarImage caps limit to maxSearchLimit=500 and requests offset/pageSize from AiEmbeddingClient")
    void searchSimilarImagePaginationAndLimitCap() throws IOException {
        ImageEntity queryImage = ImageEntity.builder().id(55L).storagePath("catalog/55.jpg").deleted(false).build();
        when(imageRepository.findByIdAndDeletedFalse(55L)).thenReturn(Optional.of(queryImage));

        AiEmbeddingClient.ImageSearchResult aiResult = new AiEmbeddingClient.ImageSearchResult();
        aiResult.setResults(rankedItems(301L, 5));
        aiResult.setTotalElements(25L);
        aiResult.setOffset(20);

        when(aiEmbeddingClient.searchByImageId(55L, 500, 20, 10)).thenReturn(aiResult);
        when(imageRepository.findAllByIdInAndDeletedFalse(any()))
                .thenAnswer(inv -> imageEntitiesForIds(inv.getArgument(0)));

        ImageSearchResponse resp = searchService.searchSimilarImage(55L, null, 9999, 3, 10);

        verify(aiEmbeddingClient).searchByImageId(55L, 500, 20, 10);
        assertThat(resp.getPage()).isEqualTo(2);
        assertThat(resp.getSize()).isEqualTo(10);
        assertThat(resp.getTotalElements()).isEqualTo(25L);
        assertThat(resp.getTotalPages()).isEqualTo(3);
        assertThat(resp.isFirst()).isFalse();
        assertThat(resp.isLast()).isTrue();
        assertThat(resp.getResults()).hasSize(5);
    }

    @Test
    @DisplayName("searchByComposed delegates offset and pageSize to AiEmbeddingClient and hydrates <= pageSize rows")
    void searchByComposedPagination() throws IOException {
        ImageEntity indexed = ImageEntity.builder().id(88L).storagePath("catalog/88.jpg").deleted(false).build();
        when(imageRepository.findByIdAndDeletedFalse(88L)).thenReturn(Optional.of(indexed));
        when(qdrantVectorService.getEmbeddingByPointId(88L)).thenReturn(List.of(0.1f, 0.2f));

        AiEmbeddingClient.ComposedSearchResult aiResult = new AiEmbeddingClient.ComposedSearchResult();
        aiResult.setResults(rankedItems(501L, 15));
        aiResult.setTotalElements(60L);
        aiResult.setOffset(15);

        when(aiEmbeddingClient.getComposedSearchResults(any(ComposedEmbeddingRequest.class), eq(100), eq(15), eq(15), eq(88L)))
                .thenReturn(aiResult);
        when(imageRepository.findAllByIdInAndDeletedFalse(any()))
                .thenAnswer(inv -> imageEntitiesForIds(inv.getArgument(0)));

        ImageSearchResponse resp = searchService.searchByComposed(null, 88L, "màu xanh", 0.6f, null, 100, 2, 15);

        verify(aiEmbeddingClient).getComposedSearchResults(any(ComposedEmbeddingRequest.class), eq(100), eq(15), eq(15), eq(88L));

        @SuppressWarnings("unchecked")
        ArgumentCaptor<Collection<Long>> idsCaptor = ArgumentCaptor.forClass(Collection.class);
        verify(imageRepository).findAllByIdInAndDeletedFalse(idsCaptor.capture());
        assertThat(idsCaptor.getValue()).hasSizeLessThanOrEqualTo(15);

        assertThat(resp.getPage()).isEqualTo(1);
        assertThat(resp.getSize()).isEqualTo(15);
        assertThat(resp.getTotalElements()).isEqualTo(60L);
        assertThat(resp.getTotalPages()).isEqualTo(4);
        assertThat(resp.isFirst()).isFalse();
        assertThat(resp.isLast()).isFalse();
        assertThat(resp.getResults()).hasSize(15);
        assertThat(resp.getResults().get(0).getRankPosition()).isEqualTo(16);
    }

    @Test
    @DisplayName("searchTextOcr delegates PageRequest.of(page, pageSize) to ImageOcrRepository and preserves totalElements")
    void searchTextOcrDelegatesPageableToRepository() {
        List<ImageOcr> ocrContent = List.of(
                ImageOcr.builder().id(1L).imageId(701L).extractedText("NIKE AIR").build(),
                ImageOcr.builder().id(2L).imageId(702L).extractedText("NIKE PRO").build()
        );
        PageRequest expectedPageable = PageRequest.of(2, 10);
        Page<ImageOcr> ocrPage = new PageImpl<>(ocrContent, expectedPageable, 22L);

        when(imageOcrRepository.findByExtractedTextContainingIgnoreCaseOrderByCreatedAtDesc("NIKE", expectedPageable))
                .thenReturn(ocrPage);
        when(imageRepository.findAllByIdInAndDeletedFalse(List.of(701L, 702L)))
                .thenReturn(imageEntitiesForIds(List.of(701L, 702L)));

        // Request 1-based page=3 -> 0-based PageRequest.of(2, 10)
        TextSearchResponse resp = searchService.searchByText("NIKE", "ocr", null, null, 3, 10);

        verify(imageOcrRepository).findByExtractedTextContainingIgnoreCaseOrderByCreatedAtDesc("NIKE", PageRequest.of(2, 10));
        verify(imageRepository).findAllByIdInAndDeletedFalse(List.of(701L, 702L));
        verifyNoInteractions(aiEmbeddingClient);

        assertThat(resp.getPage()).isEqualTo(2);
        assertThat(resp.getSize()).isEqualTo(10);
        assertThat(resp.getTotalElements()).isEqualTo(22L);
        assertThat(resp.getTotalPages()).isEqualTo(3);
        assertThat(resp.isFirst()).isFalse();
        assertThat(resp.isLast()).isTrue();
        assertThat(resp.getResults()).hasSize(2);
        assertThat(resp.getResults().get(0).getRankPosition()).isEqualTo(21);
        assertThat(resp.getResults().get(1).getRankPosition()).isEqualTo(22);
    }

    @Test
    @DisplayName("Rejects invalid pagination bounds (pageSize > 100, pageSize <= 0, page < 0, limit <= 0)")
    void rejectsInvalidPaginationBounds() {
        assertThatThrownBy(() -> searchService.searchByText("áo", "semantic", null, 20, 1, 101))
                .isInstanceOf(SearchException.class)
                .satisfies(ex -> {
                    SearchException se = (SearchException) ex;
                    assertThat(se.getStatus()).isEqualTo(HttpStatus.BAD_REQUEST);
                    assertThat(se.getCode()).isEqualTo("INVALID_PAGE_SIZE");
                });

        assertThatThrownBy(() -> searchService.searchByText("áo", "semantic", null, 20, 1, 0))
                .isInstanceOf(SearchException.class)
                .satisfies(ex -> {
                    SearchException se = (SearchException) ex;
                    assertThat(se.getStatus()).isEqualTo(HttpStatus.BAD_REQUEST);
                    assertThat(se.getCode()).isEqualTo("INVALID_PAGE_SIZE");
                });

        assertThatThrownBy(() -> searchService.searchByText("áo", "semantic", null, 20, -1, 20))
                .isInstanceOf(SearchException.class)
                .satisfies(ex -> {
                    SearchException se = (SearchException) ex;
                    assertThat(se.getStatus()).isEqualTo(HttpStatus.BAD_REQUEST);
                    assertThat(se.getCode()).isEqualTo("INVALID_PAGE");
                });

        assertThatThrownBy(() -> searchService.searchByText("áo", "semantic", null, 0, 1, 20))
                .isInstanceOf(SearchException.class)
                .satisfies(ex -> {
                    SearchException se = (SearchException) ex;
                    assertThat(se.getStatus()).isEqualTo(HttpStatus.BAD_REQUEST);
                    assertThat(se.getCode()).isEqualTo("INVALID_LIMIT");
                });

        verifyNoInteractions(aiEmbeddingClient, imageOcrRepository, imageRepository);
    }

    @Test
    @DisplayName("GET /search/text accepts pageSize and size query params (pageSize takes precedence) and rejects pageSize > 100")
    void controllerSupportsPageSizeAndSizeAliasAndRejectsOutOfBounds() throws Exception {
        AiEmbeddingClient.TextSearchResult aiResult = new AiEmbeddingClient.TextSearchResult();
        aiResult.setResults(rankedItems(1L, 12));
        aiResult.setTotalElements(30L);
        aiResult.setOffset(12);

        when(aiEmbeddingClient.searchByText("dress", 500, 12, 12)).thenReturn(aiResult);
        when(imageRepository.findAllByIdInAndDeletedFalse(any()))
                .thenAnswer(inv -> imageEntitiesForIds(inv.getArgument(0)));

        mockMvc.perform(get("/search/text")
                        .param("q", "dress")
                        .param("mode", "semantic")
                        .param("page", "2")
                        .param("pageSize", "12")
                        .param("size", "50"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.success").value(true))
                .andExpect(jsonPath("$.data.page").value(1))
                .andExpect(jsonPath("$.data.size").value(12))
                .andExpect(jsonPath("$.data.totalElements").value(30))
                .andExpect(jsonPath("$.data.totalPages").value(3));

        mockMvc.perform(get("/search/text")
                        .param("q", "dress")
                        .param("mode", "semantic")
                        .param("page", "1")
                        .param("pageSize", "101"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.success").value(false))
                .andExpect(jsonPath("$.error.code").value("INVALID_PAGE_SIZE"));
    }
}
