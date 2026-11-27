"""
Defense-in-depth image upload security & privacy sanitizer for backend-ai.
"""

from __future__ import annotations

import io
import os
import re
from dataclasses import dataclass

from fastapi import HTTPException, UploadFile
from PIL import Image, ImageOps, UnidentifiedImageError

DEFAULT_MAX_IMAGE_SIZE_BYTES = int(os.environ.get("MAX_UPLOAD_IMAGE_BYTES", str(10 * 1024 * 1024)))
MAX_IMAGE_WIDTH = 8192
MAX_IMAGE_HEIGHT = 8192
MAX_IMAGE_PIXELS = 25_000_000

ALLOWED_EXTENSIONS = {"jpg", "jpeg", "png", "webp"}
ALLOWED_MIME_TYPES = {"image/jpeg", "image/png", "image/webp"}

_DANGEROUS_STEM_PATTERN = re.compile(
    r".*\.(php|phtml|phar|jsp|jspx|asp|aspx|sh|bash|exe|bat|cmd|ps1|py|pl|cgi|svg|html|htm|js|mjs)\..*",
    re.IGNORECASE,
)

# Enforce Pillow decompression-bomb threshold explicitly (PIL throws DecompressionBombError > 2*MAX_IMAGE_PIXELS;
# we also enforce exact MAX_IMAGE_PIXELS below before calling load()).
Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS


@dataclass(frozen=True)
class ValidatedUploadImage:
    sanitized_bytes: bytes
    detected_mime_type: str
    canonical_extension: str
    sanitized_filename: str
    width: int
    height: int


def validate_storage_path(storage_path: str) -> str:
    """Prevent path traversal or null-byte injection on MinIO object keys."""
    if not storage_path or not isinstance(storage_path, str):
        raise ValueError("storagePath must not be empty")
    lower = storage_path.lower()
    if (
        "\x00" in storage_path
        or "%00" in lower
        or ".." in storage_path
        or "\\" in storage_path
        or storage_path.startswith("/")
    ):
        raise ValueError("Unsafe storagePath contains path traversal or invalid characters")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in storage_path):
        raise ValueError("Unsafe storagePath contains control characters")
    return storage_path


def _validate_filename(filename: str | None) -> str:
    if not filename or not filename.strip():
        return "upload"
    lower = filename.lower()
    if "\x00" in filename or "%00" in lower or ".." in filename or "/" in filename or "\\" in filename:
        raise HTTPException(
            status_code=400,
            detail="Filename contains unsafe path traversal or null-byte characters",
        )
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in filename):
        raise HTTPException(status_code=400, detail="Filename contains invalid control characters")
    if _DANGEROUS_STEM_PATTERN.match(filename):
        raise HTTPException(
            status_code=415,
            detail="Double-extension with executable or script suffix is not allowed",
        )
    if "." in filename:
        ext = filename.rsplit(".", 1)[1].lower()
        if not ext or ext not in ALLOWED_EXTENSIONS:
            raise HTTPException(
                status_code=415,
                detail="Unsupported file extension. Only JPG, PNG and WebP are allowed",
            )
    return filename.strip()


def _validate_declared_content_type(content_type: str | None) -> str:
    if not content_type or not content_type.strip():
        raise HTTPException(
            status_code=415,
            detail="Content-Type must be image/jpeg, image/png, or image/webp",
        )
    base_type = content_type.split(";")[0].strip().lower()
    if base_type == "image/jpg":
        base_type = "image/jpeg"
    if base_type not in ALLOWED_MIME_TYPES:
        raise HTTPException(
            status_code=415,
            detail="Only JPG, PNG and WebP images are supported",
        )
    return base_type


def _detect_magic_mime_type(data: bytes) -> str | None:
    if len(data) >= 3 and data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if len(data) >= 8 and data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def _scan_polyglot_payload(data: bytes) -> None:
    lowered = data.lower()
    for token in (b"<?php", b"<script", b"javascript:", b"<svg ", b"<svg>", b"<svg/", b"<svg\n", b"<svg\r", b"<svg\t"):
        if token in lowered:
            raise HTTPException(
                status_code=415,
                detail="Uploaded image contains prohibited active script signature",
            )
    if b"<svg" in lowered[:1024]:
        raise HTTPException(
            status_code=415,
            detail="SVG script content is not allowed",
        )


