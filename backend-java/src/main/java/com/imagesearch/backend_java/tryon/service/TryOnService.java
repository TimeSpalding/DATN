package com.imagesearch.backend_java.tryon.service;

import com.imagesearch.backend_java.auth.entity.User;
import com.imagesearch.backend_java.auth.repository.UserRepository;
import com.imagesearch.backend_java.config.RabbitMQConfig;
import com.imagesearch.backend_java.image.security.ImageUploadSecurityValidator;
import com.imagesearch.backend_java.image.security.ValidatedImage;
import com.imagesearch.backend_java.image.service.MinIOService;
import com.imagesearch.backend_java.tryon.dto.message.TryOnJobMessage;
import com.imagesearch.backend_java.tryon.dto.response.TryOnHistoryItem;
import com.imagesearch.backend_java.tryon.dto.response.TryOnHistoryListResponse;
import com.imagesearch.backend_java.tryon.dto.response.TryOnResponse;
import com.imagesearch.backend_java.tryon.entity.TryOnHistory;
import com.imagesearch.backend_java.tryon.exception.TryOnException;
import com.imagesearch.backend_java.tryon.repository.TryOnHistoryRepository;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.amqp.AmqpException;
import org.springframework.amqp.rabbit.core.RabbitTemplate;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.PageRequest;
import org.springframework.http.HttpStatus;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.transaction.support.TransactionSynchronization;
import org.springframework.transaction.support.TransactionSynchronizationManager;
import org.springframework.web.multipart.MultipartFile;

import java.time.LocalDateTime;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.UUID;

@Service
@RequiredArgsConstructor
@Slf4j(topic = "TRYON-SERVICE")
public class TryOnService {

    private final TryOnHistoryRepository tryOnHistoryRepository;
    private final UserRepository userRepository;
    private final MinIOService minIOService;
    private final RabbitTemplate rabbitTemplate;
    private final ImageUploadSecurityValidator imageUploadSecurityValidator;

    @Value("${app.tryon.retention-days:7}")
    private int retentionDays;

    @Value("${app.tryon.max-image-size-bytes:10485760}")
    private long maxImageSizeBytes;

    @Value("${app.tryon.job-timeout-minutes:10}")
    private long jobTimeoutMinutes;

    private static final Set<String> VALID_CATEGORIES = Set.of("upper", "lower", "overall");
    private static final String TRYON_OBJECT_PREFIX = "tryon/";
    private static final int DEFAULT_SEED = 42;
    private static final int DEFAULT_STEPS = 12;
    private static final double DEFAULT_GUIDANCE_SCALE = 2.5;
    private static final String DEFAULT_MASK_MODE = "baseline";

    @Transactional
    public TryOnResponse requestTryOn(
            String username,
            MultipartFile personImage,
            MultipartFile clothImage,
            String category
    ) {
        if (!VALID_CATEGORIES.contains(category)) {
            throw new TryOnException("INVALID_CATEGORY",
                    "category must be one of: upper, lower, overall", HttpStatus.BAD_REQUEST);
        }

        // Validate and sanitize BOTH uploaded images BEFORE persisting to MinIO or MQ
        ValidatedImage validatedPerson = imageUploadSecurityValidator.validateAndSanitize(personImage, maxImageSizeBytes);
        ValidatedImage validatedCloth = imageUploadSecurityValidator.validateAndSanitize(clothImage, maxImageSizeBytes);

        Long userId = resolveUserId(username);

        // 1. Upload EXIF-stripped, validated person + cloth images to MinIO under UUID keys
        String personPath = uploadValidatedToMinio(validatedPerson, "tryon/person/");
        String clothPath;
        try {
            clothPath = uploadValidatedToMinio(validatedCloth, "tryon/cloth/");
        } catch (RuntimeException ex) {
            deleteIfPrivateTryOnPath(personPath);
            throw ex;
        }

        // 2. Persist QUEUED job history record BEFORE publishing to MQ
        String jobId = UUID.randomUUID().toString();
        TryOnHistory history = TryOnHistory.builder()
                .jobId(jobId)
                .userId(userId)
                .personImagePath(personPath)
                .clothImagePath(clothPath)
                .resultImagePath(null)
                .status(TryOnHistory.STATUS_QUEUED)
                .category(category)
                .build();
        TryOnHistory savedHistory = tryOnHistoryRepository.save(history);
        if (savedHistory != null) {
            history = savedHistory;
        }

        TryOnJobMessage jobMessage = TryOnJobMessage.builder()
                .jobId(jobId)
                .historyId(history.getId())
                .userId(userId)
                .personImagePath(personPath)
                .clothImagePath(clothPath)
                .category(category)
                .seed(DEFAULT_SEED)
                .steps(DEFAULT_STEPS)
                .guidanceScale(DEFAULT_GUIDANCE_SCALE)
                .maskMode(DEFAULT_MASK_MODE)
                .build();

        // 3. Publish to RabbitMQ only after transaction commit (or immediately in non-tx unit tests)
        publishAfterCommitOrNow(history, jobMessage);

        log.info("Try-on job queued: userId={}, historyId={}, jobId={}",
                userId, history.getId(), jobId);

        return TryOnResponse.builder()
                .jobId(jobId)
                .historyId(history.getId())
                .status(TryOnHistory.STATUS_QUEUED)
                .category(category)
                .createdAt(history.getCreatedAt() != null ? history.getCreatedAt() : LocalDateTime.now())
                .build();
    }

