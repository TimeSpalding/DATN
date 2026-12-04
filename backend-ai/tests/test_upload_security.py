"""
Automated File Upload & Privacy Security Test Suite for backend-ai.
Tests TC-01 through TC-10 (malicious file payloads, MIME spoofing, polyglot,
path traversal, oversized payload, decompression bomb, SVG XSS, corrupted image,
EXIF GPS sanitization, and repository sample compatibility).
"""

import glob
import io
import os
import struct
import sys
import zlib
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.api.routes import tryon
from app.security.file_validator import (
    DEFAULT_MAX_IMAGE_SIZE_BYTES,
    sanitize_image_bytes,
    validate_storage_path,
)


def _create_valid_image_bytes(fmt: str = "JPEG", size: tuple[int, int] = (32, 32)) -> bytes:
    img = Image.new("RGB", size, color=(120, 150, 200))
    buf = io.BytesIO()
    img.save(buf, format=fmt)
    return buf.getvalue()


def _create_jpeg_with_gps_and_orientation(orientation: int = 6) -> bytes:
    img = Image.new("RGB", (40, 20), color=(200, 100, 50))
    exif = Image.Exif()
    exif[271] = "Apple"        # Make
    exif[272] = "iPhone 16"    # Model
    exif[274] = orientation    # Orientation (6 = 90 deg CW)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif)
    return buf.getvalue()


def _create_png_bomb(width: int = 50_000, height: int = 50_000) -> bytes:
    def chunk(ctype: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)

    sig = b"\x89PNG\r\n\x1a\n"
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(b"\x00\x00\x00\x00")
    return sig + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


@pytest.fixture
def tryon_client():
    app = FastAPI()
    app.include_router(tryon.router)
    return TestClient(app)


def test_valid_jpeg_png_webp_and_repo_samples_accepted(tryon_client):
    # Check real sample images including cloth-2.webp (JPEG bytes inside .webp name)
    sample_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "frontend", "public", "samples"))
    samples = glob.glob(os.path.join(sample_dir, "*"))
    assert len(samples) > 0, "Expected sample images in frontend/public/samples"

    for sample_path in samples:
        with open(sample_path, "rb") as f:
            raw = f.read()
        ext = os.path.splitext(sample_path)[1].lower()
        mime = "image/webp" if ext == ".webp" else "image/jpeg"
        res = sanitize_image_bytes(raw, os.path.basename(sample_path), mime)
        assert res.width > 0 and res.height > 0
        assert len(res.sanitized_bytes) > 0

    for fmt, ext, mime in [
        ("JPEG", "ok.jpg", "image/jpeg"),
        ("PNG", "ok.png", "image/png"),
        ("WEBP", "ok.webp", "image/webp"),
    ]:
        res = sanitize_image_bytes(_create_valid_image_bytes(fmt), ext, mime)
        assert res.detected_mime_type == mime


def test_privacy_exif_stripped_and_orientation_preserved_on_tryon_forward(tryon_client, monkeypatch):
    test_url = "https://catvton-test.internal.local/api/tryon"
    monkeypatch.setattr(tryon, "CATVTON_SERVICE_URL", test_url)
    monkeypatch.setenv("CATVTON_SERVICE_URL", test_url)

    person_with_exif = _create_jpeg_with_gps_and_orientation(orientation=6)
    cloth_jpg = _create_valid_image_bytes("JPEG")

    captured_files = {}
    captured_urls = []

    async def fake_post(url, headers=None, files=None, data=None):
        captured_urls.append(url)
        captured_files.update(files)
        resp = MagicMock()
        resp.status_code = 200
        resp.content = _create_valid_image_bytes("PNG")
        resp.headers = {"content-type": "image/png"}
        return resp

    mock_client = AsyncMock()
    mock_client.__aenter__.return_value = mock_client
    mock_client.post = AsyncMock(side_effect=fake_post)

    with patch("app.api.routes.tryon.httpx.AsyncClient", return_value=mock_client):
        resp = tryon_client.post(
            "/api/v1/tryon",
            files={
                "person_image": ("iphone.jpg", person_with_exif, "image/jpeg"),
                "cloth_image": ("cloth.jpg", cloth_jpg, "image/jpeg"),
            },
            data={"category": "upper"},
        )

    assert resp.status_code == 200
    assert captured_urls == [test_url]
    forwarded_bytes = captured_files["person_image"][1]
    with Image.open(io.BytesIO(forwarded_bytes)) as clean_im:
        assert len(clean_im.getexif()) == 0
        # 40x20 image with EXIF Orientation 6 becomes 20x40 upright portrait after exif_transpose
        assert clean_im.size == (20, 40)


def test_tryon_returns_503_when_catvton_service_url_unset(tryon_client, monkeypatch):
    monkeypatch.setattr(tryon, "CATVTON_SERVICE_URL", "")
    monkeypatch.delenv("CATVTON_SERVICE_URL", raising=False)

    person = _create_valid_image_bytes("JPEG")
    cloth = _create_valid_image_bytes("JPEG")

    resp = tryon_client.post(
        "/api/v1/tryon",
        files={
            "person_image": ("person.jpg", person, "image/jpeg"),
            "cloth_image": ("cloth.jpg", cloth, "image/jpeg"),
        },
        data={"category": "upper"},
    )
    assert resp.status_code == 503


def test_tryon_returns_502_when_catvton_service_url_has_invalid_scheme(tryon_client, monkeypatch):
    monkeypatch.setattr(tryon, "CATVTON_SERVICE_URL", "ftp://invalid-catvton-host/api/tryon")
    monkeypatch.setenv("CATVTON_SERVICE_URL", "ftp://invalid-catvton-host/api/tryon")

    person = _create_valid_image_bytes("JPEG")
    cloth = _create_valid_image_bytes("JPEG")

    resp = tryon_client.post(
        "/api/v1/tryon",
        files={
            "person_image": ("person.jpg", person, "image/jpeg"),
            "cloth_image": ("cloth.jpg", cloth, "image/jpeg"),
        },
        data={"category": "upper"},
    )
    assert resp.status_code == 502