async def _read_bounded_bytes(upload: UploadFile, max_size_bytes: int) -> bytes:
    chunks: list[bytes] = []
    total = 0
    chunk_size = 1024 * 1024  # 1 MiB
    while True:
        chunk = await upload.read(chunk_size)
        if not chunk:
            break
        total += len(chunk)
        if total > max_size_bytes:
            raise HTTPException(
                status_code=413,
                detail=f"File size exceeds maximum limit of {max_size_bytes} bytes",
            )
        chunks.append(chunk)
    return b"".join(chunks)


def sanitize_image_bytes(
    raw_bytes: bytes,
    filename: str | None,
    content_type: str | None,
    max_size_bytes: int = DEFAULT_MAX_IMAGE_SIZE_BYTES,
) -> ValidatedUploadImage:
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Image file must not be empty")
    if len(raw_bytes) > max_size_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"File size exceeds maximum limit of {max_size_bytes} bytes",
        )

    sanitized_name = _validate_filename(filename)
    _validate_declared_content_type(content_type)

    detected_mime = _detect_magic_mime_type(raw_bytes)
    if not detected_mime:
        raise HTTPException(
            status_code=415,
            detail="File binary signature does not match supported image formats (JPG, PNG, WebP)",
        )

    _scan_polyglot_payload(raw_bytes)

    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            width, height = img.size
            if width <= 0 or height <= 0:
                raise HTTPException(status_code=400, detail="Image dimensions must be positive")
            if width > MAX_IMAGE_WIDTH or height > MAX_IMAGE_HEIGHT or (width * height) > MAX_IMAGE_PIXELS:
                raise HTTPException(
                    status_code=400,
                    detail=f"Image dimensions ({width}x{height}) exceed safe processing limits",
                )
            # Full pixel load catches truncated/corrupted streams and decompression bombs
            img.load()
            clean_img = ImageOps.exif_transpose(img)
            norm_w, norm_h = clean_img.size

            out = io.BytesIO()
            if detected_mime == "image/jpeg":
                if clean_img.mode != "RGB":
                    clean_img = clean_img.convert("RGB")
                clean_img.save(out, format="JPEG", quality=95)
                canonical_ext = ".jpg"
            elif detected_mime == "image/png":
                if clean_img.mode not in ("RGB", "RGBA", "L", "LA"):
                    clean_img = clean_img.convert("RGBA")
                clean_img.save(out, format="PNG")
                canonical_ext = ".png"
            else:
                if clean_img.mode not in ("RGB", "RGBA"):
                    clean_img = clean_img.convert("RGBA" if "A" in clean_img.mode else "RGB")
                clean_img.save(out, format="WEBP", quality=95)
                canonical_ext = ".webp"

            return ValidatedUploadImage(
                sanitized_bytes=out.getvalue(),
                detected_mime_type=detected_mime,
                canonical_extension=canonical_ext,
                sanitized_filename=sanitized_name,
                width=norm_w,
                height=norm_h,
            )
    except HTTPException:
        raise
    except Image.DecompressionBombError as exc:
        raise HTTPException(
            status_code=400,
            detail="Image triggers decompression bomb safety limit",
        ) from exc
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as exc:
        raise HTTPException(
            status_code=400,
            detail="Corrupted or malformed image payload",
        ) from exc


async def validate_and_sanitize_upload(
    upload: UploadFile,
    max_size_bytes: int = DEFAULT_MAX_IMAGE_SIZE_BYTES,
) -> ValidatedUploadImage:
    if upload is None:
        raise HTTPException(status_code=400, detail="Image upload is required")
    _validate_filename(upload.filename)
    _validate_declared_content_type(upload.content_type)
    raw_bytes = await _read_bounded_bytes(upload, max_size_bytes)
    return sanitize_image_bytes(
        raw_bytes=raw_bytes,
        filename=upload.filename,
        content_type=upload.content_type,
        max_size_bytes=max_size_bytes,
    )
