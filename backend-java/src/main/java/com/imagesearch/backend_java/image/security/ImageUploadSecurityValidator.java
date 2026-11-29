package com.imagesearch.backend_java.image.security;

import lombok.extern.slf4j.Slf4j;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Component;
import org.springframework.web.multipart.MultipartFile;

import javax.imageio.ImageIO;
import javax.imageio.ImageReader;
import javax.imageio.stream.ImageInputStream;
import java.awt.Graphics2D;
import java.awt.RenderingHints;
import java.awt.geom.AffineTransform;
import java.awt.image.BufferedImage;
import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.Iterator;
import java.util.Locale;
import java.util.Set;
import java.util.regex.Pattern;

/**
 * Defense-in-depth validator and EXIF/metadata sanitizer for uploaded images.
 * Verifies file size, filename safety, extension whitelist, HTTP Content-Type,
 * magic bytes signature, polyglot payload markers, decompression-bomb dimensions,
 * pixel decode integrity, and strips sensitive EXIF/metadata chunks.
 */
@Component
@Slf4j(topic = "IMAGE-SECURITY-VALIDATOR")
public class ImageUploadSecurityValidator {

    public static final long DEFAULT_MAX_IMAGE_SIZE_BYTES = 10L * 1024L * 1024L;
    public static final int MAX_IMAGE_WIDTH = 8192;
    public static final int MAX_IMAGE_HEIGHT = 8192;
    public static final long MAX_IMAGE_PIXELS = 25_000_000L;

    private static final Set<String> ALLOWED_MIME_TYPES = Set.of(
            "image/jpeg",
            "image/png",
            "image/webp"
    );

    private static final Set<String> ALLOWED_EXTENSIONS = Set.of(
            "jpg", "jpeg", "png", "webp"
    );

    private static final Pattern DANGEROUS_STEM_TOKENS = Pattern.compile(
            ".*\\.(php|phtml|phar|jsp|jspx|asp|aspx|sh|bash|exe|bat|cmd|ps1|py|pl|cgi|svg|html|htm|js|mjs)\\..*",
            Pattern.CASE_INSENSITIVE
    );

    private static final Set<String> STRIPPED_PNG_CHUNKS = Set.of("eXIf", "tEXt", "zTXt", "iTXt");

    public ValidatedImage validateAndSanitize(MultipartFile file) {
        return validateAndSanitize(file, DEFAULT_MAX_IMAGE_SIZE_BYTES);
    }

    public ValidatedImage validateAndSanitize(MultipartFile file, long maxSizeBytes) {
        if (file == null || file.isEmpty() || file.getSize() <= 0) {
            throw new ImageSecurityException("IMAGE_REQUIRED", "Image file is required and must not be empty", HttpStatus.BAD_REQUEST);
        }
        if (file.getSize() > maxSizeBytes) {
            throw new ImageSecurityException(
                    "FILE_TOO_LARGE",
                    String.format("File size exceeds maximum limit of %d bytes", maxSizeBytes),
                    HttpStatus.PAYLOAD_TOO_LARGE
            );
        }

        String sanitizedFilename = validateAndSanitizeFilename(file.getOriginalFilename());
        validateDeclaredContentType(file.getContentType());

        byte[] rawBytes;
        try {
            rawBytes = file.getBytes();
        } catch (IOException ex) {
            throw new ImageSecurityException("IMAGE_READ_ERROR", "Unable to read uploaded file bytes", HttpStatus.BAD_REQUEST, ex);
        }

        if (rawBytes.length == 0) {
            throw new ImageSecurityException("IMAGE_REQUIRED", "Image file must not be empty", HttpStatus.BAD_REQUEST);
        }
        if (rawBytes.length > maxSizeBytes) {
            throw new ImageSecurityException(
                    "FILE_TOO_LARGE",
                    String.format("File size exceeds maximum limit of %d bytes", maxSizeBytes),
                    HttpStatus.PAYLOAD_TOO_LARGE
            );
        }

        String detectedMimeType = detectMagicMimeType(rawBytes);
        if (detectedMimeType == null) {
            throw new ImageSecurityException(
                    "INVALID_IMAGE_SIGNATURE",
                    "File binary signature does not match supported image formats (JPG, PNG, WebP)",
                    HttpStatus.UNSUPPORTED_MEDIA_TYPE
            );
        }

        scanForPolyglotPayloads(rawBytes);

        return switch (detectedMimeType) {
            case "image/jpeg" -> processJpeg(rawBytes, sanitizedFilename);
            case "image/png" -> processPng(rawBytes, sanitizedFilename);
            case "image/webp" -> processWebp(rawBytes, sanitizedFilename);
            default -> throw new ImageSecurityException(
                    "UNSUPPORTED_IMAGE_TYPE",
                    "Unsupported image format",
                    HttpStatus.UNSUPPORTED_MEDIA_TYPE
            );
        };
    }