    @Transactional(readOnly = true)
    public TryOnResponse getTryOnJobStatus(String username, String jobId) {
        Long userId = resolveUserId(username);
        return getTryOnJobStatus(jobId, userId);
    }

    @Transactional(readOnly = true)
    public TryOnResponse getTryOnJobStatus(String jobId, Long userId) {
        if (userId == null) {
            throw new TryOnException("UNAUTHORIZED", "Unauthorized", HttpStatus.UNAUTHORIZED);
        }
        TryOnHistory history = tryOnHistoryRepository.findByJobId(jobId)
                .orElseThrow(() -> new TryOnException("NOT_FOUND",
                        "Try-on job not found", HttpStatus.NOT_FOUND));

        if (!history.getUserId().equals(userId)) {
            log.warn("[Privacy] IDOR attempt blocked: userId={} tried accessing jobId={} owned by userId={}",
                    userId, jobId, history.getUserId());
            throw new TryOnException("ACCESS_DENIED",
                    "You do not have permission to access this try-on job", HttpStatus.FORBIDDEN);
        }

        return toTryOnResponse(history);
    }

    @Transactional
    public TryOnResponse cancelTryOnJob(String username, String jobId) {
        Long userId = resolveUserId(username);
        TryOnHistory history = tryOnHistoryRepository.findByJobId(jobId)
                .orElseThrow(() -> new TryOnException("NOT_FOUND",
                        "Try-on job not found", HttpStatus.NOT_FOUND));

        if (!history.getUserId().equals(userId)) {
            log.warn("[Privacy] IDOR cancel attempt blocked: userId={} tried cancelling jobId={} owned by userId={}",
                    userId, jobId, history.getUserId());
            throw new TryOnException("ACCESS_DENIED",
                    "You do not have permission to cancel this try-on job", HttpStatus.FORBIDDEN);
        }

        String currentStatus = history.getStatus();
        if (TryOnHistory.STATUS_COMPLETED.equalsIgnoreCase(currentStatus)
                || TryOnHistory.STATUS_FAILED.equalsIgnoreCase(currentStatus)
                || TryOnHistory.STATUS_CANCELLED.equalsIgnoreCase(currentStatus)) {
            return toTryOnResponse(history);
        }

        history.setStatus(TryOnHistory.STATUS_CANCELLED);
        history.setErrorMessage("Đã hủy bởi người dùng");
        TryOnHistory saved = tryOnHistoryRepository.save(history);
        TryOnHistory effective = saved != null ? saved : history;

        deleteIfPrivateTryOnPath(effective.getPersonImagePath());
        deleteIfPrivateTryOnPath(effective.getClothImagePath());

        log.info("[TryOn] Cancelled jobId={}, userId={}", jobId, userId);
        return toTryOnResponse(effective);
    }

    private TryOnResponse toTryOnResponse(TryOnHistory history) {
        String normalizedStatus = history.getStatus() != null
                ? history.getStatus()
                : TryOnHistory.STATUS_COMPLETED;
        String resultImageUrl = TryOnHistory.STATUS_COMPLETED.equalsIgnoreCase(normalizedStatus)
                && history.getResultImagePath() != null
                ? minIOService.getFileUrl(history.getResultImagePath())
                : null;

        return TryOnResponse.builder()
                .jobId(history.getJobId())
                .historyId(history.getId())
                .status(normalizedStatus)
                .resultImageUrl(resultImageUrl)
                .errorMessage(history.getErrorMessage())
                .category(history.getCategory())
                .processingTimeMs(history.getProcessingTimeMs())
                .createdAt(history.getCreatedAt())
                .build();
    }

