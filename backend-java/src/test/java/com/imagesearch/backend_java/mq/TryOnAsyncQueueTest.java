package com.imagesearch.backend_java.mq;

import com.imagesearch.backend_java.auth.common.UserRole;
import com.imagesearch.backend_java.auth.common.UserStatus;
import com.imagesearch.backend_java.auth.entity.User;
import com.imagesearch.backend_java.auth.repository.UserRepository;
import com.imagesearch.backend_java.config.RabbitMQConfig;
import com.imagesearch.backend_java.image.security.ImageUploadSecurityValidator;
import com.imagesearch.backend_java.image.service.MinIOService;
import com.imagesearch.backend_java.tryon.controller.TryOnController;
import com.imagesearch.backend_java.tryon.dto.message.TryOnJobMessage;
import com.imagesearch.backend_java.tryon.dto.message.TryOnResultMessage;
import com.imagesearch.backend_java.tryon.entity.TryOnHistory;
import com.imagesearch.backend_java.tryon.exception.TryOnExceptionHandler;
import com.imagesearch.backend_java.tryon.repository.TryOnHistoryRepository;
import com.imagesearch.backend_java.tryon.service.TryOnResultListener;
import com.imagesearch.backend_java.tryon.service.TryOnService;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.amqp.AmqpException;
import org.springframework.amqp.AmqpRejectAndDontRequeueException;
import org.springframework.amqp.rabbit.core.RabbitTemplate;
import org.springframework.mock.web.MockMultipartFile;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.Authentication;
import org.springframework.test.util.ReflectionTestUtils;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;

import org.springframework.transaction.support.TransactionSynchronization;
import org.springframework.transaction.support.TransactionSynchronizationManager;

import javax.imageio.ImageIO;
import java.awt.image.BufferedImage;
import java.io.ByteArrayOutputStream;
import java.lang.reflect.Field;
import java.nio.charset.StandardCharsets;
import java.time.LocalDateTime;
import java.util.Arrays;
import java.util.List;
import java.util.Optional;
import java.util.concurrent.atomic.AtomicReference;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.*;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.multipart;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

@ExtendWith(MockitoExtension.class)
class TryOnAsyncQueueTest {

    @Mock
    private TryOnHistoryRepository tryOnHistoryRepository;

    @Mock
    private UserRepository userRepository;

    @Mock
    private MinIOService minIOService;

    @Mock
    private RabbitTemplate rabbitTemplate;

    private TryOnService tryOnService;
    private TryOnResultListener tryOnResultListener;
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

        tryOnResultListener = new TryOnResultListener(tryOnHistoryRepository, minIOService);

        mockMvc = MockMvcBuilders.standaloneSetup(new TryOnController(tryOnService))
                .setControllerAdvice(new TryOnExceptionHandler())
                .build();

