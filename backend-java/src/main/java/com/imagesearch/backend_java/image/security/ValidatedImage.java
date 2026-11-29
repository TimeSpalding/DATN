package com.imagesearch.backend_java.image.security;

public record ValidatedImage(
        byte[] sanitizedBytes,
        String detectedMimeType,
        String canonicalExtension,
        String sanitizedOriginalFilename,
        int width,
        int height
) {
}