    public String sanitizeDownloadFilename(String rawFilename) {
        if (rawFilename == null || rawFilename.isBlank()) {
            return "image.jpg";
        }
        String leaf = rawFilename.replace("\\", "/");
        int lastSlash = leaf.lastIndexOf('/');
        if (lastSlash >= 0) {
            leaf = leaf.substring(lastSlash + 1);
        }
        String cleaned = leaf.replaceAll("[\\r\\n\\x00\"\\\\;]+", "_")
                .replace("..", "_")
                .trim();
        return cleaned.isEmpty() ? "image.jpg" : cleaned;
    }

    private String validateAndSanitizeFilename(String originalFilename) {
        if (originalFilename == null || originalFilename.isBlank()) {
            return "upload";
        }
        String lower = originalFilename.toLowerCase(Locale.ROOT);
        if (originalFilename.indexOf('\0') >= 0
                || lower.contains("%00")
                || originalFilename.contains("..")
                || originalFilename.contains("/")
                || originalFilename.contains("\\")) {
            throw new ImageSecurityException(
                    "UNSAFE_FILENAME",
                    "Filename contains unsafe path traversal or null-byte characters",
                    HttpStatus.BAD_REQUEST
            );
        }
        for (int i = 0; i < originalFilename.length(); i++) {
            char c = originalFilename.charAt(i);
            if (c < 32 || c == 127) {
                throw new ImageSecurityException(
                        "UNSAFE_FILENAME",
                        "Filename contains invalid control characters",
                        HttpStatus.BAD_REQUEST
                );
            }
        }

        if (DANGEROUS_STEM_TOKENS.matcher(originalFilename).matches()) {
            throw new ImageSecurityException(
                    "UNSUPPORTED_IMAGE_TYPE",
                    "Double-extension with executable or script suffix is not allowed",
                    HttpStatus.UNSUPPORTED_MEDIA_TYPE
            );
        }

        int dotIdx = originalFilename.lastIndexOf('.');
        if (dotIdx >= 0) {
            String ext = originalFilename.substring(dotIdx + 1).toLowerCase(Locale.ROOT);
            if (ext.isEmpty() || !ALLOWED_EXTENSIONS.contains(ext)) {
                throw new ImageSecurityException(
                        "UNSUPPORTED_IMAGE_TYPE",
                        "Unsupported file extension. Only JPG, PNG and WebP are allowed",
                        HttpStatus.UNSUPPORTED_MEDIA_TYPE
                );
            }
        }
        // Extensionless names like "blob" (e.g., browser canvas exports) are permitted when Content-Type and Magic Bytes pass.
        return originalFilename.trim();
    }

    private void validateDeclaredContentType(String contentType) {
        if (contentType == null || contentType.isBlank()) {
            throw new ImageSecurityException(
                    "UNSUPPORTED_IMAGE_TYPE",
                    "Content-Type header is required and must be JPG, PNG or WebP",
                    HttpStatus.UNSUPPORTED_MEDIA_TYPE
            );
        }
        String baseType = contentType.split(";")[0].trim().toLowerCase(Locale.ROOT);
        if ("image/jpg".equals(baseType)) {
            baseType = "image/jpeg";
        }
        if (!ALLOWED_MIME_TYPES.contains(baseType)) {
            throw new ImageSecurityException(
                    "UNSUPPORTED_IMAGE_TYPE",
                    "Only JPG, PNG and WebP images are supported",
                    HttpStatus.UNSUPPORTED_MEDIA_TYPE
            );
        }
    }

