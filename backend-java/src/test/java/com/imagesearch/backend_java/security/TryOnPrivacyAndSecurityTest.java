package com.imagesearch.backend_java.security;

import com.imagesearch.backend_java.auth.common.UserRole;
import com.imagesearch.backend_java.auth.common.UserStatus;
import com.imagesearch.backend_java.auth.entity.User;
import com.imagesearch.backend_java.auth.repository.UserRepository;
import com.imagesearch.backend_java.image.security.ImageUploadSecurityValidator;
import com.imagesearch.backend_java.image.service.MinIOService;
import com.imagesearch.backend_java.tryon.controller.TryOnController;
import com.imagesearch.backend_java.tryon.entity.TryOnHistory;
import com.imagesearch.backend_java.tryon.exception.TryOnException;
import com.imagesearch.backend_java.tryon.exception.TryOnExceptionHandler;
import com.imagesearch.backend_java.tryon.repository.TryOnHistoryRepository;
import com.imagesearch.backend_java.tryon.service.TryOnService;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.amqp.rabbit.core.RabbitTemplate;
import org.springframework.http.HttpStatus;
import org.springframework.mock.web.MockMultipartFile;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.Authentication;
import org.springframework.test.util.ReflectionTestUtils;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;

import javax.imageio.ImageIO;
import java.awt.image.BufferedImage;
import java.io.ByteArrayOutputStream;
import java.nio.charset.StandardCharsets;
import java.time.LocalDateTime;
import java.util.List;
import java.util.Optional;

import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.*;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.delete;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.multipart;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

@ExtendWith(MockitoExtension.class)
class TryOnPrivacyAndSecurityTest {

    @Mock
    private TryOnHistoryRepository tryOnHistoryRepository;

    @Mock
    private UserRepository userRepository;

    @Mock
    private MinIOService minIOService;

    @Mock
    private RabbitTemplate rabbitTemplate;

    private TryOnService tryOnService;
    private MockMvc mockMvc;

    private User alice;
    private User bob;

    @BeforeEach
    void setUp() {
        ImageUploadSecurityValidator validator = new ImageUploadSecurityValidator();
        tryOnService = new TryOnService(
                tryOnHistoryRepository,
                userRepository,
                minIOService,
                rabbitTemplate,
                validator
        );
        ReflectionTestUtils.setField(tryOnService, "retentionDays", 7);
        ReflectionTestUtils.setField(tryOnService, "maxImageSizeBytes", 10L * 1024L * 1024L);
        ReflectionTestUtils.setField(tryOnService, "jobTimeoutMinutes", 10L);

        mockMvc = MockMvcBuilders.standaloneSetup(new TryOnController(tryOnService))
                .setControllerAdvice(new TryOnExceptionHandler())
                .build();

        alice = User.builder().id(1L).username("alice").role(UserRole.USER).status(UserStatus.ACTIVE).build();
        bob = User.builder().id(2L).username("bob").role(UserRole.USER).status(UserStatus.ACTIVE).build();
    }

    @Test
    @DisplayName("POST /tryon returns 415 JSON BaseResponse and aborts before MinIO when malicious file is uploaded")
    void tryOnEndpointRejectsSpoofedMaliciousFileCleanly() throws Exception {
        MockMultipartFile maliciousPerson = new MockMultipartFile(
                "person_image", "spoofed.jpg", "image/jpeg",
                "PLAIN_TEXT_SPOOFING_IMAGE_JPEG".getBytes(StandardCharsets.UTF_8)
        );
        MockMultipartFile validCloth = new MockMultipartFile(
                "cloth_image", "cloth.jpg", "image/jpeg", createValidJpeg()
        );
        Authentication auth = new UsernamePasswordAuthenticationToken("alice", "N/A");

        mockMvc.perform(multipart("/tryon")
                        .file(maliciousPerson)
                        .file(validCloth)
                        .param("category", "upper")
                        .principal(auth))
                .andExpect(status().isUnsupportedMediaType())
                .andExpect(jsonPath("$.success").value(false))
                .andExpect(jsonPath("$.error.code").value("INVALID_IMAGE_SIGNATURE"));

        verifyNoInteractions(minIOService, rabbitTemplate, tryOnHistoryRepository);
    }

