package com.imagesearch.backend_java.tryon.entity;

import jakarta.persistence.*;
import lombok.*;

import java.time.LocalDateTime;

@Entity
@Table(
        name = "tryon_history",
        indexes = {
                @Index(name = "idx_tryon_history_user_id", columnList = "user_id"),
                @Index(name = "idx_tryon_history_created_at", columnList = "created_at"),
                @Index(name = "idx_tryon_history_job_id", columnList = "job_id", unique = true)
        }
)
@Getter
@Setter
@Builder
@NoArgsConstructor
@AllArgsConstructor
public class TryOnHistory {

    public static final String STATUS_QUEUED = "QUEUED";
    public static final String STATUS_PROCESSING = "PROCESSING";
    public static final String STATUS_COMPLETED = "COMPLETED";
    public static final String STATUS_FAILED = "FAILED";
    public static final String STATUS_CANCELLED = "CANCELLED";

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "job_id", length = 64, unique = true)
    private String jobId;

    @Column(name = "user_id", nullable = false)
    private Long userId;

    /** Path trong MinIO của ảnh người mẫu */
    @Column(name = "person_image_path", length = 1000)
    private String personImagePath;

    /** Path trong MinIO của ảnh trang phục */
    @Column(name = "cloth_image_path", length = 1000)
    private String clothImagePath;

    /** Path trong MinIO của ảnh kết quả thử đồ */
    @Column(name = "result_image_path", length = 1000)
    private String resultImagePath;

    /** Trạng thái xử lý bất đồng bộ: QUEUED | PROCESSING | COMPLETED | FAILED */
    @Column(name = "status", length = 20, columnDefinition = "varchar(20) default 'COMPLETED'")
    private String status;

    /** Thông báo lỗi nếu xử lý bất đồng bộ thất bại */
    @Column(name = "error_message", length = 500)
    private String errorMessage;

    /** Loại trang phục: upper, lower, overall */
    @Column(name = "category", length = 20)
    private String category;

    /** Thời gian xử lý AI (ms) */
    @Column(name = "processing_time_ms")
    private Long processingTimeMs;

    @Column(name = "created_at", nullable = false, updatable = false)
    private LocalDateTime createdAt;

    @PrePersist
    void onCreate() {
        createdAt = LocalDateTime.now();
        if (status == null) {
            status = STATUS_COMPLETED;
        }
    }
}