    private String detectMagicMimeType(byte[] bytes) {
        if (bytes.length >= 3
                && (bytes[0] & 0xFF) == 0xFF
                && (bytes[1] & 0xFF) == 0xD8
                && (bytes[2] & 0xFF) == 0xFF) {
            return "image/jpeg";
        }
        if (bytes.length >= 8
                && (bytes[0] & 0xFF) == 0x89
                && bytes[1] == 0x50
                && bytes[2] == 0x4E
                && bytes[3] == 0x47
                && bytes[4] == 0x0D
                && bytes[5] == 0x0A
                && bytes[6] == 0x1A
                && bytes[7] == 0x0A) {
            return "image/png";
        }
        if (bytes.length >= 12
                && bytes[0] == 'R' && bytes[1] == 'I' && bytes[2] == 'F' && bytes[3] == 'F'
                && bytes[8] == 'W' && bytes[9] == 'E' && bytes[10] == 'B' && bytes[11] == 'P') {
            return "image/webp";
        }
        return null;
    }

    private void scanForPolyglotPayloads(byte[] bytes) {
        if (containsAsciiIgnoreCase(bytes, 0, bytes.length, "<?php")
                || containsAsciiIgnoreCase(bytes, 0, bytes.length, "<script")
                || containsAsciiIgnoreCase(bytes, 0, bytes.length, "javascript:")
                || containsAsciiIgnoreCase(bytes, 0, bytes.length, "<svg ")
                || containsAsciiIgnoreCase(bytes, 0, bytes.length, "<svg>")
                || containsAsciiIgnoreCase(bytes, 0, bytes.length, "<svg/")) {
            throw new ImageSecurityException(
                    "MALICIOUS_IMAGE_PAYLOAD",
                    "Uploaded image contains prohibited active script signature",
                    HttpStatus.UNSUPPORTED_MEDIA_TYPE
            );
        }
        // Check header window strictly for XML/SVG tags
        int headerLen = Math.min(bytes.length, 1024);
        if (containsAsciiIgnoreCase(bytes, 0, headerLen, "<svg")) {
            throw new ImageSecurityException(
                    "MALICIOUS_IMAGE_PAYLOAD",
                    "SVG script content is not allowed",
                    HttpStatus.UNSUPPORTED_MEDIA_TYPE
            );
        }
    }

    private ValidatedImage processJpeg(byte[] rawBytes, String filename) {
        // Scan JPEG metadata segments (APPn / COM) and trailer after EOI for embedded tags like <svg
        scanJpegMetadataAndTail(rawBytes);

        int[] dims = readImageIoDimensionsAndVerify(rawBytes, "jpeg");
        int orientation = extractJpegExifOrientation(rawBytes);

        byte[] sanitized;
        if (orientation > 1 && orientation <= 8) {
            sanitized = reencodeJpegApplyingOrientation(rawBytes, orientation);
            dims = readImageIoDimensionsAndVerify(sanitized, "jpeg");
        } else {
            sanitized = stripJpegMetadataLosslessly(rawBytes);
        }

        return new ValidatedImage(sanitized, "image/jpeg", ".jpg", filename, dims[0], dims[1]);
    }

    private ValidatedImage processPng(byte[] rawBytes, String filename) {
        int[] dims = readImageIoDimensionsAndVerify(rawBytes, "png");
        byte[] sanitized = stripPngMetadataLosslessly(rawBytes);
        return new ValidatedImage(sanitized, "image/png", ".png", filename, dims[0], dims[1]);
    }

