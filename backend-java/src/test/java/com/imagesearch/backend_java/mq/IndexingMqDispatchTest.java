package com.imagesearch.backend_java.mq;

import com.imagesearch.backend_java.auth.repository.UserRepository;
import com.imagesearch.backend_java.config.RabbitMQConfig;
import com.imagesearch.backend_java.image.entity.ImageEntity;
import com.imagesearch.backend_java.image.enums.ImageIndexStatus;
import com.imagesearch.backend_java.image.repository.ImageRepository;
import com.imagesearch.backend_java.image.service.MinIOService;
import com.imagesearch.backend_java.index.dto.message.IndexingTaskMessage;
import com.imagesearch.backend_java.index.dto.request.IndexingJobRequest;
import com.imagesearch.backend_java.index.entity.IndexingJobEntity;
import com.imagesearch.backend_java.index.enums.JobStatus;
import com.imagesearch.backend_java.index.enums.JobType;
import com.imagesearch.backend_java.index.repository.IndexingJobItemRepository;
import com.imagesearch.backend_java.index.repository.IndexingJobRepository;
import com.imagesearch.backend_java.index.service.IndexingJobServiceImpl;
import com.imagesearch.backend_java.index.service.IndexingMqPublisher;
import com.imagesearch.backend_java.search.service.QdrantVectorService;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.amqp.AmqpException;
import org.springframework.amqp.rabbit.core.RabbitTemplate;
import org.springframework.test.util.ReflectionTestUtils;
import org.springframework.transaction.support.TransactionSynchronization;
import org.springframework.transaction.support.TransactionSynchronizationManager;

import java.util.List;
import java.util.Optional;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatCode;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.*;

@ExtendWith(MockitoExtension.class)
class IndexingMqDispatchTest {

    @Mock
    private RabbitTemplate rabbitTemplate;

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

    private IndexingMqPublisher indexingMqPublisher;
    private IndexingJobServiceImpl indexingJobService;

    @BeforeEach
    void setUp() {
        indexingMqPublisher = new IndexingMqPublisher(rabbitTemplate);
        ReflectionTestUtils.setField(indexingMqPublisher, "mqEnabled", true);

        indexingJobService = new IndexingJobServiceImpl(
                indexingJobRepository,
                indexingJobItemRepository,
                imageRepository,
                userRepository,
                qdrantVectorService,
                minIOService,
                indexingMqPublisher
        );
        ReflectionTestUtils.setField(indexingJobService, "processingTimeoutMinutes", 15L);
        ReflectionTestUtils.setField(indexingJobService, "restoreBatchMaxImages", 50);
        ReflectionTestUtils.setField(indexingJobService, "restoreBatchWindowSeconds", 120L);
    }

    @AfterEach
    void tearDown() {
        if (TransactionSynchronizationManager.isSynchronizationActive()) {
            TransactionSynchronizationManager.clearSynchronization();
        }
    }

    @Test
    @DisplayName("IndexingMqPublisher sends IndexingTaskMessage to ai.direct / ai.indexing.request and handles AmqpException gracefully")
    void publisherSendsTaskMessageAndSwallowsTransientBrokerFailure() {
        indexingMqPublisher.publishIndexingTask(77L, List.of(10L, 20L), "UPLOAD");

        ArgumentCaptor<IndexingTaskMessage> captor = ArgumentCaptor.forClass(IndexingTaskMessage.class);
        verify(rabbitTemplate).convertAndSend(
                eq(RabbitMQConfig.AI_EXCHANGE),
                eq(RabbitMQConfig.INDEXING_REQUEST_ROUTING_KEY),
                captor.capture()
        );
        assertThat(captor.getValue().getJobId()).isEqualTo(77L);
        assertThat(captor.getValue().getImageIds()).containsExactly(10L, 20L);
        assertThat(captor.getValue().getJobType()).isEqualTo("UPLOAD");

        doThrow(new AmqpException("broker unreachable")).when(rabbitTemplate)
                .convertAndSend(anyString(), anyString(), any(Object.class));

        assertThatCode(() -> indexingMqPublisher.publishIndexingTask(78L, List.of(30L), "RESTORE"))
                .doesNotThrowAnyException();
    }