    @Test
    @DisplayName("POST /tryon rejects oversized file with 413 PAYLOAD_TOO_LARGE")
    void tryOnEndpointRejectsOversizedFileWith413() throws Exception {
        byte[] huge = new byte[10 * 1024 * 1024 + 5];
        huge[0] = (byte) 0xFF;
        huge[1] = (byte) 0xD8;
        huge[2] = (byte) 0xFF;
        MockMultipartFile hugeFile = new MockMultipartFile("person_image", "huge.jpg", "image/jpeg", huge);
        MockMultipartFile validCloth = new MockMultipartFile("cloth_image", "cloth.jpg", "image/jpeg", createValidJpeg());
        Authentication auth = new UsernamePasswordAuthenticationToken("alice", "N/A");

        mockMvc.perform(multipart("/tryon")
                        .file(hugeFile)
                        .file(validCloth)
                        .param("category", "upper")
                        .principal(auth))
                .andExpect(status().isPayloadTooLarge())
                .andExpect(jsonPath("$.success").value(false))
                .andExpect(jsonPath("$.error.code").value("FILE_TOO_LARGE"));

        verifyNoInteractions(minIOService, rabbitTemplate);
    }

    @Test
    @DisplayName("TC-09: Privacy IDOR protection blocks User B from deleting or reading User A try-on images with 403 Forbidden")
    void idorAttemptIsBlockedWith403Forbidden() throws Exception {
        TryOnHistory aliceRecord = TryOnHistory.builder()
                .id(10L)
                .userId(1L)
                .personImagePath("tryon/person/alice-secret.jpg")
                .clothImagePath("tryon/cloth/alice-cloth.jpg")
                .resultImagePath("tryon/result/alice-res.png")
                .category("upper")
                .createdAt(LocalDateTime.now())
                .build();

        when(userRepository.findByUsername("bob")).thenReturn(Optional.of(bob));
        when(tryOnHistoryRepository.findById(10L)).thenReturn(Optional.of(aliceRecord));

        Authentication bobAuth = new UsernamePasswordAuthenticationToken("bob", "N/A");

        mockMvc.perform(delete("/tryon/history/10").principal(bobAuth))
                .andExpect(status().isForbidden())
                .andExpect(jsonPath("$.success").value(false))
                .andExpect(jsonPath("$.error.code").value("ACCESS_DENIED"));

        mockMvc.perform(get("/tryon/history/10/image/person").principal(bobAuth))
                .andExpect(status().isForbidden())
                .andExpect(jsonPath("$.error.code").value("ACCESS_DENIED"));

        verify(tryOnHistoryRepository, never()).delete(any());
        verify(minIOService, never()).deleteFileSafely(any());
    }

    @Test
    @DisplayName("TC-10: Privacy hard purge deletes all private MinIO tryon/ files when owner deletes history")
    void ownerDeletePurgesPrivateMinioObjects() {
        TryOnHistory aliceRecord = TryOnHistory.builder()
                .id(10L)
                .userId(1L)
                .personImagePath("tryon/person/p1.jpg")
                .clothImagePath("tryon/cloth/c1.jpg")
                .resultImagePath("tryon/result/r1.png")
                .category("upper")
                .createdAt(LocalDateTime.now())
                .build();

        when(userRepository.findByUsername("alice")).thenReturn(Optional.of(alice));
        when(tryOnHistoryRepository.findById(10L)).thenReturn(Optional.of(aliceRecord));

        tryOnService.deleteHistoryItem("alice", 10L);

        verify(minIOService).deleteFileSafely("tryon/person/p1.jpg");
        verify(minIOService).deleteFileSafely("tryon/cloth/c1.jpg");
        verify(minIOService).deleteFileSafely("tryon/result/r1.png");
        verify(tryOnHistoryRepository).delete(aliceRecord);
    }