    private ValidatedImage processWebp(byte[] rawBytes, String filename) {
        if (rawBytes.length < 20) {
            throw new ImageSecurityException("CORRUPTED_IMAGE", "Truncated or corrupted WebP file", HttpStatus.BAD_REQUEST);
        }
        long riffSize = readUint32LE(rawBytes, 4);
        if (riffSize < 12 || 8L + riffSize > rawBytes.length + 1L) {
            throw new ImageSecurityException("CORRUPTED_IMAGE", "Truncated or corrupted WebP container", HttpStatus.BAD_REQUEST);
        }

        long payloadEnd = Math.min(rawBytes.length, 8L + riffSize);
        int width = 0;
        int height = 0;
        boolean foundFrame = false;

        ByteArrayOutputStream cleanBody = new ByteArrayOutputStream();
        cleanBody.write(rawBytes, 8, 4); // "WEBP"

        int pos = 12;
        while (pos + 8 <= payloadEnd) {
            String chunkId = new String(rawBytes, pos, 4, StandardCharsets.US_ASCII);
            long chunkSize = readUint32LE(rawBytes, pos + 4);
            if (chunkSize < 0 || pos + 8L + chunkSize > rawBytes.length) {
                throw new ImageSecurityException("CORRUPTED_IMAGE", "Corrupted WebP chunk boundaries", HttpStatus.BAD_REQUEST);
            }

            int dataOffset = pos + 8;
            if ("EXIF".equals(chunkId) || "XMP ".equals(chunkId)) {
                if (containsAsciiIgnoreCase(rawBytes, dataOffset, dataOffset + (int) chunkSize, "<svg")) {
                    throw new ImageSecurityException("MALICIOUS_IMAGE_PAYLOAD", "Embedded SVG/script payload rejected", HttpStatus.UNSUPPORTED_MEDIA_TYPE);
                }
            } else {
                if ("VP8 ".equals(chunkId) && chunkSize >= 10) {
                    if ((rawBytes[dataOffset + 3] & 0xFF) == 0x9D
                            && (rawBytes[dataOffset + 4] & 0xFF) == 0x01
                            && (rawBytes[dataOffset + 5] & 0xFF) == 0x2A) {
                        width = ((rawBytes[dataOffset + 6] & 0xFF) | ((rawBytes[dataOffset + 7] & 0xFF) << 8)) & 0x3FFF;
                        height = ((rawBytes[dataOffset + 8] & 0xFF) | ((rawBytes[dataOffset + 9] & 0xFF) << 8)) & 0x3FFF;
                        foundFrame = true;
                    }
                } else if ("VP8L".equals(chunkId) && chunkSize >= 5) {
                    if ((rawBytes[dataOffset] & 0xFF) == 0x2F) {
                        long bits = readUint32LE(rawBytes, dataOffset + 1);
                        width = (int) (bits & 0x3FFF) + 1;
                        height = (int) ((bits >> 14) & 0x3FFF) + 1;
                        foundFrame = true;
                    }
                } else if ("VP8X".equals(chunkId) && chunkSize >= 10) {
                    width = ((rawBytes[dataOffset + 4] & 0xFF)
                            | ((rawBytes[dataOffset + 5] & 0xFF) << 8)
                            | ((rawBytes[dataOffset + 6] & 0xFF) << 16)) + 1;
                    height = ((rawBytes[dataOffset + 7] & 0xFF)
                            | ((rawBytes[dataOffset + 8] & 0xFF) << 8)
                            | ((rawBytes[dataOffset + 9] & 0xFF) << 16)) + 1;
                    foundFrame = true;
                }

                long totalChunkBytes = 8L + chunkSize + (chunkSize & 1L);
                byte[] chunkCopy;
                if (pos + totalChunkBytes <= rawBytes.length) {
                    chunkCopy = java.util.Arrays.copyOfRange(rawBytes, pos, pos + (int) totalChunkBytes);
                } else {
                    chunkCopy = new byte[(int) (8L + chunkSize + (chunkSize & 1L))];
                    System.arraycopy(rawBytes, pos, chunkCopy, 0, (int) (8L + chunkSize));
                }
                // Clear EXIF (0x08) and XMP (0x04) metadata flags in VP8X header because those chunks are stripped
                if ("VP8X".equals(chunkId) && chunkCopy.length > 8) {
                    chunkCopy[8] = (byte) (chunkCopy[8] & ~(0x08 | 0x04));
                }
                cleanBody.write(chunkCopy, 0, chunkCopy.length);
            }

            long step = 8L + chunkSize + (chunkSize & 1L);
            if (step < 8L) {
                throw new ImageSecurityException("CORRUPTED_IMAGE", "Malformed WebP chunk", HttpStatus.BAD_REQUEST);
            }
            pos += (int) step;
        }

        if (!foundFrame || width <= 0 || height <= 0) {
            throw new ImageSecurityException("CORRUPTED_IMAGE", "Could not read valid WebP image frame", HttpStatus.BAD_REQUEST);
        }
        assertDimensionsSafe(width, height);

        byte[] bodyBytes = cleanBody.toByteArray();
        ByteArrayOutputStream out = new ByteArrayOutputStream(8 + bodyBytes.length);
        out.write('R');
        out.write('I');
        out.write('F');
        out.write('F');
        writeUint32LE(out, bodyBytes.length);
        out.write(bodyBytes, 0, bodyBytes.length);

        return new ValidatedImage(out.toByteArray(), "image/webp", ".webp", filename, width, height);
    }

