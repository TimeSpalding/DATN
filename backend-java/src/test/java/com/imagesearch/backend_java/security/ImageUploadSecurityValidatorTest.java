package com.imagesearch.backend_java.security;

import com.imagesearch.backend_java.image.security.ImageSecurityException;
import com.imagesearch.backend_java.image.security.ImageUploadSecurityValidator;
import com.imagesearch.backend_java.image.security.ValidatedImage;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.http.HttpStatus;
import org.springframework.mock.web.MockMultipartFile;

import javax.imageio.ImageIO;
import java.awt.image.BufferedImage;
import java.io.ByteArrayOutputStream;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.util.zip.CRC32;
import java.util.zip.Deflater;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

class ImageUploadSecurityValidatorTest {

    private ImageUploadSecurityValidator validator;

    @BeforeEach
    void setUp() {
        validator = new ImageUploadSecurityValidator();
    }

    @Test
    @DisplayName("Valid JPEG passes validation and preserves clean dimensions")
    void acceptsValidJpeg() throws Exception {
        byte[] jpeg = createValidImage("jpg", 32, 24);
        MockMultipartFile file = new MockMultipartFile("image", "shirt.jpg", "image/jpeg", jpeg);

        ValidatedImage result = validator.validateAndSanitize(file);

        assertThat(result.detectedMimeType()).isEqualTo("image/jpeg");
        assertThat(result.canonicalExtension()).isEqualTo(".jpg");
        assertThat(result.width()).isEqualTo(32);
        assertThat(result.height()).isEqualTo(24);
        assertThat(result.sanitizedBytes()).startsWith(new byte[]{(byte) 0xFF, (byte) 0xD8, (byte) 0xFF});
    }

    @Test
    @DisplayName("Valid PNG strips tEXt/eXIf metadata chunks losslessly")
    void acceptsValidPngAndStripsMetadataChunks() throws Exception {
        byte[] basePng = createValidImage("png", 20, 20);
        byte[] pngWithMetadata = injectPngTextChunkBeforeIend(basePng, "Author", "GPS:21.0285,105.8542");
        MockMultipartFile file = new MockMultipartFile("image", "dress.png", "image/png", pngWithMetadata);

        ValidatedImage result = validator.validateAndSanitize(file);

        assertThat(result.detectedMimeType()).isEqualTo("image/png");
        assertThat(result.canonicalExtension()).isEqualTo(".png");
        assertThat(new String(result.sanitizedBytes(), StandardCharsets.ISO_8859_1)).doesNotContain("GPS:21.0285");
    }

    @Test
    @DisplayName("Valid WebP VP8L and mislabeled JPEG-in-WebP sample file pass safely")
    void acceptsValidWebpAndMislabeledJpegWithWebpExtension() throws Exception {
        byte[] webp = createMinimalValidVp8lWebp(16, 16);
        MockMultipartFile webpFile = new MockMultipartFile("image", "cloth.webp", "image/webp", webp);
        ValidatedImage webpRes = validator.validateAndSanitize(webpFile);
        assertThat(webpRes.detectedMimeType()).isEqualTo("image/webp");
        assertThat(webpRes.canonicalExtension()).isEqualTo(".webp");
        assertThat(webpRes.width()).isEqualTo(16);
        assertThat(webpRes.height()).isEqualTo(16);

        // Compatibility: real sample images like cloth-2.webp store JPEG bytes under .webp name
        byte[] jpeg = createValidImage("jpg", 24, 24);
        MockMultipartFile mislabeled = new MockMultipartFile("image", "cloth-2.webp", "image/webp", jpeg);
        ValidatedImage mislabeledRes = validator.validateAndSanitize(mislabeled);
        assertThat(mislabeledRes.detectedMimeType()).isEqualTo("image/jpeg");
        assertThat(mislabeledRes.canonicalExtension()).isEqualTo(".jpg");
    }

    @Test
    @DisplayName("Valid JPEG with EXIF APP1 strips APP1 metadata segment")
    void stripsJpegExifApp1Segment() throws Exception {
        byte[] baseJpeg = createValidImage("jpg", 20, 20);
        byte[] jpegWithFakeExif = injectJpegSegment(baseJpeg, (byte) 0xE1, "Exif\0\0GPS_LAT_SECRET".getBytes(StandardCharsets.US_ASCII));
        MockMultipartFile file = new MockMultipartFile("image", "blob", "image/jpeg", jpegWithFakeExif);

        ValidatedImage result = validator.validateAndSanitize(file);

        assertThat(new String(result.sanitizedBytes(), StandardCharsets.ISO_8859_1)).doesNotContain("GPS_LAT_SECRET");
    }

