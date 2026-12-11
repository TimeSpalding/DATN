package com.imagesearch.backend_java.tryon.controller;

import com.imagesearch.backend_java.search.dto.BaseResponse;
import com.imagesearch.backend_java.tryon.dto.response.TryOnHistoryListResponse;
import com.imagesearch.backend_java.tryon.dto.response.TryOnResponse;
import com.imagesearch.backend_java.tryon.service.TryOnService;
import io.swagger.v3.oas.annotations.Operation;
import io.swagger.v3.oas.annotations.security.SecurityRequirement;
import io.swagger.v3.oas.annotations.tags.Tag;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.security.access.prepost.PreAuthorize;
import org.springframework.security.core.Authentication;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.multipart.MultipartFile;

@RestController
@RequestMapping("/tryon")
@RequiredArgsConstructor
@Slf4j(topic = "TRYON-CONTROLLER")
@Tag(name = "Virtual Try-On", description = "APIs for AI-powered virtual clothing try-on")
@PreAuthorize("hasAnyRole('USER', 'ADMIN')")
@SecurityRequirement(name = "bearerAuth")
public class TryOnController {

    private final TryOnService tryOnService;

    @PostMapping(consumes = "multipart/form-data")
    @Operation(
            summary = "Try on a garment (async)",
            description = "Validates and uploads person and garment images to MinIO, enqueues an async CatVTON job via RabbitMQ, and returns 202 Accepted with jobId."
    )
    public ResponseEntity<BaseResponse<TryOnResponse>> tryOn(
            @RequestParam("person_image") MultipartFile personImage,
            @RequestParam("cloth_image") MultipartFile clothImage,
            @RequestParam(value = "category", defaultValue = "overall") String category,
            Authentication authentication
    ) {
        log.info("POST /tryon: person={}, cloth={}, category={}",
                sanitizeForLog(personImage.getOriginalFilename()),
                sanitizeForLog(clothImage.getOriginalFilename()),
                sanitizeForLog(category));
        TryOnResponse result = tryOnService.requestTryOn(username(authentication), personImage, clothImage, category);
        return ResponseEntity.status(HttpStatus.ACCEPTED).body(BaseResponse.success(result));
    }

    @GetMapping("/jobs/{jobId}")
    @Operation(
            summary = "Get try-on job status",
            description = "Returns the current async processing status and result URL (when COMPLETED) for the owning authenticated user."
    )
    public BaseResponse<TryOnResponse> getJobStatus(
            @PathVariable String jobId,
            Authentication authentication
    ) {
        log.info("GET /tryon/jobs/{}", sanitizeForLog(jobId));
        TryOnResponse result = tryOnService.getTryOnJobStatus(username(authentication), jobId);
        return BaseResponse.success(result);
    }

    @PostMapping("/jobs/{jobId}/cancel")
    @Operation(
            summary = "Cancel try-on job",
            description = "Cancels an in-flight QUEUED or PROCESSING try-on job owned by the authenticated user."
    )
    public BaseResponse<TryOnResponse> cancelJob(
            @PathVariable String jobId,
            Authentication authentication
    ) {
        log.info("POST /tryon/jobs/{}/cancel", sanitizeForLog(jobId));
        TryOnResponse result = tryOnService.cancelTryOnJob(username(authentication), jobId);
        return BaseResponse.success(result);
    }

    @GetMapping("/history")
    @Operation(
            summary = "Get try-on history",
            description = "Returns paginated try-on history for the authenticated user."
    )
    public BaseResponse<TryOnHistoryListResponse> getHistory(
            @RequestParam(defaultValue = "0") int page,
            @RequestParam(defaultValue = "20") int size,
            Authentication authentication
    ) {
        log.info("GET /tryon/history: page={}, size={}", page, size);
        TryOnHistoryListResponse result = tryOnService.getHistory(username(authentication), page, size);
        return BaseResponse.success(result);
    }

    @GetMapping("/history/{historyId}/image/{imageType}")
    @Operation(
            summary = "Download private try-on image",
            description = "Streams person, cloth, or result image only for the owning authenticated user."
    )
    public ResponseEntity<byte[]> getHistoryImage(
            @PathVariable Long historyId,
            @PathVariable String imageType,
            Authentication authentication
    ) {
        byte[] bytes = tryOnService.getPrivateHistoryImage(username(authentication), historyId, imageType);
        MediaType contentType = resolveMediaTypeFromBytes(bytes, imageType);
        return ResponseEntity.ok().contentType(contentType).body(bytes);
    }

    private MediaType resolveMediaTypeFromBytes(byte[] bytes, String imageType) {
        if (bytes.length >= 8 && (bytes[0] & 0xFF) == 0x89 && bytes[1] == 0x50 && bytes[2] == 0x4E && bytes[3] == 0x47) {
            return MediaType.IMAGE_PNG;
        }
        if (bytes.length >= 12 && bytes[0] == 'R' && bytes[1] == 'I' && bytes[2] == 'F' && bytes[3] == 'F'
                && bytes[8] == 'W' && bytes[9] == 'E' && bytes[10] == 'B' && bytes[11] == 'P') {
            return MediaType.parseMediaType("image/webp");
        }
        return "result".equalsIgnoreCase(imageType) ? MediaType.IMAGE_PNG : MediaType.IMAGE_JPEG;
    }

    @DeleteMapping("/history/{historyId}")
    @Operation(
            summary = "Delete a try-on history record",
            description = "Deletes a single try-on history record belonging to the authenticated user and purges its MinIO files."
    )
    public BaseResponse<Void> deleteHistory(
            @PathVariable Long historyId,
            Authentication authentication
    ) {
        log.info("DELETE /tryon/history/{}", historyId);
        tryOnService.deleteHistoryItem(username(authentication), historyId);
        return BaseResponse.success(null);
    }

    @DeleteMapping("/history")
    @Operation(
            summary = "Delete all try-on history records",
            description = "Deletes all try-on history records and purges all private try-on images from MinIO for the authenticated user."
    )
    public BaseResponse<Long> deleteAllHistory(Authentication authentication) {
        log.info("DELETE /tryon/history");
        long deleted = tryOnService.deleteAllHistory(username(authentication));
        return BaseResponse.success(deleted);
    }

    private String username(Authentication authentication) {
        return authentication == null ? null : authentication.getName();
    }

    private String sanitizeForLog(String value) {
        return value == null ? "null" : value.replaceAll("[\\r\\n\\t]", "_");
    }
}
