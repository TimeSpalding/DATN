package com.imagesearch.backend_java.tryon.service;

import com.imagesearch.backend_java.auth.entity.User;
import com.imagesearch.backend_java.auth.repository.UserRepository;
import com.imagesearch.backend_java.image.security.ImageUploadSecurityValidator;
import com.imagesearch.backend_java.image.security.ValidatedImage;
import com.imagesearch.backend_java.image.service.MinIOService;
import com.imagesearch.backend_java.tryon.dto.response.TryOnHistoryItem;
import com.imagesearch.backend_java.tryon.dto.response.TryOnHistoryListResponse;
import com.imagesearch.backend_java.tryon.dto.response.TryOnResponse;
import com.imagesearch.backend_java.tryon.entity.TryOnHistory;
import com.imagesearch.backend_java.tryon.exception.TryOnException;
import com.imagesearch.backend_java.tryon.repository.TryOnHistoryRepository;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.core.io.ByteArrayResource;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.PageRequest;
import org.springframework.http.*;
import org.springframework.http.client.MultipartBodyBuilder;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.util.MultiValueMap;
import org.springframework.web.client.ResourceAccessException;
import org.springframework.web.client.RestTemplate;
import org.springframework.web.multipart.MultipartFile;

import java.io.ByteArrayInputStream;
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
    private final RestTemplate restTemplate;
    private final ImageUploadSecurityValidator imageUploadSecurityValidator;

    @Value("${backend.ai.base-url:http://localhost:8000}")
    private String backendAiBaseUrl;

    @Value("${app.tryon.retention-days:7}")
    private int retentionDays;

    @Value("${app.tryon.max-image-size-bytes:10485760}")
    private long maxImageSizeBytes;

    private static final Set<String> VALID_CATEGORIES = Set.of("upper", "lower", "overall");
    private static final String TRYON_OBJECT_PREFIX = "tryon/";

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

        // Validate and sanitize BOTH uploaded images BEFORE persisting to MinIO
        ValidatedImage validatedPerson = imageUploadSecurityValidator.validateAndSanitize(personImage, maxImageSizeBytes);
        ValidatedImage validatedCloth = imageUploadSecurityValidator.validateAndSanitize(clothImage, maxImageSizeBytes);

        Long userId = resolveUserId(username);
        long startTime = System.currentTimeMillis();

        // 1. Upload EXIF-stripped, validated person + cloth images to MinIO under UUID keys
        String personPath = uploadValidatedToMinio(validatedPerson, "tryon/person/");
        String clothPath = uploadValidatedToMinio(validatedCloth, "tryon/cloth/");

        // 2. Forward validated clean images to AI Gateway -> /api/v1/tryon
        byte[] resultImageBytes = callAiService(validatedPerson, validatedCloth, category);

        long processingTimeMs = System.currentTimeMillis() - startTime;

        // 3. Upload result image to MinIO
        String resultPath = uploadResultToMinio(resultImageBytes);

        // 4. Persist history record
        TryOnHistory history = TryOnHistory.builder()
                .userId(userId)
                .personImagePath(personPath)
                .clothImagePath(clothPath)
                .resultImagePath(resultPath)
                .category(category)
                .processingTimeMs(processingTimeMs)
                .build();
        tryOnHistoryRepository.save(history);

        log.info("Try-on thành công: userId={}, historyId={}, processingTime={}ms",
                userId, history.getId(), processingTimeMs);

        return TryOnResponse.builder()
                .historyId(history.getId())
                .resultImageUrl(minIOService.getFileUrl(resultPath))
                .category(category)
                .processingTimeMs(processingTimeMs)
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

    // ───────────── Private helpers ─────────────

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

    private byte[] callAiService(ValidatedImage person, ValidatedImage cloth, String category) {
        String url = backendAiBaseUrl + "/api/v1/tryon";

        MultipartBodyBuilder builder = new MultipartBodyBuilder();
        builder.part("person_image", new ByteArrayResource(person.sanitizedBytes()) {
            @Override
            public String getFilename() {
                return "person" + person.canonicalExtension();
            }
        }).contentType(MediaType.parseMediaType(person.detectedMimeType()));

        builder.part("cloth_image", new ByteArrayResource(cloth.sanitizedBytes()) {
            @Override
            public String getFilename() {
                return "cloth" + cloth.canonicalExtension();
            }
        }).contentType(MediaType.parseMediaType(cloth.detectedMimeType()));

        builder.part("category", category);

        HttpHeaders headers = new HttpHeaders();
        headers.setContentType(MediaType.MULTIPART_FORM_DATA);
        HttpEntity<MultiValueMap<String, HttpEntity<?>>> request = new HttpEntity<>(builder.build(), headers);

        try {
            log.info("[TryOn] Gọi AI service tại {}", url);
            ResponseEntity<byte[]> response = restTemplate.exchange(url, HttpMethod.POST, request, byte[].class);
            if (!response.getStatusCode().is2xxSuccessful() || response.getBody() == null) {
                throw new TryOnException("AI_SERVICE_ERROR",
                        "AI service trả về lỗi: " + response.getStatusCode(), HttpStatus.BAD_GATEWAY);
            }
            return response.getBody();
        } catch (ResourceAccessException e) {
            log.error("[TryOn] Không kết nối được AI service: {}", e.getMessage());
            throw new TryOnException("AI_SERVICE_UNAVAILABLE",
                    "Không thể kết nối đến AI service. Kiểm tra backend-ai đang chạy không.", HttpStatus.SERVICE_UNAVAILABLE);
        }
    }

    private String uploadValidatedToMinio(ValidatedImage image, String prefix) {
        try {
            String objectName = prefix + UUID.randomUUID() + image.canonicalExtension();
            minIOService.uploadBytes(image.sanitizedBytes(), objectName, image.detectedMimeType());
            return objectName;
        } catch (Exception e) {
            log.error("[TryOn] Không upload được lên MinIO: {}", e.getMessage());
            throw new TryOnException("MINIO_UPLOAD_ERROR", "Không thể upload ảnh lên MinIO", HttpStatus.INTERNAL_SERVER_ERROR);
        }
    }

    private String uploadResultToMinio(byte[] imageBytes) {
        try {
            String objectName = "tryon/result/" + UUID.randomUUID() + ".png";
            minIOService.uploadFile(
                    new ByteArrayInputStream(imageBytes),
                    objectName,
                    imageBytes.length,
                    "image/png"
            );
            return objectName;
        } catch (Exception e) {
            log.error("[TryOn] Không upload kết quả lên MinIO: {}", e.getMessage());
            throw new TryOnException("MINIO_UPLOAD_ERROR", "Không thể upload kết quả lên MinIO", HttpStatus.INTERNAL_SERVER_ERROR);
        }
    }

    private byte[] downloadFromMinio(String objectName) {
        try {
            return minIOService.downloadFile(objectName).readAllBytes();
        } catch (Exception e) {
            log.error("[TryOn] Không download được ảnh từ MinIO: {}", e.getMessage());
            throw new TryOnException("MINIO_DOWNLOAD_ERROR", "Không thể đọc ảnh từ MinIO", HttpStatus.INTERNAL_SERVER_ERROR);
        }
    }

    private TryOnHistoryItem toHistoryItem(TryOnHistory h) {
        return TryOnHistoryItem.builder()
                .id(h.getId())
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