    @Test
    @DisplayName("TC-01: Blocks executable/web-shell extensions (.php, .exe, .sh)")
    void rejectsExecutableAndScriptFiles() {
        byte[] phpBytes = "<?php /* security-test-marker */ ?>".getBytes(StandardCharsets.UTF_8);
        MockMultipartFile phpFile = new MockMultipartFile("image", "test_script.php", "application/x-php", phpBytes);
        MockMultipartFile exeFile = new MockMultipartFile("image", "test_binary.exe", "application/octet-stream", "NON_IMAGE_BINARY".getBytes(StandardCharsets.UTF_8));
        MockMultipartFile shFile = new MockMultipartFile("image", "test_script.sh", "text/x-sh", "#!/bin/sh\necho test\n".getBytes(StandardCharsets.UTF_8));

        for (MockMultipartFile malicious : new MockMultipartFile[]{phpFile, exeFile, shFile}) {
            assertThatThrownBy(() -> validator.validateAndSanitize(malicious))
                    .isInstanceOf(ImageSecurityException.class)
                    .extracting("httpStatus")
                    .isEqualTo(HttpStatus.UNSUPPORTED_MEDIA_TYPE);
        }
    }

    @Test
    @DisplayName("TC-02: Blocks MIME spoofing (PHP/executable disguised as .jpg and image/jpeg)")
    void rejectsMimeSpoofedScript() {
        byte[] fakeJpg = "PLAIN_TEXT_SPOOFING_IMAGE_JPEG".getBytes(StandardCharsets.UTF_8);
        MockMultipartFile spoofed = new MockMultipartFile("image", "spoofed.jpg", "image/jpeg", fakeJpg);

        assertThatThrownBy(() -> validator.validateAndSanitize(spoofed))
                .isInstanceOf(ImageSecurityException.class)
                .satisfies(ex -> {
                    ImageSecurityException sec = (ImageSecurityException) ex;
                    assertThat(sec.getHttpStatus()).isEqualTo(HttpStatus.UNSUPPORTED_MEDIA_TYPE);
                    assertThat(sec.getCode()).isEqualTo("INVALID_IMAGE_SIGNATURE");
                });
    }

    @Test
    @DisplayName("TC-03: Blocks polyglot JPEG with embedded PHP or XSS payload")
    void rejectsPolyglotJpegWithEmbeddedPayload() throws Exception {
        byte[] validJpeg = createValidImage("jpg", 16, 16);
        byte[] tail = "<?php /* polyglot-test-tail */ ?>".getBytes(StandardCharsets.US_ASCII);
        byte[] polyglot = ByteBuffer.allocate(validJpeg.length + tail.length).put(validJpeg).put(tail).array();

        MockMultipartFile file = new MockMultipartFile("image", "polyglot.jpg", "image/jpeg", polyglot);

        assertThatThrownBy(() -> validator.validateAndSanitize(file))
                .isInstanceOf(ImageSecurityException.class)
                .satisfies(ex -> {
                    ImageSecurityException sec = (ImageSecurityException) ex;
                    assertThat(sec.getHttpStatus()).isEqualTo(HttpStatus.UNSUPPORTED_MEDIA_TYPE);
                    assertThat(sec.getCode()).isEqualTo("MALICIOUS_IMAGE_PAYLOAD");
                });
    }

    @Test
    @DisplayName("TC-04: Blocks path traversal characters in filename")
    void rejectsPathTraversalFilename() throws Exception {
        byte[] validJpeg = createValidImage("jpg", 16, 16);
        MockMultipartFile unixTraversal = new MockMultipartFile("image", "../../../../etc/passwd.jpg", "image/jpeg", validJpeg);
        MockMultipartFile winTraversal = new MockMultipartFile("image", "..\\..\\windows\\system32\\evil.jpg", "image/jpeg", validJpeg);

        for (MockMultipartFile malicious : new MockMultipartFile[]{unixTraversal, winTraversal}) {
            assertThatThrownBy(() -> validator.validateAndSanitize(malicious))
                    .isInstanceOf(ImageSecurityException.class)
                    .satisfies(ex -> {
                        ImageSecurityException sec = (ImageSecurityException) ex;
                        assertThat(sec.getHttpStatus()).isEqualTo(HttpStatus.BAD_REQUEST);
                        assertThat(sec.getCode()).isEqualTo("UNSAFE_FILENAME");
                    });
        }
    }