    public TryOnHistoryListResponse getHistory(String username, int page, int size) {
        Long userId = resolveUserId(username);
        Page<TryOnHistory> pageResult = tryOnHistoryRepository
                .findByUserIdOrderByCreatedAtDesc(userId, PageRequest.of(page, size));

        return TryOnHistoryListResponse.builder()
                .results(pageResult.getContent().stream().map(this::toHistoryItem).toList())
                .page(pageResult.getNumber())
                .size(pageResult.getSize())
                .totalElements(pageResult.getTotalElements())
                .totalPages(pageResult.getTotalPages())
                .first(pageResult.isFirst())
                .last(pageResult.isLast())
                .build();
    }

    public byte[] getPrivateHistoryImage(String username, Long historyId, String imageType) {
        Long userId = resolveUserId(username);
        TryOnHistory history = resolveOwnedHistory(historyId, userId);

        String normalizedType = imageType == null ? "" : imageType.toLowerCase(Locale.ROOT);
        String targetPath = switch (normalizedType) {
            case "person" -> history.getPersonImagePath();
            case "cloth" -> history.getClothImagePath();
            case "result" -> history.getResultImagePath();
            default -> throw new TryOnException(
                    "INVALID_IMAGE_TYPE",
                    "imageType must be one of: person, cloth, result",
                    HttpStatus.BAD_REQUEST
            );
        };

        if (targetPath == null || targetPath.isBlank()) {
            throw new TryOnException("NOT_FOUND", "Try-on image not found", HttpStatus.NOT_FOUND);
        }
        return downloadFromMinio(targetPath);
    }

    @Transactional
    public void deleteHistoryItem(String username, Long historyId) {
        Long userId = resolveUserId(username);
        TryOnHistory history = resolveOwnedHistory(historyId, userId);
        purgeHistoryStorageObjects(history);
        tryOnHistoryRepository.delete(history);
        log.info("[Privacy] Deleted try-on history {} and purged private MinIO files for userId={}", historyId, userId);
    }

    @Transactional
    public long deleteAllHistory(String username) {
        Long userId = resolveUserId(username);
        List<TryOnHistory> userHistories = tryOnHistoryRepository.findByUserId(userId);
        if (userHistories.isEmpty()) {
            return 0;
        }
        for (TryOnHistory history : userHistories) {
            purgeHistoryStorageObjects(history);
        }
        tryOnHistoryRepository.deleteByUserId(userId);
        log.info("[Privacy] Purged {} try-on history items and associated MinIO files for userId={}",
                userHistories.size(), userId);
        return userHistories.size();
    }

    @Scheduled(cron = "${app.tryon.purge-cron:0 30 3 * * *}")
    @Transactional
    public void purgeExpiredTryOnHistory() {
        if (retentionDays <= 0) {
            return;
        }
        LocalDateTime threshold = LocalDateTime.now().minusDays(retentionDays);
        List<TryOnHistory> expired = tryOnHistoryRepository.findByCreatedAtBefore(threshold);
        if (expired.isEmpty()) {
            return;
        }
        for (TryOnHistory history : expired) {
            purgeHistoryStorageObjects(history);
        }
        tryOnHistoryRepository.deleteAll(expired);
        log.info("[Privacy] Auto-purged {} expired try-on history records older than {} days",
                expired.size(), retentionDays);
    }

    @Scheduled(fixedDelayString = "${app.tryon.reaper-interval-ms:60000}")
    @Transactional
    public void failStaleActiveJobs() {
        if (jobTimeoutMinutes <= 0) {
            return;
        }
        LocalDateTime threshold = LocalDateTime.now().minusMinutes(jobTimeoutMinutes);
        List<TryOnHistory> staleJobs = tryOnHistoryRepository.findStaleActiveJobs(
                List.of(TryOnHistory.STATUS_QUEUED, TryOnHistory.STATUS_PROCESSING),
                threshold
        );
        if (staleJobs.isEmpty()) {
            return;
        }
        for (TryOnHistory job : staleJobs) {
            job.setStatus(TryOnHistory.STATUS_FAILED);
            job.setErrorMessage("Try-on job timed out");
        }
        tryOnHistoryRepository.saveAll(staleJobs);
        log.warn("[TryOn] Reaped {} stale active jobs older than {} minutes",
                staleJobs.size(), jobTimeoutMinutes);
    }

    // ───────────── Private helpers ─────────────

    private void publishAfterCommitOrNow(TryOnHistory history, TryOnJobMessage jobMessage) {
        if (TransactionSynchronizationManager.isSynchronizationActive()) {
            TransactionSynchronizationManager.registerSynchronization(new TransactionSynchronization() {
                @Override
                public void afterCommit() {
                    publishTryOnJob(history, jobMessage);
                }
            });
            return;
        }
        publishTryOnJob(history, jobMessage);
    }

