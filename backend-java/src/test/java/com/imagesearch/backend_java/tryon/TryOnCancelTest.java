package com.imagesearch.backend_java.tryon;

import com.imagesearch.backend_java.auth.common.UserRole;
import com.imagesearch.backend_java.auth.common.UserStatus;
import com.imagesearch.backend_java.auth.entity.User;
import com.imagesearch.backend_java.auth.repository.UserRepository;
import com.imagesearch.backend_java.image.security.ImageUploadSecurityValidator;
import com.imagesearch.backend_java.image.service.MinIOService;
import com.imagesearch.backend_java.tryon.controller.TryOnController;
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
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.amqp.rabbit.core.RabbitTemplate;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.Authentication;
import org.springframework.test.util.ReflectionTestUtils;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;

import java.time.LocalDateTime;
import java.util.Optional;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

@ExtendWith(MockitoExtension.class)
class TryOnCancelTest {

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
        tryOnService = new TryOnService(
                tryOnHistoryRepository,
                userRepository,
                minIOService,
                rabbitTemplate,
                new ImageUploadSecurityValidator()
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
    @DisplayName("POST /tryon/jobs/{jobId}/cancel cancels QUEUED job, purges private inputs, and ignores late COMPLETED results")
    void cancelQueuedTryOnJobAndIgnoreLateResult() throws Exception {
        TryOnHistory job = TryOnHistory.builder()
                .id(10L)
                .jobId("job-cancel-10")
                .userId(1L)
                .personImagePath("tryon/person/p1.jpg")
                .clothImagePath("tryon/cloth/c1.jpg")
                .status(TryOnHistory.STATUS_QUEUED)
                .category("upper")
                .createdAt(LocalDateTime.now())
                .build();

        when(userRepository.findByUsername("alice")).thenReturn(Optional.of(alice));
        when(tryOnHistoryRepository.findByJobId("job-cancel-10")).thenReturn(Optional.of(job));
        when(tryOnHistoryRepository.save(any(TryOnHistory.class))).thenAnswer(inv -> inv.getArgument(0));

        Authentication aliceAuth = new UsernamePasswordAuthenticationToken("alice", "N/A");
        mockMvc.perform(post("/tryon/jobs/job-cancel-10/cancel").principal(aliceAuth))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.success").value(true))
                .andExpect(jsonPath("$.data.status").value("CANCELLED"));

        assertThat(job.getStatus()).isEqualTo(TryOnHistory.STATUS_CANCELLED);
        verify(minIOService).deleteFileSafely("tryon/person/p1.jpg");
        verify(minIOService).deleteFileSafely("tryon/cloth/c1.jpg");

        // Late worker result for cancelled job is ignored and orphaned output is purged
        tryOnResultListener.onTryOnResult(TryOnResultMessage.builder()
                .jobId("job-cancel-10")
                .historyId(10L)
                .status("COMPLETED")
                .resultImagePath("tryon/result/late-res.png")
                .build());

        assertThat(job.getStatus()).isEqualTo(TryOnHistory.STATUS_CANCELLED);
        assertThat(job.getResultImagePath()).isNull();
        verify(minIOService).deleteFileSafely("tryon/result/late-res.png");
    }

    @Test
    @DisplayName("POST /tryon/jobs/{jobId}/cancel enforces ownership, idempotency, and 404")
    void cancelTryOnEnforcesOwnershipAndIdempotency() throws Exception {
        TryOnHistory aliceCompleted = TryOnHistory.builder()
                .id(20L)
                .jobId("job-done-20")
                .userId(1L)
                .status(TryOnHistory.STATUS_COMPLETED)
                .resultImagePath("tryon/result/done.png")
                .category("overall")
                .createdAt(LocalDateTime.now())
                .build();

        when(userRepository.findByUsername("alice")).thenReturn(Optional.of(alice));
        when(userRepository.findByUsername("bob")).thenReturn(Optional.of(bob));
        when(tryOnHistoryRepository.findByJobId("job-done-20")).thenReturn(Optional.of(aliceCompleted));
        when(tryOnHistoryRepository.findByJobId("missing-job")).thenReturn(Optional.empty());
        when(minIOService.getFileUrl("tryon/result/done.png")).thenReturn("https://minio.local/done.png");

        Authentication bobAuth = new UsernamePasswordAuthenticationToken("bob", "N/A");
        mockMvc.perform(post("/tryon/jobs/job-done-20/cancel").principal(bobAuth))
                .andExpect(status().isForbidden())
                .andExpect(jsonPath("$.error.code").value("ACCESS_DENIED"));

        mockMvc.perform(post("/tryon/jobs/missing-job/cancel").principal(bobAuth))
                .andExpect(status().isNotFound())
                .andExpect(jsonPath("$.error.code").value("NOT_FOUND"));

        Authentication aliceAuth = new UsernamePasswordAuthenticationToken("alice", "N/A");
        mockMvc.perform(post("/tryon/jobs/job-done-20/cancel").principal(aliceAuth))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.status").value("COMPLETED"));

        verify(tryOnHistoryRepository, never()).save(any());
    }
}