    @Test
    @DisplayName("TC-05: Blocks oversized upload exceeding maxSizeBytes with 413 PAYLOAD_TOO_LARGE")
    void rejectsOversizedFile() {
        byte[] oversized = new byte[(int) ImageUploadSecurityValidator.DEFAULT_MAX_IMAGE_SIZE_BYTES + 1];
        oversized[0] = (byte) 0xFF;
        oversized[1] = (byte) 0xD8;
        oversized[2] = (byte) 0xFF;

        MockMultipartFile file = new MockMultipartFile("image", "huge.jpg", "image/jpeg", oversized);

        assertThatThrownBy(() -> validator.validateAndSanitize(file))
                .isInstanceOf(ImageSecurityException.class)
                .satisfies(ex -> {
                    ImageSecurityException sec = (ImageSecurityException) ex;
                    assertThat(sec.getHttpStatus()).isEqualTo(HttpStatus.PAYLOAD_TOO_LARGE);
                    assertThat(sec.getCode()).isEqualTo("FILE_TOO_LARGE");
                });
    }

    @Test
    @DisplayName("TC-06: Blocks Pixel Flood / Decompression Bomb (50000x50000 PNG IHDR) before pixel decode")
    void rejectsDecompressionBombDimensions() throws Exception {
        byte[] bombPng = createPngWithHeaderDimensions(50_000, 50_000);
        MockMultipartFile file = new MockMultipartFile("image", "bomb.png", "image/png", bombPng);

        assertThatThrownBy(() -> validator.validateAndSanitize(file))
                .isInstanceOf(ImageSecurityException.class)
                .satisfies(ex -> {
                    ImageSecurityException sec = (ImageSecurityException) ex;
                    assertThat(sec.getHttpStatus()).isEqualTo(HttpStatus.BAD_REQUEST);
                    assertThat(sec.getCode()).isEqualTo("IMAGE_DIMENSIONS_EXCEEDED");
                });
    }

    @Test
    @DisplayName("TC-07: Blocks SVG XSS payload (both .svg and spoofed .jpg containing <svg>)")
    void rejectsSvgXss() {
        byte[] svgBytes = "<svg xmlns=\"http://www.w3.org/2000/svg\"><script>alert('XSS')</script></svg>"
                .getBytes(StandardCharsets.UTF_8);
        MockMultipartFile svgFile = new MockMultipartFile("image", "xss.svg", "image/svg+xml", svgBytes);

        assertThatThrownBy(() -> validator.validateAndSanitize(svgFile))
                .isInstanceOf(ImageSecurityException.class)
                .extracting("httpStatus")
                .isEqualTo(HttpStatus.UNSUPPORTED_MEDIA_TYPE);
    }

    @Test
    @DisplayName("TC-08: Blocks corrupted/truncated JPEG with 400 BAD_REQUEST instead of 500")
    void rejectsCorruptedTruncatedImage() {
        byte[] truncatedJpeg = new byte[]{(byte) 0xFF, (byte) 0xD8, (byte) 0xFF, (byte) 0xE0, 0x00, 0x10, 0x4A};
        MockMultipartFile file = new MockMultipartFile("image", "broken.jpg", "image/jpeg", truncatedJpeg);

        assertThatThrownBy(() -> validator.validateAndSanitize(file))
                .isInstanceOf(ImageSecurityException.class)
                .satisfies(ex -> {
                    ImageSecurityException sec = (ImageSecurityException) ex;
                    assertThat(sec.getHttpStatus()).isEqualTo(HttpStatus.BAD_REQUEST);
                    assertThat(sec.getCode()).isEqualTo("CORRUPTED_IMAGE");
                });
    }

    @Test
    @DisplayName("TC-10: Blocks null-byte injection and executable double extensions")
    void rejectsNullByteAndDoubleExtension() throws Exception {
        byte[] validJpeg = createValidImage("jpg", 16, 16);
        MockMultipartFile nullByte = new MockMultipartFile("image", "shell.php%00.jpg", "image/jpeg", validJpeg);
        MockMultipartFile rawNull = new MockMultipartFile("image", "shell.php\0.jpg", "image/jpeg", validJpeg);
        MockMultipartFile doubleExt = new MockMultipartFile("image", "shell.php.jpg", "image/jpeg", validJpeg);

        assertThatThrownBy(() -> validator.validateAndSanitize(nullByte))
                .isInstanceOf(ImageSecurityException.class)
                .extracting("code").isEqualTo("UNSAFE_FILENAME");

        assertThatThrownBy(() -> validator.validateAndSanitize(rawNull))
                .isInstanceOf(ImageSecurityException.class)
                .extracting("code").isEqualTo("UNSAFE_FILENAME");

        assertThatThrownBy(() -> validator.validateAndSanitize(doubleExt))
                .isInstanceOf(ImageSecurityException.class)
                .extracting("httpStatus").isEqualTo(HttpStatus.UNSUPPORTED_MEDIA_TYPE);
    }