        alice = User.builder().id(1L).username("alice").role(UserRole.USER).status(UserStatus.ACTIVE).build();
        bob = User.builder().id(2L).username("bob").role(UserRole.USER).status(UserStatus.ACTIVE).build();
    }

    @Test
    @DisplayName("TryOnService no longer holds any RestTemplate field")
    void tryOnServiceDoesNotDependOnRestTemplate() {
        List<String> fieldTypeNames = Arrays.stream(TryOnService.class.getDeclaredFields())
                .map(Field::getType)
                .map(Class::getName)
                .toList();
        assertThat(fieldTypeNames).noneMatch(name -> name.contains("RestTemplate"));
    }

    @Test
    @DisplayName("POST /tryon validates images, uploads to MinIO, saves QUEUED history, publishes TryOnJobMessage, returns 202, and completes via listener + GET /tryon/jobs/{jobId}")
    void fullAsyncTryOnLifecycleFromEnqueueToCompletion() throws Exception {
        MockMultipartFile personFile = new MockMultipartFile(
                "person_image", "person.jpg", "image/jpeg", createValidJpeg()
        );
        MockMultipartFile clothFile = new MockMultipartFile(
                "cloth_image", "cloth.jpg", "image/jpeg", createValidJpeg()
        );
        Authentication aliceAuth = new UsernamePasswordAuthenticationToken("alice", "N/A");

        AtomicReference<TryOnHistory> storedHistory = new AtomicReference<>();
        when(userRepository.findByUsername("alice")).thenReturn(Optional.of(alice));
        when(tryOnHistoryRepository.save(any(TryOnHistory.class))).thenAnswer(inv -> {
            TryOnHistory h = inv.getArgument(0);
            if (h.getId() == null) {
                h.setId(101L);
            }
            if (h.getCreatedAt() == null) {
                h.setCreatedAt(LocalDateTime.now());
            }
            storedHistory.set(h);
            return h;
        });

        MvcResult postResult = mockMvc.perform(multipart("/tryon")
                        .file(personFile)
                        .file(clothFile)
                        .param("category", "upper")
                        .principal(aliceAuth))
                .andExpect(status().isAccepted())
                .andExpect(jsonPath("$.success").value(true))
                .andExpect(jsonPath("$.data.historyId").value(101))
                .andExpect(jsonPath("$.data.status").value("QUEUED"))
                .andExpect(jsonPath("$.data.category").value("upper"))
                .andExpect(jsonPath("$.data.jobId").isNotEmpty())
                .andExpect(jsonPath("$.data.resultImageUrl").doesNotExist())
                .andReturn();

        verify(minIOService, times(2)).uploadBytes(any(byte[].class), anyString(), eq("image/jpeg"));

        ArgumentCaptor<TryOnJobMessage> msgCaptor = ArgumentCaptor.forClass(TryOnJobMessage.class);
        verify(rabbitTemplate).convertAndSend(
                eq(RabbitMQConfig.AI_EXCHANGE),
                eq(RabbitMQConfig.TRYON_REQUEST_ROUTING_KEY),
                msgCaptor.capture()
        );

        TryOnJobMessage published = msgCaptor.getValue();
        TryOnHistory saved = storedHistory.get();
        assertThat(saved).isNotNull();
        assertThat(saved.getStatus()).isEqualTo(TryOnHistory.STATUS_QUEUED);
        assertThat(saved.getResultImagePath()).isNull();
        assertThat(published.getJobId()).isEqualTo(saved.getJobId());
        assertThat(published.getHistoryId()).isEqualTo(101L);
        assertThat(published.getUserId()).isEqualTo(1L);
        assertThat(published.getPersonImagePath()).startsWith("tryon/person/");
        assertThat(published.getClothImagePath()).startsWith("tryon/cloth/");
        assertThat(published.getCategory()).isEqualTo("upper");
        assertThat(published.getSeed()).isEqualTo(42);
        assertThat(published.getSteps()).isEqualTo(12);
        assertThat(published.getGuidanceScale()).isEqualTo(2.5);
        assertThat(published.getMaskMode()).isEqualTo("baseline");
        assertThat(postResult.getResponse().getContentAsString()).contains(published.getJobId());

        when(tryOnHistoryRepository.findByJobId(published.getJobId())).thenAnswer(inv -> Optional.of(storedHistory.get()));
        when(minIOService.getFileUrl("tryon/result/res-101.png")).thenReturn("https://minio.local/images/tryon/result/res-101.png");

        // Poll before completion -> QUEUED
        mockMvc.perform(get("/tryon/jobs/" + published.getJobId()).principal(aliceAuth))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.jobId").value(published.getJobId()))
                .andExpect(jsonPath("$.data.status").value("QUEUED"))
                .andExpect(jsonPath("$.data.resultImageUrl").doesNotExist());

        // Worker sends PROCESSING -> COMPLETED
        tryOnResultListener.onTryOnResult(TryOnResultMessage.builder()
                .jobId(published.getJobId())
                .historyId(101L)
                .status("PROCESSING")
                .build());
        assertThat(storedHistory.get().getStatus()).isEqualTo(TryOnHistory.STATUS_PROCESSING);

        tryOnResultListener.onTryOnResult(TryOnResultMessage.builder()
                .jobId(published.getJobId())
                .historyId(101L)
                .status("COMPLETED")
                .resultImagePath("tryon/result/res-101.png")
                .processingTimeMs(14250L)
                .build());

        // Poll after completion -> COMPLETED with resultImageUrl
        mockMvc.perform(get("/tryon/jobs/" + published.getJobId()).principal(aliceAuth))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.status").value("COMPLETED"))
                .andExpect(jsonPath("$.data.resultImageUrl").value("https://minio.local/images/tryon/result/res-101.png"))
                .andExpect(jsonPath("$.data.processingTimeMs").value(14250));

        // Duplicate delivery idempotency: already COMPLETED must not overwrite
        int savesBeforeDuplicate = mockingDetails(tryOnHistoryRepository).getInvocations().size();
        tryOnResultListener.onTryOnResult(TryOnResultMessage.builder()
                .jobId(published.getJobId())
                .historyId(101L)
                .status("FAILED")
                .errorMessage("late duplicate failure")
                .build());
        assertThat(storedHistory.get().getStatus()).isEqualTo(TryOnHistory.STATUS_COMPLETED);
        assertThat(storedHistory.get().getResultImagePath()).isEqualTo("tryon/result/res-101.png");
        assertThat(mockingDetails(tryOnHistoryRepository).getInvocations().size()).isEqualTo(savesBeforeDuplicate + 1);
    }

    @Test
    @DisplayName("POST /tryon returns 503 AI_QUEUE_UNAVAILABLE, marks history FAILED, and cleans MinIO when RabbitMQ publish fails")
    void publishFailureMarksHistoryFailedAndPurgesUploadedImages() throws Exception {
        MockMultipartFile personFile = new MockMultipartFile(
                "person_image", "person.jpg", "image/jpeg", createValidJpeg()
        );
        MockMultipartFile clothFile = new MockMultipartFile(
                "cloth_image", "cloth.jpg", "image/jpeg", createValidJpeg()
        );
        Authentication aliceAuth = new UsernamePasswordAuthenticationToken("alice", "N/A");

        AtomicReference<TryOnHistory> storedHistory = new AtomicReference<>();
        when(userRepository.findByUsername("alice")).thenReturn(Optional.of(alice));
        when(tryOnHistoryRepository.save(any(TryOnHistory.class))).thenAnswer(inv -> {
            TryOnHistory h = inv.getArgument(0);
            if (h.getId() == null) {
                h.setId(202L);
            }
            storedHistory.set(h);
            return h;
        });
        doThrow(new AmqpException("broker down")).when(rabbitTemplate)
                .convertAndSend(eq(RabbitMQConfig.AI_EXCHANGE), eq(RabbitMQConfig.TRYON_REQUEST_ROUTING_KEY), any(Object.class));

        mockMvc.perform(multipart("/tryon")
                        .file(personFile)
                        .file(clothFile)
                        .param("category", "overall")
                        .principal(aliceAuth))
                .andExpect(status().isServiceUnavailable())
                .andExpect(jsonPath("$.success").value(false))
                .andExpect(jsonPath("$.error.code").value("AI_QUEUE_UNAVAILABLE"));

        TryOnHistory saved = storedHistory.get();
        assertThat(saved.getStatus()).isEqualTo(TryOnHistory.STATUS_FAILED);
        assertThat(saved.getErrorMessage()).isEqualTo("Failed to enqueue try-on job");
        verify(minIOService).deleteFileSafely(saved.getPersonImagePath());
        verify(minIOService).deleteFileSafely(saved.getClothImagePath());
    }

    @Test
    @DisplayName("GET /tryon/jobs/{jobId} blocks cross-user IDOR with 403 ACCESS_DENIED and returns 404 when missing")
    void getJobStatusEnforcesOwnerIdorAndNotFound() throws Exception {
        TryOnHistory aliceJob = TryOnHistory.builder()
                .id(303L)
                .jobId("job-alice-303")
                .userId(1L)
                .status(TryOnHistory.STATUS_QUEUED)
                .category("upper")
                .createdAt(LocalDateTime.now())
                .build();

        when(userRepository.findByUsername("bob")).thenReturn(Optional.of(bob));
        when(tryOnHistoryRepository.findByJobId("job-alice-303")).thenReturn(Optional.of(aliceJob));
        when(tryOnHistoryRepository.findByJobId("missing-job")).thenReturn(Optional.empty());

        Authentication bobAuth = new UsernamePasswordAuthenticationToken("bob", "N/A");

        mockMvc.perform(get("/tryon/jobs/job-alice-303").principal(bobAuth))
                .andExpect(status().isForbidden())
                .andExpect(jsonPath("$.success").value(false))
                .andExpect(jsonPath("$.error.code").value("ACCESS_DENIED"));

        mockMvc.perform(get("/tryon/jobs/missing-job").principal(bobAuth))
                .andExpect(status().isNotFound())
                .andExpect(jsonPath("$.success").value(false))
                .andExpect(jsonPath("$.error.code").value("NOT_FOUND"));
    }

    @Test
    @DisplayName("TryOnResultListener purges orphaned MinIO result if history deleted in-flight and rejects malformed messages to DLQ")
    void listenerHandlesOrphanedResultsAndMalformedPayloads() {
        when(tryOnHistoryRepository.findByJobId("deleted-job")).thenReturn(Optional.empty());

        tryOnResultListener.onTryOnResult(TryOnResultMessage.builder()
                .jobId("deleted-job")
                .status("COMPLETED")
                .resultImagePath("tryon/result/orphan.png")
                .build());

        verify(minIOService).deleteFileSafely("tryon/result/orphan.png");
        verify(tryOnHistoryRepository, never()).save(any());

        assertThatThrownBy(() -> tryOnResultListener.onTryOnResult(TryOnResultMessage.builder().jobId("  ").build()))
                .isInstanceOf(AmqpRejectAndDontRequeueException.class);
    }

    @Test
    @DisplayName("Scheduled stale job reaper marks hung QUEUED/PROCESSING jobs as FAILED")
    void staleJobReaperMarksTimedOutJobsAsFailed() {
        TryOnHistory staleJob = TryOnHistory.builder()
                .id(404L)
                .jobId("stale-404")
                .userId(1L)
                .status(TryOnHistory.STATUS_PROCESSING)
                .createdAt(LocalDateTime.now().minusMinutes(25))
                .build();

        when(tryOnHistoryRepository.findStaleActiveJobs(
                eq(List.of(TryOnHistory.STATUS_QUEUED, TryOnHistory.STATUS_PROCESSING)),
                any(LocalDateTime.class)))
                .thenReturn(List.of(staleJob));

        tryOnService.failStaleActiveJobs();

        assertThat(staleJob.getStatus()).isEqualTo(TryOnHistory.STATUS_FAILED);
        assertThat(staleJob.getErrorMessage()).isEqualTo("Try-on job timed out");
        verify(tryOnHistoryRepository).saveAll(List.of(staleJob));
    }

    @Test
    @DisplayName("POST /tryon rejects invalid image/category before MinIO/DB/MQ and defers publish until transaction commit")
    void validationRejectionAndAfterCommitPublishOrdering() throws Exception {
        MockMultipartFile spoofed = new MockMultipartFile(
                "person_image", "bad.jpg", "image/jpeg", "NOT_AN_IMAGE".getBytes(StandardCharsets.UTF_8)
        );
        MockMultipartFile validCloth = new MockMultipartFile(
                "cloth_image", "cloth.jpg", "image/jpeg", createValidJpeg()
        );
        Authentication aliceAuth = new UsernamePasswordAuthenticationToken("alice", "N/A");

        mockMvc.perform(multipart("/tryon")
                        .file(spoofed)
                        .file(validCloth)
                        .param("category", "upper")
                        .principal(aliceAuth))
                .andExpect(status().isUnsupportedMediaType());

        mockMvc.perform(multipart("/tryon")
                        .file(new MockMultipartFile("person_image", "p.jpg", "image/jpeg", createValidJpeg()))
                        .file(validCloth)
                        .param("category", "invalid_cat")
                        .principal(aliceAuth))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.error.code").value("INVALID_CATEGORY"));

        verifyNoInteractions(minIOService, tryOnHistoryRepository, rabbitTemplate);

        // Verify TransactionSynchronization defers RabbitMQ publish until afterCommit
        when(userRepository.findByUsername("alice")).thenReturn(Optional.of(alice));
        when(tryOnHistoryRepository.save(any(TryOnHistory.class))).thenAnswer(inv -> {
            TryOnHistory h = inv.getArgument(0);
            if (h.getId() == null) h.setId(505L);
            return h;
        });

        TransactionSynchronizationManager.initSynchronization();
        try {
            tryOnService.requestTryOn(
                    "alice",
                    new MockMultipartFile("person_image", "p.jpg", "image/jpeg", createValidJpeg()),
                    new MockMultipartFile("cloth_image", "c.jpg", "image/jpeg", createValidJpeg()),
                    "upper"
            );
            verify(tryOnHistoryRepository).save(any(TryOnHistory.class));
            verifyNoInteractions(rabbitTemplate);

            for (TransactionSynchronization sync : TransactionSynchronizationManager.getSynchronizations()) {
                sync.afterCommit();
            }
            verify(rabbitTemplate).convertAndSend(
                    eq(RabbitMQConfig.AI_EXCHANGE),
                    eq(RabbitMQConfig.TRYON_REQUEST_ROUTING_KEY),
                    any(TryOnJobMessage.class)
            );
        } finally {
            TransactionSynchronizationManager.clearSynchronization();
        }
    }

    @Test
    @DisplayName("TryOnResultListener marks FAILED job with errorMessage and preserves idempotency on duplicate delivery")
    void listenerMarksFailedJobAndIgnoresDuplicateDelivery() throws Exception {
        TryOnHistory history = TryOnHistory.builder()
                .id(606L)
                .jobId("job-fail-606")
                .userId(1L)
                .status(TryOnHistory.STATUS_QUEUED)
                .category("upper")
                .createdAt(LocalDateTime.now())
                .build();
        when(userRepository.findByUsername("alice")).thenReturn(Optional.of(alice));
        when(tryOnHistoryRepository.findByJobId("job-fail-606")).thenReturn(Optional.of(history));

        tryOnResultListener.onTryOnResult(TryOnResultMessage.builder()
                .jobId("job-fail-606")
                .historyId(606L)
                .status("FAILED")
                .errorCode("CATVTON_TIMEOUT")
                .errorMessage("CatVTON service timed out")
                .processingTimeMs(180000L)
                .build());

        assertThat(history.getStatus()).isEqualTo(TryOnHistory.STATUS_FAILED);
        assertThat(history.getErrorMessage()).isEqualTo("CatVTON service timed out");

        Authentication aliceAuth = new UsernamePasswordAuthenticationToken("alice", "N/A");
        mockMvc.perform(get("/tryon/jobs/job-fail-606").principal(aliceAuth))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.status").value("FAILED"))
                .andExpect(jsonPath("$.data.errorMessage").value("CatVTON service timed out"))
                .andExpect(jsonPath("$.data.resultImageUrl").doesNotExist());

        // Duplicate COMPLETED delivery after terminal FAILED must be ignored
        tryOnResultListener.onTryOnResult(TryOnResultMessage.builder()
                .jobId("job-fail-606")
                .historyId(606L)
                .status("COMPLETED")
                .resultImagePath("tryon/result/late.png")
                .build());
        assertThat(history.getStatus()).isEqualTo(TryOnHistory.STATUS_FAILED);
        verify(tryOnHistoryRepository, times(1)).save(history);
    }

    private byte[] createValidJpeg() throws Exception {
        BufferedImage img = new BufferedImage(16, 16, BufferedImage.TYPE_INT_RGB);
        ByteArrayOutputStream baos = new ByteArrayOutputStream();
        ImageIO.write(img, "jpg", baos);
        return baos.toByteArray();
    }
}