    private int[] readImageIoDimensionsAndVerify(byte[] bytes, String formatName) {
        Iterator<ImageReader> readers = ImageIO.getImageReadersByFormatName(formatName);
        if (!readers.hasNext()) {
            throw new ImageSecurityException("UNSUPPORTED_IMAGE_TYPE", "No reader available for format: " + formatName, HttpStatus.UNSUPPORTED_MEDIA_TYPE);
        }
        ImageReader reader = readers.next();
        try (ImageInputStream iis = ImageIO.createImageInputStream(new ByteArrayInputStream(bytes))) {
            if (iis == null) {
                throw new ImageSecurityException("CORRUPTED_IMAGE", "Corrupted image stream", HttpStatus.BAD_REQUEST);
            }
            reader.setInput(iis, true, true);
            int width = reader.getWidth(0);
            int height = reader.getHeight(0);
            assertDimensionsSafe(width, height);

            // Decode pixels cleanly after verifying safe dimensions to detect corrupted/truncated payloads.
            BufferedImage decoded = reader.read(0);
            if (decoded == null) {
                throw new ImageSecurityException("CORRUPTED_IMAGE", "Decoded image is empty or corrupted", HttpStatus.BAD_REQUEST);
            }
            return new int[]{width, height};
        } catch (ImageSecurityException ex) {
            throw ex;
        } catch (Exception ex) {
            throw new ImageSecurityException("CORRUPTED_IMAGE", "Corrupted or truncated " + formatName + " image", HttpStatus.BAD_REQUEST, ex);
        } finally {
            reader.dispose();
        }
    }

    private void assertDimensionsSafe(int width, int height) {
        if (width <= 0 || height <= 0) {
            throw new ImageSecurityException("CORRUPTED_IMAGE", "Image dimensions must be positive", HttpStatus.BAD_REQUEST);
        }
        if (width > MAX_IMAGE_WIDTH || height > MAX_IMAGE_HEIGHT || (long) width * height > MAX_IMAGE_PIXELS) {
            throw new ImageSecurityException(
                    "IMAGE_DIMENSIONS_EXCEEDED",
                    String.format(
                            "Image dimensions (%dx%d) exceed safe processing limits (max %dx%d, %d pixels)",
                            width, height, MAX_IMAGE_WIDTH, MAX_IMAGE_HEIGHT, MAX_IMAGE_PIXELS
                    ),
                    HttpStatus.BAD_REQUEST
            );
        }
    }

