package com.imagesearch.backend_java.index.service;

import com.imagesearch.backend_java.config.RabbitMQConfig;
import com.imagesearch.backend_java.index.dto.message.IndexingTaskMessage;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.amqp.AmqpException;
import org.springframework.amqp.rabbit.core.RabbitTemplate;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

import java.util.List;

@Component
@RequiredArgsConstructor
@Slf4j(topic = "INDEXING-MQ-PUBLISHER")
public class IndexingMqPublisher {

    private final RabbitTemplate rabbitTemplate;

    @Value("${integration.mq.enabled:true}")
    private boolean mqEnabled;

    public void publishIndexingTask(Long jobId, List<Long> imageIds, String jobType) {
        if (!mqEnabled || imageIds == null || imageIds.isEmpty()) {
            return;
        }
        IndexingTaskMessage message = IndexingTaskMessage.builder()
                .jobId(jobId)
                .imageIds(imageIds)
                .jobType(jobType)
                .build();
        try {
            rabbitTemplate.convertAndSend(
                    RabbitMQConfig.AI_EXCHANGE,
                    RabbitMQConfig.INDEXING_REQUEST_ROUTING_KEY,
                    message
            );
            log.info("[IndexingMQ] Published indexing task: jobId={}, count={}, type={}",
                    jobId, imageIds.size(), jobType);
        } catch (AmqpException e) {
            log.warn("[IndexingMQ] Failed to publish indexing task for jobId={} (APScheduler sweep will reconcile): {}",
                    jobId, e.getMessage());
        }
    }
}