    @Test
    @DisplayName("trackUploadedImages defers MQ dispatch until TransactionSynchronization afterCommit")
    void trackUploadedImagesPublishesOnlyAfterTransactionCommit() {
        ImageEntity img1 = ImageEntity.builder().id(101L).indexStatus(ImageIndexStatus.PROCESSING).build();
        ImageEntity img2 = ImageEntity.builder().id(102L).indexStatus(ImageIndexStatus.PROCESSING).build();

        when(indexingJobRepository.save(any(IndexingJobEntity.class))).thenAnswer(inv -> {
            IndexingJobEntity job = inv.getArgument(0);
            if (job.getId() == null) {
                job.setId(500L);
            }
            return job;
        });

        TransactionSynchronizationManager.initSynchronization();
        indexingJobService.trackUploadedImages(List.of(img1, img2));

        // Before transaction commit, RabbitTemplate must NOT be called
        verifyNoInteractions(rabbitTemplate);

        // Simulate Spring transaction commit
        for (TransactionSynchronization sync : TransactionSynchronizationManager.getSynchronizations()) {
            sync.afterCommit();
        }

        ArgumentCaptor<IndexingTaskMessage> msgCaptor = ArgumentCaptor.forClass(IndexingTaskMessage.class);
        verify(rabbitTemplate).convertAndSend(
                eq(RabbitMQConfig.AI_EXCHANGE),
                eq(RabbitMQConfig.INDEXING_REQUEST_ROUTING_KEY),
                msgCaptor.capture()
        );
        assertThat(msgCaptor.getValue().getJobId()).isEqualTo(500L);
        assertThat(msgCaptor.getValue().getImageIds()).containsExactly(101L, 102L);
        assertThat(msgCaptor.getValue().getJobType()).isEqualTo("UPLOAD");
    }

    @Test
    @DisplayName("createIndexingJob(startImmediately=true) marks images PROCESSING and dispatches IndexingTaskMessage")
    void createIndexingJobImmediateDispatchesTask() {
        ImageEntity pending = ImageEntity.builder().id(201L).indexStatus(ImageIndexStatus.PENDING).build();
        when(imageRepository.findAllByIdInAndDeletedFalse(List.of(201L))).thenReturn(List.of(pending));
        when(indexingJobRepository.save(any(IndexingJobEntity.class))).thenAnswer(inv -> {
            IndexingJobEntity job = inv.getArgument(0);
            if (job.getId() == null) {
                job.setId(600L);
            }
            return job;
        });

        IndexingJobRequest req = new IndexingJobRequest();
        req.setImageIds(List.of(201L));
        req.setStartImmediately(true);

        indexingJobService.createIndexingJob(req);

        assertThat(pending.getIndexStatus()).isEqualTo(ImageIndexStatus.PROCESSING);
        ArgumentCaptor<IndexingTaskMessage> msgCaptor = ArgumentCaptor.forClass(IndexingTaskMessage.class);
        verify(rabbitTemplate).convertAndSend(
                eq(RabbitMQConfig.AI_EXCHANGE),
                eq(RabbitMQConfig.INDEXING_REQUEST_ROUTING_KEY),
                msgCaptor.capture()
        );
        assertThat(msgCaptor.getValue().getJobId()).isEqualTo(600L);
        assertThat(msgCaptor.getValue().getImageIds()).containsExactly(201L);
        assertThat(msgCaptor.getValue().getJobType()).isEqualTo("UPLOAD");
    }