    private void scanJpegMetadataAndTail(byte[] bytes) {
        int pos = 2;
        while (pos + 1 < bytes.length) {
            if ((bytes[pos] & 0xFF) != 0xFF) {
                pos++;
                continue;
            }
            while (pos < bytes.length && (bytes[pos] & 0xFF) == 0xFF) {
                pos++;
            }
            if (pos >= bytes.length) break;

            int marker = bytes[pos] & 0xFF;
            pos++;
            if (marker == 0xDA || marker == 0xD9) {
                break;
            }
            if (marker == 0x00 || marker == 0x01 || (marker >= 0xD0 && marker <= 0xD8)) {
                continue;
            }
            if (pos + 2 > bytes.length) break;
            int segLen = ((bytes[pos] & 0xFF) << 8) | (bytes[pos + 1] & 0xFF);
            if (segLen < 2 || pos + segLen > bytes.length) break;

            if ((marker >= 0xE1 && marker <= 0xEF) || marker == 0xFE) {
                if (containsAsciiIgnoreCase(bytes, pos + 2, pos + segLen, "<svg")) {
                    throw new ImageSecurityException("MALICIOUS_IMAGE_PAYLOAD", "Embedded SVG/script payload in image metadata", HttpStatus.UNSUPPORTED_MEDIA_TYPE);
                }
            }
            pos += segLen;
        }
    }

    private byte[] stripJpegMetadataLosslessly(byte[] bytes) {
        ByteArrayOutputStream out = new ByteArrayOutputStream(bytes.length);
        out.write(0xFF);
        out.write(0xD8);

        int pos = 2;
        while (pos + 1 < bytes.length) {
            if ((bytes[pos] & 0xFF) != 0xFF) {
                pos++;
                continue;
            }
            while (pos < bytes.length && (bytes[pos] & 0xFF) == 0xFF) {
                pos++;
            }
            if (pos >= bytes.length) break;

            int marker = bytes[pos] & 0xFF;
            pos++;

            if (marker == 0xDA) { // Start of Scan: copy compressed entropy stream through EOI (FF D9), dropping post-EOI tail
                out.write(0xFF);
                out.write(marker);
                int eoiPos = findJpegEoi(bytes, pos);
                if (eoiPos >= 0) {
                    out.write(bytes, pos, (eoiPos + 2) - pos);
                } else {
                    out.write(bytes, pos, bytes.length - pos);
                    out.write(0xFF);
                    out.write(0xD9);
                }
                return out.toByteArray();
            }

            if (marker == 0xD9) {
                out.write(0xFF);
                out.write(0xD9);
                return out.toByteArray();
            }

            if (marker == 0x00 || marker == 0x01 || (marker >= 0xD0 && marker <= 0xD8)) {
                out.write(0xFF);
                out.write(marker);
                continue;
            }

            if (pos + 2 > bytes.length) break;
            int segLen = ((bytes[pos] & 0xFF) << 8) | (bytes[pos + 1] & 0xFF);
            if (segLen < 2 || pos + segLen > bytes.length) break;

            // Keep APP0 (JFIF) and APP14 (Adobe color transform); strip APP1..APP13, APP15, and COM (0xFE)
            boolean stripSegment = ((marker >= 0xE1 && marker <= 0xED) || marker == 0xEF || marker == 0xFE);
            if (!stripSegment) {
                out.write(0xFF);
                out.write(marker);
                out.write(bytes, pos, segLen);
            }
            pos += segLen;
        }
        return bytes;
    }

    private int findJpegEoi(byte[] bytes, int startPos) {
        for (int i = bytes.length - 2; i >= startPos; i--) {
            if ((bytes[i] & 0xFF) == 0xFF && (bytes[i + 1] & 0xFF) == 0xD9) {
                return i;
            }
        }
        return -1;
    }