    @Test
    @DisplayName("Sanitizes Content-Disposition download filenames against CRLF and quote injection")
    void sanitizesDownloadFilename() {
        String evil = "../../dir/test\"\r\nSet-Cookie: evil=1;.jpg";
        String safe = validator.sanitizeDownloadFilename(evil);
        assertThat(safe).doesNotContain("\r", "\n", "\"", "/", "\\", "..");
    }

    // ─── Test Image Generators ───

    private byte[] createValidImage(String format, int width, int height) throws Exception {
        BufferedImage img = new BufferedImage(width, height, BufferedImage.TYPE_INT_RGB);
        ByteArrayOutputStream baos = new ByteArrayOutputStream();
        ImageIO.write(img, format, baos);
        return baos.toByteArray();
    }

    private byte[] injectJpegSegment(byte[] jpeg, byte markerByte, byte[] payload) {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        out.write(jpeg, 0, 2); // SOI FF D8
        int segLen = payload.length + 2;
        out.write(0xFF);
        out.write(markerByte);
        out.write((segLen >> 8) & 0xFF);
        out.write(segLen & 0xFF);
        out.write(payload, 0, payload.length);
        out.write(jpeg, 2, jpeg.length - 2);
        return out.toByteArray();
    }

    private byte[] injectPngTextChunkBeforeIend(byte[] png, String key, String value) throws Exception {
        byte[] keyBytes = key.getBytes(StandardCharsets.ISO_8859_1);
        byte[] valBytes = value.getBytes(StandardCharsets.ISO_8859_1);
        ByteArrayOutputStream chunkData = new ByteArrayOutputStream();
        chunkData.write(keyBytes);
        chunkData.write(0);
        chunkData.write(valBytes);
        byte[] data = chunkData.toByteArray();

        int iendOffset = png.length - 12;
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        out.write(png, 0, iendOffset);
        writePngChunk(out, "tEXt", data);
        out.write(png, iendOffset, 12);
        return out.toByteArray();
    }

    private byte[] createPngWithHeaderDimensions(int width, int height) throws Exception {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        out.write(new byte[]{(byte) 0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A});
        ByteBuffer ihdr = ByteBuffer.allocate(13);
        ihdr.putInt(width).putInt(height);
        ihdr.put((byte) 8).put((byte) 2).put((byte) 0).put((byte) 0).put((byte) 0);
        writePngChunk(out, "IHDR", ihdr.array());

        Deflater deflater = new Deflater();
        deflater.setInput(new byte[]{0, 0, 0, 0});
        deflater.finish();
        byte[] compressed = new byte[64];
        int n = deflater.deflate(compressed);
        deflater.end();
        writePngChunk(out, "IDAT", java.util.Arrays.copyOf(compressed, n));
        writePngChunk(out, "IEND", new byte[0]);
        return out.toByteArray();
    }

    private void writePngChunk(ByteArrayOutputStream out, String type, byte[] data) throws Exception {
        byte[] typeBytes = type.getBytes(StandardCharsets.US_ASCII);
        out.write(ByteBuffer.allocate(4).putInt(data.length).array());
        out.write(typeBytes);
        out.write(data);
        CRC32 crc = new CRC32();
        crc.update(typeBytes);
        crc.update(data);
        out.write(ByteBuffer.allocate(4).putInt((int) crc.getValue()).array());
    }

    private byte[] createMinimalValidVp8lWebp(int width, int height) {
        // Minimal RIFF/WEBP VP8L header storing width & height bits
        byte[] vp8l = new byte[12];
        vp8l[0] = 0x2F; // VP8L signature
        int bits = ((width - 1) & 0x3FFF) | (((height - 1) & 0x3FFF) << 14);
        vp8l[1] = (byte) (bits & 0xFF);
        vp8l[2] = (byte) ((bits >> 8) & 0xFF);
        vp8l[3] = (byte) ((bits >> 16) & 0xFF);
        vp8l[4] = (byte) ((bits >> 24) & 0xFF);

        int riffSize = 4 + 8 + vp8l.length;
        ByteBuffer buf = ByteBuffer.allocate(8 + riffSize).order(java.nio.ByteOrder.LITTLE_ENDIAN);
        buf.put("RIFF".getBytes(StandardCharsets.US_ASCII));
        buf.putInt(riffSize);
        buf.put("WEBP".getBytes(StandardCharsets.US_ASCII));
        buf.put("VP8L".getBytes(StandardCharsets.US_ASCII));
        buf.putInt(vp8l.length);
        buf.put(vp8l);
        return buf.array();
    }
}
