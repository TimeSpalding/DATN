package com.imagesearch.backend_java.index;

import com.imagesearch.backend_java.auth.repository.UserRepository;
import com.imagesearch.backend_java.image.entity.ImageEntity;
import com.imagesearch.backend_java.image.enums.ImageIndexStatus;
import com.imagesearch.backend_java.image.repository.ImageRepository;
import com.imagesearch.backend_java.image.service.MinIOService;
import com.imagesearch.backend_java.index.controller.IndexingJobController;
import com.imagesearch.backend_java.index.dto.IndexingJobResponse;
import com.imagesearch.backend_java.index.entity.IndexingJobEntity;
import com.imagesearch.backend_java.index.entity.IndexingJobItemEntity;
import com.imagesearch.backend_java.index.enums.JobStatus;
import com.imagesearch.backend_java.index.enums.JobType;
import com.imagesearch.backend_java.index.exception.IndexingJobNotFoundException;
import com.imagesearch.backend_java.index.exception.InvalidIndexingJobStateException;
import com.imagesearch.backend_java.index.repository.IndexingJobItemRepository;
import com.imagesearch.backend_java.index.repository.IndexingJobRepository;
import com.imagesearch.backend_java.index.service.IndexingJobService;
import com.imagesearch.backend_java.index.service.IndexingJobServiceImpl;
import com.imagesearch.backend_java.index.service.IndexingMqPublisher;
import com.imagesearch.backend_java.search.service.QdrantVectorService;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.amqp.rabbit.core.RabbitTemplate;
import org.springframework.test.util.ReflectionTestUtils;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;

import java.util.List;
import java.util.Optional;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.Mockito.doThrow;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

@ExtendWith(MockitoExtension.class)
class IndexingJobCancelTest {

    @Mock
    private IndexingJobRepository indexingJobRepository;

    @Mock
    private IndexingJobItemRepository indexingJobItemRepository;

    @Mock
    private ImageRepository imageRepository;

    @Mock
    private UserRepository userRepository;

    @Mock
    private QdrantVectorService qdrantVectorService;

    @Mock
    private MinIOService minIOService;

    @Mock
    private RabbitTemplate rabbitTemplate;

    private IndexingJobServiceImpl indexingJobService;

    @BeforeEach
    void setUp() {
        IndexingMqPublisher publisher = new IndexingMqPublisher(rabbitTemplate);
        indexingJobService = new IndexingJobServiceImpl(
                indexingJobRepository,
                indexingJobItemRepository,
                imageRepository,
                userRepository,
                qdrantVectorService,
                minIOService,
                publisher
        );
        ReflectionTestUtils.setField(indexingJobService, "processingTimeoutMinutes", 15L);
        ReflectionTestUtils.setField(indexingJobService, "restoreBatchMaxImages", 50);
        ReflectionTestUtils.setField(indexingJobService, "restoreBatchWindowSeconds", 120L);
    }

    @Test
    @DisplayName("cancelIndexing supports RUNNING jobs, marks remaining items FAILED, and keeps CANCELLED on refreshJobProgress")
    void cancelRunningJobMarksPendingItemsFailedAndPreservesCancelled() {
        ImageEntity doneImg = ImageEntity.builder().id(1L).indexStatus(ImageIndexStatus.INDEXED).build();
        ImageEntity processingImg = ImageEntity.builder().id(2L).indexStatus(ImageIndexStatus.PROCESSING).build();

        IndexingJobEntity job = IndexingJobEntity.builder()
                .id(100L)
                .status(JobStatus.RUNNING)
                .jobType(JobType.UPLOAD)
                .totalImages(2)
                .successCount(1)
                .failedCount(0)
                .cancelled(false)
                .build();

        IndexingJobItemEntity item1 = IndexingJobItemEntity.builder()
                .id(11L)
                .indexingJob(job)
                .image(doneImg)
                .status(ImageIndexStatus.INDEXED)
                .build();
        IndexingJobItemEntity item2 = IndexingJobItemEntity.builder()
                .id(12L)
                .indexingJob(job)
                .image(processingImg)
                .status(ImageIndexStatus.PROCESSING)
                .build();

        when(indexingJobRepository.findById(100L)).thenReturn(Optional.of(job));
        when(indexingJobItemRepository.findByIndexingJobId(100L)).thenReturn(List.of(item1, item2));

        indexingJobService.cancelIndexing(100L);

        assertThat(job.getStatus()).isEqualTo(JobStatus.CANCELLED);
        assertThat(job.getCancelled()).isTrue();
        assertThat(job.getSuccessCount()).isEqualTo(1);
        assertThat(job.getFailedCount()).isEqualTo(1);
        assertThat(item2.getStatus()).isEqualTo(ImageIndexStatus.FAILED);
        assertThat(processingImg.getIndexStatus()).isEqualTo(ImageIndexStatus.FAILED);
        assertThat(doneImg.getIndexStatus()).isEqualTo(ImageIndexStatus.INDEXED);

        // Refreshing job progress must not overwrite CANCELLED status
        IndexingJobResponse fetched = indexingJobService.getIndexingJob(100L);
        assertThat(fetched.getStatus()).isEqualTo(JobStatus.CANCELLED);

        // Re-cancelling a terminal job throws InvalidIndexingJobStateException
        assertThatThrownBy(() -> indexingJobService.cancelIndexing(100L))
                .isInstanceOf(InvalidIndexingJobStateException.class);
    }

    @Test
    @DisplayName("POST /admin/indexing-jobs/{jobId}/cancel maps 200, 404, and 409 cleanly")
    void controllerCancelMapsNotFoundAndConflict() throws Exception {
        IndexingJobService mockService = org.mockito.Mockito.mock(IndexingJobService.class);
        MockMvc mockMvc = MockMvcBuilders.standaloneSetup(new IndexingJobController(mockService)).build();

        mockMvc.perform(post("/admin/indexing-jobs/10/cancel"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.success").value(true));
        verify(mockService).cancelIndexing(10L);

        doThrow(new IndexingJobNotFoundException("Indexing job not found: 999"))
                .when(mockService).cancelIndexing(999L);
        mockMvc.perform(post("/admin/indexing-jobs/999/cancel"))
                .andExpect(status().isNotFound())
                .andExpect(jsonPath("$.error.code").value("INDEXING_JOB_NOT_FOUND"));

        doThrow(new InvalidIndexingJobStateException("Indexing job is already finished"))
                .when(mockService).cancelIndexing(20L);
        mockMvc.perform(post("/admin/indexing-jobs/20/cancel"))
                .andExpect(status().isConflict())
                .andExpect(jsonPath("$.error.code").value("INVALID_INDEXING_JOB_STATE"));
    }
}