def test_tc01_executable_and_webshell_rejected(tryon_client):
    cloth = _create_valid_image_bytes("JPEG")
    for fname, ctype, content in [
        ("test_script.php", "application/x-php", b"<?php /* security-test-marker */ ?>"),
        ("test_script.sh", "text/x-sh", b"#!/bin/sh\necho test\n"),
        ("test_binary.exe", "application/octet-stream", b"NOT_AN_IMAGE_BINARY_STREAM"),
    ]:
        r = tryon_client.post(
            "/api/v1/tryon",
            files={
                "person_image": (fname, content, ctype),
                "cloth_image": ("cloth.jpg", cloth, "image/jpeg"),
            },
            data={"category": "upper"},
        )
        assert r.status_code == 415


def test_tc02_mime_spoofing_rejected(tryon_client):
    cloth = _create_valid_image_bytes("JPEG")
    r = tryon_client.post(
        "/api/v1/tryon",
        files={
            "person_image": ("spoofed.jpg", b"PLAIN_TEXT_SPOOFING_IMAGE_JPEG", "image/jpeg"),
            "cloth_image": ("cloth.jpg", cloth, "image/jpeg"),
        },
        data={"category": "upper"},
    )
    assert r.status_code == 415


def test_tc03_polyglot_embedded_payload_rejected(tryon_client):
    polyglot = _create_valid_image_bytes("JPEG") + b"\n<?php /* polyglot-test-tail */ ?>"
    cloth = _create_valid_image_bytes("JPEG")
    r = tryon_client.post(
        "/api/v1/tryon",
        files={
            "person_image": ("poly.jpg", polyglot, "image/jpeg"),
            "cloth_image": ("cloth.jpg", cloth, "image/jpeg"),
        },
        data={"category": "upper"},
    )
    assert r.status_code == 415


def test_tc04_path_traversal_filename_and_storage_path_rejected(tryon_client):
    jpg = _create_valid_image_bytes("JPEG")
    for bad_name in ["../../../../etc/passwd.jpg", "..\\..\\windows\\win.ini.jpg"]:
        r = tryon_client.post(
            "/api/v1/tryon",
            files={
                "person_image": (bad_name, jpg, "image/jpeg"),
                "cloth_image": ("cloth.jpg", jpg, "image/jpeg"),
            },
            data={"category": "upper"},
        )
        assert r.status_code == 400

    for bad_path in ["../secret.jpg", "..\\secret.jpg", "/etc/passwd", "a%00b.jpg", ""]:
        with pytest.raises(ValueError):
            validate_storage_path(bad_path)

    assert validate_storage_path("tryon/person/abc-123.jpg") == "tryon/person/abc-123.jpg"


def test_tc05_oversized_upload_rejected_with_413(tryon_client):
    oversized = b"\xff\xd8\xff\xe0" + b"0" * DEFAULT_MAX_IMAGE_SIZE_BYTES
    cloth = _create_valid_image_bytes("JPEG")
    r = tryon_client.post(
        "/api/v1/tryon",
        files={
            "person_image": ("huge.jpg", oversized, "image/jpeg"),
            "cloth_image": ("cloth.jpg", cloth, "image/jpeg"),
        },
        data={"category": "upper"},
    )
    assert r.status_code == 413


def test_tc06_pixel_flood_decompression_bomb_rejected(tryon_client):
    bomb_png = _create_png_bomb(50_000, 50_000)
    cloth = _create_valid_image_bytes("JPEG")
    r = tryon_client.post(
        "/api/v1/tryon",
        files={
            "person_image": ("bomb.png", bomb_png, "image/png"),
            "cloth_image": ("cloth.jpg", cloth, "image/jpeg"),
        },
        data={"category": "upper"},
    )
    assert r.status_code == 400


def test_tc07_svg_xss_rejected(tryon_client):
    svg = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert("XSS")</script></svg>'
    cloth = _create_valid_image_bytes("JPEG")
    r = tryon_client.post(
        "/api/v1/tryon",
        files={
            "person_image": ("xss.svg", svg, "image/svg+xml"),
            "cloth_image": ("cloth.jpg", cloth, "image/jpeg"),
        },
        data={"category": "upper"},
    )
    assert r.status_code == 415


def test_tc08_corrupted_truncated_image_rejected(tryon_client):
    broken = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00"
    cloth = _create_valid_image_bytes("JPEG")
    r = tryon_client.post(
        "/api/v1/tryon",
        files={
            "person_image": ("broken.jpg", broken, "image/jpeg"),
            "cloth_image": ("cloth.jpg", cloth, "image/jpeg"),
        },
        data={"category": "upper"},
    )
    assert r.status_code == 400


def test_tc10_null_byte_and_double_extension_rejected(tryon_client):
    jpg = _create_valid_image_bytes("JPEG")
    r1 = tryon_client.post(
        "/api/v1/tryon",
        files={
            "person_image": ("shell.php%00.jpg", jpg, "image/jpeg"),
            "cloth_image": ("cloth.jpg", jpg, "image/jpeg"),
        },
        data={"category": "upper"},
    )
    assert r1.status_code == 400

    r2 = tryon_client.post(
        "/api/v1/tryon",
        files={
            "person_image": ("shell.php.jpg", jpg, "image/jpeg"),
            "cloth_image": ("cloth.jpg", jpg, "image/jpeg"),
        },
        data={"category": "upper"},
    )
    assert r2.status_code == 415
