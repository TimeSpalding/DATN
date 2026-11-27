package com.imagesearch.backend_java.image.service;

import io.minio.*;
import io.minio.errors.ErrorResponseException;
import io.minio.http.Method;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;
import org.springframework.web.multipart.MultipartFile;

import java.io.InputStream;
import java.util.Objects;

@Service
@RequiredArgsConstructor
@Slf4j
public class MinIOService {

    private final MinioClient minioClient;

    @Value("${minio.bucket-name:images}")
    private String bucketName;

    @Value("${minio.url}")
    private String minioUrl;

    @Value("${minio.public-url:${minio.url}}")
    private String minioPublicUrl;

    @Value("${minio.presigned-url-expiration-seconds:3600}")
    private int presignedUrlExpirationSeconds;

    // Upload file tới MinIO và trả về object name
    public String uploadFile(MultipartFile file) throws Exception {
        ensureBucketExists();

        String objectName = generateObjectName(Objects.requireNonNull(file.getOriginalFilename()));
        try (InputStream stream = file.getInputStream()) {
            minioClient.putObject(
                    PutObjectArgs.builder()
                            .bucket(bucketName)
                            .object(objectName)
                            .stream(stream, file.getSize(), -1)
                            .contentType(file.getContentType())
                            .build()
            );
            log.info("File uploaded successfully: {}", objectName);
            return objectName;
        }
    }

    
    // Upload byte array với object name và content type đã kiểm duyệt
    public String uploadBytes(byte[] data, String objectName, String contentType) throws Exception {
        ensureBucketExists();

        try (InputStream stream = new java.io.ByteArrayInputStream(data)) {
            minioClient.putObject(
                    PutObjectArgs.builder()
                            .bucket(bucketName)
                            .object(objectName)
                            .stream(stream, data.length, -1)
                            .contentType(contentType)
                            .build()
            );
            log.info("File bytes uploaded successfully: {}", objectName);
            return objectName;
        }
    }

    // Upload byte array với object name UUID an toàn theo extension chuẩn
    public String uploadBytesWithExtension(byte[] data, String canonicalExtension, String contentType) throws Exception {
        String safeExt = sanitizeSafeExtension(canonicalExtension);
        String objectName = java.util.UUID.randomUUID() + safeExt;
        return uploadBytes(data, objectName, contentType);
    }

    // Upload file với object name cụ thể
    
    public String uploadFile(MultipartFile file, String objectName) throws Exception {
        ensureBucketExists();

        try (InputStream stream = file.getInputStream()) {
            minioClient.putObject(
                    PutObjectArgs.builder()
                            .bucket(bucketName)
                            .object(objectName)
                            .stream(stream, file.getSize(), -1)
                            .contentType(file.getContentType())
                            .build()
            );
            log.info("File uploaded successfully: {}", objectName);
            return objectName;
        }
    }

    // Upload file với InputStream, object name, size và content type
    public String uploadFile(InputStream inputStream, String objectName, long size, String contentType) throws Exception {
        ensureBucketExists();

        minioClient.putObject(
                PutObjectArgs.builder()
                        .bucket(bucketName)
                        .object(objectName)
                        .stream(inputStream, size, -1)
                        .contentType(contentType)
                        .build()
        );
        log.info("File uploaded successfully: {}", objectName);
        return objectName;
    }

    // Download file từ MinIO
    public InputStream downloadFile(String objectName) throws Exception {
        return minioClient.getObject(
                GetObjectArgs.builder()
                        .bucket(bucketName)
                        .object(objectName)
                        .build()
        );
    }

    // Delete file từ MinIO
    public void deleteFile(String objectName) throws Exception {
        minioClient.removeObject(
                RemoveObjectArgs.builder()
                        .bucket(bucketName)
                        .object(objectName)
                        .build()
        );
        log.info("File deleted successfully: {}", objectName);
    }

