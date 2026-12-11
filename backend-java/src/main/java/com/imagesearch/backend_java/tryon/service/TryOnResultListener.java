package com.imagesearch.backend_java.tryon.service;

import com.imagesearch.backend_java.config.RabbitMQConfig;
import com.imagesearch.backend_java.image.service.MinIOService;
import com.imagesearch.backend_java.tryon.dto.message.TryOnResultMessage;
import com.imagesearch.backend_java.tryon.entity.TryOnHistory;
import com.imagesearch.backend_java.tryon.repository.TryOnHistoryRepository;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.amqp.AmqpRejectAndDontRequeueException;
import org.springframework.amqp.rabbit.annotation.RabbitListener;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

import java.util.Optional;

@Component
@RequiredArgsConstructor
@Slf4j(topic = "TRYON-RESULT-LISTENER")
public class TryOnResultListener {

    private static final String TRYON_OBJECT_PREFIX = "tryon/";
    private static final int MAX_ERROR_MESSAGE_LENGTH = 500;

    private final TryOnHistoryRepository tryOnHistoryRepository;
    private final MinIOService minIOService;

    @RabbitListener(queues = RabbitMQConfig.TRYON_RESULT_QUEUE)
    @Transactional
    public void onTryOnResult(TryOnResultMessage message) {
        if (message == null || message.getJobId() == null || message.getJobId().isBlank()) {
            log.warn("[TryOnResult] Received malformed TryOnResultMessage without jobId; rejecting to DLQ");
            throw new AmqpRejectAndDontRequeueException("Missing jobId in TryOnResultMessage");
        }

        String jobId = message.getJobId();
        Optional<TryOnHistory> optionalHistory = tryOnHistoryRepository.findByJobId(jobId);

        if (optionalHistory.isEmpty()) {
            log.warn("[TryOnResult] History row missing for jobId={} (deleted while in flight); purging orphaned result", jobId);
            purgeOrphanedResult(message.getResultImagePath());
            return;
        }

        TryOnHistory history = optionalHistory.get();
        String currentStatus = history.getStatus();
        if (TryOnHistory.STATUS_COMPLETED.equals(currentStatus)
                || TryOnHistory.STATUS_FAILED.equals(currentStatus)
                || TryOnHistory.STATUS_CANCELLED.equals(currentStatus)) {
            log.debug("[TryOnResult] Ignoring late/duplicate delivery for terminal jobId={} status={}", jobId, currentStatus);
            if (TryOnHistory.STATUS_CANCELLED.equals(currentStatus)) {
                purgeOrphanedResult(message.getResultImagePath());
            }
            return;
        }

        String incomingStatus = message.getStatus();
        if (TryOnHistory.STATUS_PROCESSING.equalsIgnoreCase(incomingStatus)) {
            history.setStatus(TryOnHistory.STATUS_PROCESSING);
            tryOnHistoryRepository.save(history);
            return;
        }

        if (TryOnHistory.STATUS_COMPLETED.equalsIgnoreCase(incomingStatus)
                && message.getResultImagePath() != null
                && !message.getResultImagePath().isBlank()) {
            history.setStatus(TryOnHistory.STATUS_COMPLETED);
            history.setResultImagePath(message.getResultImagePath());
            history.setProcessingTimeMs(message.getProcessingTimeMs());
            history.setErrorMessage(null);
            tryOnHistoryRepository.save(history);
            log.info("[TryOnResult] Completed jobId={}, historyId={}, time={}ms",
                    jobId, history.getId(), message.getProcessingTimeMs());
            return;
        }

        history.setStatus(TryOnHistory.STATUS_FAILED);
        history.setProcessingTimeMs(message.getProcessingTimeMs());
        history.setErrorMessage(truncateError(message.getErrorMessage()));
        tryOnHistoryRepository.save(history);
        log.warn("[TryOnResult] Failed jobId={}, historyId={}, errorCode={}, error={}",
                jobId, history.getId(), message.getErrorCode(), message.getErrorMessage());
    }

    private void purgeOrphanedResult(String resultImagePath) {
        if (resultImagePath != null && resultImagePath.startsWith(TRYON_OBJECT_PREFIX)) {
            minIOService.deleteFileSafely(resultImagePath);
        }
    }

    private String truncateError(String errorMessage) {
        if (errorMessage == null || errorMessage.isBlank()) {
            return "Try-on processing failed";
        }
        return errorMessage.length() <= MAX_ERROR_MESSAGE_LENGTH
                ? errorMessage
                : errorMessage.substring(0, MAX_ERROR_MESSAGE_LENGTH);
    }
}