    private int extractJpegExifOrientation(byte[] bytes) {
        int pos = 2;
        while (pos + 1 < bytes.length) {
            if ((bytes[pos] & 0xFF) != 0xFF) {
                pos++;
                continue;
            }
            while (pos < bytes.length && (bytes[pos] & 0xFF) == 0xFF) {
                pos++;
            }
            if (pos >= bytes.length) break;
            int marker = bytes[pos] & 0xFF;
            pos++;
            if (marker == 0xDA || marker == 0xD9) break;
            if (marker == 0x00 || marker == 0x01 || (marker >= 0xD0 && marker <= 0xD8)) continue;
            if (pos + 2 > bytes.length) break;
            int segLen = ((bytes[pos] & 0xFF) << 8) | (bytes[pos + 1] & 0xFF);
            if (segLen < 2 || pos + segLen > bytes.length) break;

            if (marker == 0xE1 && segLen >= 16) {
                int exifStart = pos + 2;
                if (bytes[exifStart] == 'E' && bytes[exifStart + 1] == 'x'
                        && bytes[exifStart + 2] == 'i' && bytes[exifStart + 3] == 'f'
                        && bytes[exifStart + 4] == 0 && bytes[exifStart + 5] == 0) {
                    return parseTiffOrientation(bytes, exifStart + 6, pos + segLen);
                }
            }
            pos += segLen;
        }
        return 1;
    }

    private int parseTiffOrientation(byte[] bytes, int tiffStart, int limit) {
        if (tiffStart + 8 > limit) return 1;
        boolean littleEndian;
        if (bytes[tiffStart] == 'I' && bytes[tiffStart + 1] == 'I') {
            littleEndian = true;
        } else if (bytes[tiffStart] == 'M' && bytes[tiffStart + 1] == 'M') {
            littleEndian = false;
        } else {
            return 1;
        }
        int ifdOffset = readInt32(bytes, tiffStart + 4, littleEndian);
        if (ifdOffset < 8 || tiffStart + ifdOffset + 2 > limit) return 1;

        int ifdPos = tiffStart + ifdOffset;
        int entryCount = readUint16(bytes, ifdPos, littleEndian);
        for (int i = 0; i < entryCount; i++) {
            int entryPos = ifdPos + 2 + i * 12;
            if (entryPos + 12 > limit) break;
            int tag = readUint16(bytes, entryPos, littleEndian);
            if (tag == 0x0112) {
                int orientation = readUint16(bytes, entryPos + 8, littleEndian);
                return (orientation >= 1 && orientation <= 8) ? orientation : 1;
            }
        }
        return 1;
    }

    private byte[] reencodeJpegApplyingOrientation(byte[] rawBytes, int orientation) {
        try {
            BufferedImage src = ImageIO.read(new ByteArrayInputStream(rawBytes));
            if (src == null) {
                throw new ImageSecurityException("CORRUPTED_IMAGE", "Unable to decode JPEG image", HttpStatus.BAD_REQUEST);
            }
            int w = src.getWidth();
            int h = src.getHeight();
            boolean swapDimensions = (orientation >= 5 && orientation <= 8);
            int targetW = swapDimensions ? h : w;
            int targetH = swapDimensions ? w : h;

            AffineTransform tx = new AffineTransform();
            switch (orientation) {
                case 2 -> { tx.scale(-1.0, 1.0); tx.translate(-w, 0); }
                case 3 -> { tx.translate(w, h); tx.rotate(Math.PI); }
                case 4 -> { tx.scale(1.0, -1.0); tx.translate(0, -h); }
                case 5 -> { tx.rotate(-Math.PI / 2); tx.scale(-1.0, 1.0); }
                case 6 -> { tx.translate(h, 0); tx.rotate(Math.PI / 2); }
                case 7 -> { tx.translate(h, w); tx.rotate(Math.PI / 2); tx.scale(-1.0, 1.0); }
                case 8 -> { tx.translate(0, w); tx.rotate(3 * Math.PI / 2); }
                default -> {}
            }

            BufferedImage clean = new BufferedImage(targetW, targetH, BufferedImage.TYPE_INT_RGB);
            Graphics2D g = clean.createGraphics();
            try {
                g.setRenderingHint(RenderingHints.KEY_INTERPOLATION, RenderingHints.VALUE_INTERPOLATION_BILINEAR);
                g.drawImage(src, tx, null);
            } finally {
                g.dispose();
            }

            ByteArrayOutputStream baos = new ByteArrayOutputStream();
            ImageIO.write(clean, "jpg", baos);
            return baos.toByteArray();
        } catch (ImageSecurityException ex) {
            throw ex;
        } catch (Exception ex) {
            throw new ImageSecurityException("CORRUPTED_IMAGE", "Unable to normalize JPEG orientation", HttpStatus.BAD_REQUEST, ex);
        }
    }