    // Delete file an toàn cho tác vụ dọn dẹp privacy (bỏ qua nếu rỗng hoặc đã bị xóa trước đó)
    public void deleteFileSafely(String objectName) {
        if (objectName == null || objectName.isBlank()) {
            return;
        }
        try {
            deleteFile(objectName);
        } catch (ErrorResponseException e) {
            if ("NoSuchKey".equals(e.errorResponse().code())) {
                log.debug("Object already absent in MinIO: {}", objectName);
                return;
            }
            log.warn("Failed to delete MinIO object {}: {}", objectName, e.getMessage());
        } catch (Exception e) {
            log.warn("Failed to delete MinIO object {}: {}", objectName, e.getMessage());
        }
    }

    // Delete multiple files từ MinIO
    public void deleteFiles(java.util.List<String> objectNames) throws Exception {
        for (String objectName : objectNames) {
            deleteFile(objectName);
        }
    }

    // Kiểm tra file có tồn tại trong MinIO hay không
    public boolean fileExists(String objectName) throws Exception {
        try {
            minioClient.statObject(
                    StatObjectArgs.builder()
                            .bucket(bucketName)
                            .object(objectName)
                            .build()
            );
            return true;
        } catch (ErrorResponseException e) {
            if (e.errorResponse().code().equals("NoSuchKey")) {
                return false;
            }
            throw e;
        }
    }

    // Lấy metadata của file từ MinIO
    public StatObjectResponse getFileMetadata(String objectName) throws Exception {
        return minioClient.statObject(
                StatObjectArgs.builder()
                        .bucket(bucketName)
                        .object(objectName)
                        .build()
        );
    }

    // Lấy URL tải xuống có chữ ký
    public String getPresignedDownloadUrl(String objectName, int expirationSeconds) throws Exception {
        return minioClient.getPresignedObjectUrl(
                GetPresignedObjectUrlArgs.builder()
                        .method(Method.GET)
                        .bucket(bucketName)
                        .object(objectName)
                        .expiry(expirationSeconds)
                        .build()
        );
    }

    // Lấy URL tải lên có chữ ký
    public String getPresignedUploadUrl(String objectName, int expirationSeconds) throws Exception {
        return minioClient.getPresignedObjectUrl(
                GetPresignedObjectUrlArgs.builder()
                        .method(Method.PUT)
                        .bucket(bucketName)
                        .object(objectName)
                        .expiry(expirationSeconds)
                        .build()
        );
    }

    // Đảm bảo bucket tồn tại, nếu không thì tạo mới
    private void ensureBucketExists() throws Exception {
        if (!minioClient.bucketExists(BucketExistsArgs.builder().bucket(bucketName).build())) {
            minioClient.makeBucket(MakeBucketArgs.builder().bucket(bucketName).build());
            log.info("Bucket created: {}", bucketName);
        }
    }

    // Tạo tên object duy nhất bằng UUID và extension nằm trong whitelist (tránh dùng tên file gốc từ client)
    private String generateObjectName(String originalFileName) {
        String safeExt = ".jpg";
        if (originalFileName != null) {
            int dotIdx = originalFileName.lastIndexOf('.');
            if (dotIdx >= 0 && dotIdx < originalFileName.length() - 1) {
                safeExt = sanitizeSafeExtension(originalFileName.substring(dotIdx));
            }
        }
        return java.util.UUID.randomUUID() + safeExt;
    }

    private String sanitizeSafeExtension(String extension) {
        if (extension == null) {
            return ".jpg";
        }
        String normalized = extension.trim().toLowerCase(java.util.Locale.ROOT);
        return switch (normalized) {
            case ".jpg", ".jpeg", "jpg", "jpeg" -> ".jpg";
            case ".png", "png" -> ".png";
            case ".webp", "webp" -> ".webp";
            default -> ".jpg";
        };
    }

    // Lấy URL của file
    public String getFileUrl(String objectName) {
        String baseUrl = (minioPublicUrl == null || minioPublicUrl.isBlank()) ? minioUrl : minioPublicUrl;
        return String.format("%s/%s/%s", baseUrl.replaceAll("/+$", ""), bucketName, objectName);
    }

    // Tao URL GET tam thoi de client co the doc object trong bucket private.
    public String getPresignedFileUrl(String objectName) {
        return getFileUrl(objectName);
    }
}