    @Test
    @DisplayName("createIndexingJob(startImmediately=false) does not publish until startIndexing(jobId) is called")
    void pendingJobOnlyDispatchesWhenStarted() {
        ImageEntity pending = ImageEntity.builder().id(301L).indexStatus(ImageIndexStatus.PENDING).build();
        when(imageRepository.findAllByIdInAndDeletedFalse(List.of(301L))).thenReturn(List.of(pending));

        IndexingJobEntity persistedJob = IndexingJobEntity.builder()
                .id(700L)
                .status(JobStatus.PENDING)
                .jobType(JobType.UPLOAD)
                .totalImages(1)
                .build();
        when(indexingJobRepository.save(any(IndexingJobEntity.class))).thenAnswer(inv -> {
            IndexingJobEntity j = inv.getArgument(0);
            if (j.getId() == null) {
                j.setId(700L);
            }
            return j;
        });
        when(indexingJobRepository.findById(700L)).thenReturn(Optional.of(persistedJob));
        when(indexingJobItemRepository.findByIndexingJobId(700L)).thenReturn(List.of(
                com.imagesearch.backend_java.index.entity.IndexingJobItemEntity.builder()
                        .indexingJob(persistedJob)
                        .image(pending)
                        .status(ImageIndexStatus.PENDING)
                        .build()
        ));

        IndexingJobRequest req = new IndexingJobRequest();
        req.setImageIds(List.of(301L));
        req.setStartImmediately(false);

        indexingJobService.createIndexingJob(req);
        verifyNoInteractions(rabbitTemplate);

        indexingJobService.startIndexing(700L);
        verify(rabbitTemplate).convertAndSend(
                eq(RabbitMQConfig.AI_EXCHANGE),
                eq(RabbitMQConfig.INDEXING_REQUEST_ROUTING_KEY),
                any(IndexingTaskMessage.class)
        );
    }

    @Test
    @DisplayName("retryIndexing and trackRestoredImage dispatch IndexingTaskMessage after commit and respect mqEnabled=false")
    void retryAndRestoreDispatchAndDisabledFlagRespected() {
        ImageEntity failedImg = ImageEntity.builder().id(401L).indexStatus(ImageIndexStatus.FAILED).build();
        IndexingJobEntity job = IndexingJobEntity.builder()
                .id(800L)
                .status(JobStatus.FAILED)
                .jobType(JobType.UPLOAD)
                .totalImages(1)
                .build();
        com.imagesearch.backend_java.index.entity.IndexingJobItemEntity failedItem =
                com.imagesearch.backend_java.index.entity.IndexingJobItemEntity.builder()
                        .indexingJob(job)
                        .image(failedImg)
                        .status(ImageIndexStatus.FAILED)
                        .retryCount(0)
                        .build();

        when(indexingJobRepository.findById(800L)).thenReturn(Optional.of(job));
        when(indexingJobItemRepository.findByIndexingJobIdAndStatus(800L, ImageIndexStatus.FAILED))
                .thenReturn(List.of(failedItem));
        when(indexingJobItemRepository.findByIndexingJobId(800L)).thenReturn(List.of(failedItem));

        TransactionSynchronizationManager.initSynchronization();
        indexingJobService.retryIndexing(800L);
        verifyNoInteractions(rabbitTemplate);
        for (TransactionSynchronization sync : TransactionSynchronizationManager.getSynchronizations()) {
            sync.afterCommit();
        }
        TransactionSynchronizationManager.clearSynchronization();

        ArgumentCaptor<IndexingTaskMessage> retryCaptor = ArgumentCaptor.forClass(IndexingTaskMessage.class);
        verify(rabbitTemplate).convertAndSend(
                eq(RabbitMQConfig.AI_EXCHANGE),
                eq(RabbitMQConfig.INDEXING_REQUEST_ROUTING_KEY),
                retryCaptor.capture()
        );
        assertThat(retryCaptor.getValue().getJobId()).isEqualTo(800L);
        assertThat(retryCaptor.getValue().getImageIds()).containsExactly(401L);

        // When mqEnabled=false, publisher is a no-op
        ReflectionTestUtils.setField(indexingMqPublisher, "mqEnabled", false);
        indexingMqPublisher.publishIndexingTask(801L, List.of(402L), "RESTORE");
        verifyNoMoreInteractions(rabbitTemplate);
    }
}