    private byte[] stripPngMetadataLosslessly(byte[] bytes) {
        if (bytes.length < 12) return bytes;
        ByteArrayOutputStream out = new ByteArrayOutputStream(bytes.length);
        out.write(bytes, 0, 8); // PNG signature

        int pos = 8;
        while (pos + 12 <= bytes.length) {
            long len = readUint32BE(bytes, pos);
            if (len < 0 || pos + 12L + len > bytes.length) break;

            String type = new String(bytes, pos + 4, 4, StandardCharsets.US_ASCII);
            if (STRIPPED_PNG_CHUNKS.contains(type)) {
                if (containsAsciiIgnoreCase(bytes, pos + 8, pos + 8 + (int) len, "<svg")) {
                    throw new ImageSecurityException("MALICIOUS_IMAGE_PAYLOAD", "Embedded SVG/script payload rejected", HttpStatus.UNSUPPORTED_MEDIA_TYPE);
                }
            } else {
                out.write(bytes, pos, (int) (12L + len));
            }
            pos += (int) (12L + len);
            if ("IEND".equals(type)) {
                return out.toByteArray();
            }
        }
        return out.toByteArray();
    }

    private boolean containsAsciiIgnoreCase(byte[] data, int from, int to, String asciiTarget) {
        int end = Math.min(to, data.length);
        int targetLen = asciiTarget.length();
        if (end - from < targetLen) return false;
        byte[] targetLower = asciiTarget.toLowerCase(Locale.ROOT).getBytes(StandardCharsets.US_ASCII);
        outer:
        for (int i = from; i <= end - targetLen; i++) {
            for (int j = 0; j < targetLen; j++) {
                byte b = data[i + j];
                if (b >= 'A' && b <= 'Z') {
                    b = (byte) (b + 32);
                }
                if (b != targetLower[j]) {
                    continue outer;
                }
            }
            return true;
        }
        return false;
    }

    private long readUint32LE(byte[] b, int off) {
        return (b[off] & 0xFFL)
                | ((b[off + 1] & 0xFFL) << 8)
                | ((b[off + 2] & 0xFFL) << 16)
                | ((b[off + 3] & 0xFFL) << 24);
    }

    private long readUint32BE(byte[] b, int off) {
        return ((b[off] & 0xFFL) << 24)
                | ((b[off + 1] & 0xFFL) << 16)
                | ((b[off + 2] & 0xFFL) << 8)
                | (b[off + 3] & 0xFFL);
    }

    private void writeUint32LE(ByteArrayOutputStream out, long val) {
        out.write((int) (val & 0xFF));
        out.write((int) ((val >> 8) & 0xFF));
        out.write((int) ((val >> 16) & 0xFF));
        out.write((int) ((val >> 24) & 0xFF));
    }

    private int readUint16(byte[] b, int off, boolean littleEndian) {
        if (littleEndian) {
            return (b[off] & 0xFF) | ((b[off + 1] & 0xFF) << 8);
        }
        return ((b[off] & 0xFF) << 8) | (b[off + 1] & 0xFF);
    }

    private int readInt32(byte[] b, int off, boolean littleEndian) {
        if (littleEndian) {
            return (b[off] & 0xFF) | ((b[off + 1] & 0xFF) << 8)
                    | ((b[off + 2] & 0xFF) << 16) | ((b[off + 3] & 0xFF) << 24);
        }
        return ((b[off] & 0xFF) << 24) | ((b[off + 1] & 0xFF) << 16)
                | ((b[off + 2] & 0xFF) << 8) | (b[off + 3] & 0xFF);
    }
}