    private void publishTryOnJob(TryOnHistory history, TryOnJobMessage jobMessage) {
        try {
            rabbitTemplate.convertAndSend(
                    RabbitMQConfig.AI_EXCHANGE,
                    RabbitMQConfig.TRYON_REQUEST_ROUTING_KEY,
                    jobMessage
            );
            log.info("[TryOn] Published async jobId={} to RabbitMQ", jobMessage.getJobId());
        } catch (AmqpException e) {
            log.error("[TryOn] Failed to publish jobId={} to RabbitMQ: {}", jobMessage.getJobId(), e.getMessage());
            history.setStatus(TryOnHistory.STATUS_FAILED);
            history.setErrorMessage("Failed to enqueue try-on job");
            tryOnHistoryRepository.save(history);
            deleteIfPrivateTryOnPath(history.getPersonImagePath());
            deleteIfPrivateTryOnPath(history.getClothImagePath());
            throw new TryOnException(
                    "AI_QUEUE_UNAVAILABLE",
                    "Virtual try-on queue is temporarily unavailable",
                    HttpStatus.SERVICE_UNAVAILABLE
            );
        }
    }

    private TryOnHistory resolveOwnedHistory(Long historyId, Long userId) {
        TryOnHistory history = tryOnHistoryRepository.findById(historyId)
                .orElseThrow(() -> new TryOnException("NOT_FOUND",
                        "Try-on history not found", HttpStatus.NOT_FOUND));
        if (!history.getUserId().equals(userId)) {
            log.warn("[Privacy] IDOR attempt blocked: userId={} tried accessing historyId={} owned by userId={}",
                    userId, historyId, history.getUserId());
            throw new TryOnException("ACCESS_DENIED",
                    "You do not have permission to access this try-on history", HttpStatus.FORBIDDEN);
        }
        return history;
    }

    private void purgeHistoryStorageObjects(TryOnHistory history) {
        deleteIfPrivateTryOnPath(history.getPersonImagePath());
        deleteIfPrivateTryOnPath(history.getClothImagePath());
        deleteIfPrivateTryOnPath(history.getResultImagePath());
    }

    private void deleteIfPrivateTryOnPath(String objectPath) {
        if (objectPath != null && objectPath.startsWith(TRYON_OBJECT_PREFIX)) {
            minIOService.deleteFileSafely(objectPath);
        }
    }

    private String uploadValidatedToMinio(ValidatedImage image, String prefix) {
        try {
            String objectName = prefix + UUID.randomUUID() + image.canonicalExtension();
            minIOService.uploadBytes(image.sanitizedBytes(), objectName, image.detectedMimeType());
            return objectName;
        } catch (Exception e) {
            log.error("[TryOn] Failed to upload image to MinIO: {}", e.getMessage());
            throw new TryOnException("MINIO_UPLOAD_ERROR", "Không thể upload ảnh lên MinIO", HttpStatus.INTERNAL_SERVER_ERROR);
        }
    }

    private byte[] downloadFromMinio(String objectName) {
        try {
            return minIOService.downloadFile(objectName).readAllBytes();
        } catch (Exception e) {
            log.error("[TryOn] Failed to download image from MinIO: {}", e.getMessage());
            throw new TryOnException("MINIO_DOWNLOAD_ERROR", "Không thể đọc ảnh từ MinIO", HttpStatus.INTERNAL_SERVER_ERROR);
        }
    }

    private TryOnHistoryItem toHistoryItem(TryOnHistory h) {
        String normalizedStatus = h.getStatus() != null ? h.getStatus() : TryOnHistory.STATUS_COMPLETED;
        return TryOnHistoryItem.builder()
                .id(h.getId())
                .jobId(h.getJobId())
                .status(normalizedStatus)
                .errorMessage(h.getErrorMessage())
                .category(h.getCategory())
                .personImageUrl(h.getPersonImagePath() != null ? minIOService.getFileUrl(h.getPersonImagePath()) : null)
                .clothImageUrl(h.getClothImagePath() != null ? minIOService.getFileUrl(h.getClothImagePath()) : null)
                .resultImageUrl(h.getResultImagePath() != null ? minIOService.getFileUrl(h.getResultImagePath()) : null)
                .processingTimeMs(h.getProcessingTimeMs())
                .createdAt(h.getCreatedAt())
                .build();
    }

    private Long resolveUserId(String username) {
        if (username == null) {
            throw new TryOnException("UNAUTHORIZED", "Unauthorized", HttpStatus.UNAUTHORIZED);
        }
        return userRepository.findByUsername(username)
                .map(User::getId)
                .orElseThrow(() -> new TryOnException("UNAUTHORIZED", "Unauthorized", HttpStatus.UNAUTHORIZED));
    }
}