    @Test
    @DisplayName("Privacy purge preserves shared catalog images if referenced outside tryon/ prefix")
    void deleteHistoryDoesNotDeleteSharedCatalogGarments() {
        TryOnHistory record = TryOnHistory.builder()
                .id(11L)
                .userId(1L)
                .personImagePath("tryon/person/p2.jpg")
                .clothImagePath("catalog/shared-shirt.jpg")
                .resultImagePath("tryon/result/r2.png")
                .build();

        when(userRepository.findByUsername("alice")).thenReturn(Optional.of(alice));
        when(tryOnHistoryRepository.findById(11L)).thenReturn(Optional.of(record));

        tryOnService.deleteHistoryItem("alice", 11L);

        verify(minIOService).deleteFileSafely("tryon/person/p2.jpg");
        verify(minIOService).deleteFileSafely("tryon/result/r2.png");
        verify(minIOService, never()).deleteFileSafely("catalog/shared-shirt.jpg");
    }

    @Test
    @DisplayName("Scheduled retention auto-purge removes expired try-on history and private MinIO photos")
    void scheduledRetentionPurgeCleansExpiredHistory() {
        TryOnHistory expired = TryOnHistory.builder()
                .id(99L)
                .userId(1L)
                .personImagePath("tryon/person/old.jpg")
                .clothImagePath("tryon/cloth/old-cloth.jpg")
                .resultImagePath("tryon/result/old-res.png")
                .createdAt(LocalDateTime.now().minusDays(10))
                .build();

        when(tryOnHistoryRepository.findByCreatedAtBefore(any())).thenReturn(List.of(expired));

        tryOnService.purgeExpiredTryOnHistory();

        verify(minIOService).deleteFileSafely("tryon/person/old.jpg");
        verify(minIOService).deleteFileSafely("tryon/cloth/old-cloth.jpg");
        verify(minIOService).deleteFileSafely("tryon/result/old-res.png");
        verify(tryOnHistoryRepository).deleteAll(List.of(expired));
    }

    @Test
    @DisplayName("POST /tryon returns 202 Accepted with QUEUED status and enqueues job via RabbitMQ")
    void tryOnEndpointReturns202AcceptedAndQueuedStatus() throws Exception {
        MockMultipartFile validPerson = new MockMultipartFile(
                "person_image", "person.jpg", "image/jpeg", createValidJpeg()
        );
        MockMultipartFile validCloth = new MockMultipartFile(
                "cloth_image", "cloth.jpg", "image/jpeg", createValidJpeg()
        );
        when(userRepository.findByUsername("alice")).thenReturn(Optional.of(alice));
        when(tryOnHistoryRepository.save(any(TryOnHistory.class))).thenAnswer(inv -> {
            TryOnHistory h = inv.getArgument(0);
            h.setId(42L);
            h.setCreatedAt(LocalDateTime.now());
            return h;
        });

        Authentication auth = new UsernamePasswordAuthenticationToken("alice", "N/A");
        mockMvc.perform(multipart("/tryon")
                        .file(validPerson)
                        .file(validCloth)
                        .param("category", "upper")
                        .principal(auth))
                .andExpect(status().isAccepted())
                .andExpect(jsonPath("$.success").value(true))
                .andExpect(jsonPath("$.data.status").value("QUEUED"))
                .andExpect(jsonPath("$.data.jobId").isNotEmpty())
                .andExpect(jsonPath("$.data.historyId").value(42));

        verify(rabbitTemplate).convertAndSend(
                eq(com.imagesearch.backend_java.config.RabbitMQConfig.AI_EXCHANGE),
                eq(com.imagesearch.backend_java.config.RabbitMQConfig.TRYON_REQUEST_ROUTING_KEY),
                any(Object.class)
        );
    }

    @Test
    @DisplayName("Missing history record returns 404 NOT_FOUND")
    void missingRecordThrowsNotFound() {
        when(userRepository.findByUsername("alice")).thenReturn(Optional.of(alice));
        when(tryOnHistoryRepository.findById(999L)).thenReturn(Optional.empty());

        assertThatThrownBy(() -> tryOnService.deleteHistoryItem("alice", 999L))
                .isInstanceOf(TryOnException.class)
                .extracting("httpStatus")
                .isEqualTo(HttpStatus.NOT_FOUND);
    }

    private byte[] createValidJpeg() throws Exception {
        BufferedImage img = new BufferedImage(16, 16, BufferedImage.TYPE_INT_RGB);
        ByteArrayOutputStream baos = new ByteArrayOutputStream();
        ImageIO.write(img, "jpg", baos);
        return baos.toByteArray();
    }
}
