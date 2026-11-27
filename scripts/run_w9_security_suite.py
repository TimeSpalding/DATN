"""
W9 Security Verification & Evidence Generator.
Runs the automated malicious upload & privacy test matrix against backend-ai (FastAPI TestClient)
and outputs structured verification results to Evidence/W09/security-test-results.json.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import struct
import sys
import zlib
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
BACKEND_AI_DIR = os.path.join(ROOT_DIR, "backend-ai")
sys.path.insert(0, BACKEND_AI_DIR)

from app.api.routes import tryon  # noqa: E402
from app.security.file_validator import DEFAULT_MAX_IMAGE_SIZE_BYTES, validate_storage_path  # noqa: E402


def _make_jpeg(size=(32, 32), exif: Image.Exif | None = None) -> bytes:
    img = Image.new("RGB", size, color=(90, 140, 200))
    buf = io.BytesIO()
    if exif is not None:
        img.save(buf, format="JPEG", exif=exif)
    else:
        img.save(buf, format="JPEG")
    return buf.getvalue()


def _make_png_bomb(width=50_000, height=50_000) -> bytes:
    def chunk(ctype: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)

    sig = b"\x89PNG\r\n\x1a\n"
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(b"\x00\x00\x00\x00")
    return sig + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def run_backend_ai_matrix() -> list[dict]:
    app = FastAPI()
    app.include_router(tryon.router)
    client = TestClient(app)

    valid_cloth = _make_jpeg()
    valid_person = _make_jpeg()
    results = []

    def record(case_id: str, name: str, expected_statuses: list[int], actual_status: int, detail: str):
        results.append({
            "caseId": case_id,
            "name": name,
            "expectedStatuses": expected_statuses,
            "actualStatus": actual_status,
            "passed": actual_status in expected_statuses,
            "detail": detail,
        })

    # TC-01: Script & binary extensions
    for ext, mime, body in [
        ("test_script.php", "application/x-php", b"<?php /* security test marker */ ?>"),
        ("test_binary.exe", "application/octet-stream", b"NOT_AN_IMAGE_BINARY_STREAM"),
    ]:
        r = client.post(
            "/api/v1/tryon",
            files={"person_image": (ext, body, mime), "cloth_image": ("c.jpg", valid_cloth, "image/jpeg")},
            data={"category": "upper"},
        )
        record(f"TC-01-{ext}", f"Disallowed extension/type ({ext})", [415], r.status_code, r.json().get("detail", ""))

    # TC-02: MIME Spoofing
    r = client.post(
        "/api/v1/tryon",
        files={
            "person_image": ("spoofed.jpg", b"PLAIN_TEXT_NOT_JPEG_MAGIC", "image/jpeg"),
            "cloth_image": ("c.jpg", valid_cloth, "image/jpeg"),
        },
        data={"category": "upper"},
    )
    record("TC-02", "MIME Spoofing (non-image content claiming image/jpeg)", [415], r.status_code, r.json().get("detail", ""))

    # TC-03: Polyglot payload
    poly = valid_person + b"\n<?php /* polyglot test tail */ ?>"
    r = client.post(
        "/api/v1/tryon",
        files={"person_image": ("poly.jpg", poly, "image/jpeg"), "cloth_image": ("c.jpg", valid_cloth, "image/jpeg")},
        data={"category": "upper"},
    )
    record("TC-03", "Polyglot JPEG with embedded PHP tag", [415], r.status_code, r.json().get("detail", ""))

    # TC-04: Path traversal filename & storagePath
    r = client.post(
        "/api/v1/tryon",
        files={
            "person_image": ("../../../../etc/passwd.jpg", valid_person, "image/jpeg"),
            "cloth_image": ("c.jpg", valid_cloth, "image/jpeg"),
        },
        data={"category": "upper"},
    )
    record("TC-04-filename", "Path traversal upload filename", [400], r.status_code, r.json().get("detail", ""))

    try:
        validate_storage_path("../../secret.jpg")
        record("TC-04-storagePath", "MinIO storagePath traversal", [400], 200, "UNEXPECTED_ALLOW")
    except ValueError as exc:
        record("TC-04-storagePath", "MinIO storagePath traversal", [400], 400, str(exc))

    # TC-05: Oversized file (>10MB)
    huge = b"\xff\xd8\xff\xe0" + b"0" * DEFAULT_MAX_IMAGE_SIZE_BYTES
    r = client.post(
        "/api/v1/tryon",
        files={"person_image": ("huge.jpg", huge, "image/jpeg"), "cloth_image": ("c.jpg", valid_cloth, "image/jpeg")},
        data={"category": "upper"},
    )
    record("TC-05", "Oversized payload (>10MB)", [413], r.status_code, r.json().get("detail", ""))

    # TC-06: Pixel flood / decompression bomb
    bomb = _make_png_bomb(50_000, 50_000)
    r = client.post(
        "/api/v1/tryon",
        files={"person_image": ("bomb.png", bomb, "image/png"), "cloth_image": ("c.jpg", valid_cloth, "image/jpeg")},
        data={"category": "upper"},
    )
    record("TC-06", "Pixel flood / Decompression Bomb (50000x50000)", [400], r.status_code, r.json().get("detail", ""))

    # TC-07: SVG Stored XSS
    svg = b'<svg xmlns="http://www.w3.org/2000/svg"><script>/* xss test */</script></svg>'
    r = client.post(
        "/api/v1/tryon",
        files={"person_image": ("xss.svg", svg, "image/svg+xml"), "cloth_image": ("c.jpg", valid_cloth, "image/jpeg")},
        data={"category": "upper"},
    )
    record("TC-07", "SVG Stored XSS upload", [415], r.status_code, r.json().get("detail", ""))

    # TC-08: Corrupted / truncated JPEG
    broken = b"\xff\xd8\xff\xe0\x00\x10JFIF"
    r = client.post(
        "/api/v1/tryon",
        files={"person_image": ("broken.jpg", broken, "image/jpeg"), "cloth_image": ("c.jpg", valid_cloth, "image/jpeg")},
        data={"category": "upper"},
    )
    record("TC-08", "Corrupted / truncated JPEG", [400], r.status_code, r.json().get("detail", ""))

    # TC-10: Null byte & double extension
    r_null = client.post(
        "/api/v1/tryon",
        files={
            "person_image": ("upload.php%00.jpg", valid_person, "image/jpeg"),
            "cloth_image": ("c.jpg", valid_cloth, "image/jpeg"),
        },
        data={"category": "upper"},
    )
    record("TC-10-null", "Null-byte injection filename", [400], r_null.status_code, r_null.json().get("detail", ""))

    r_dbl = client.post(
        "/api/v1/tryon",
        files={
            "person_image": ("upload.php.jpg", valid_person, "image/jpeg"),
            "cloth_image": ("c.jpg", valid_cloth, "image/jpeg"),
        },
        data={"category": "upper"},
    )
    record("TC-10-double", "Executable double-extension (upload.php.jpg)", [415], r_dbl.status_code, r_dbl.json().get("detail", ""))

    # Privacy EXIF stripping check on legitimate upload
    exif = Image.Exif()
    exif[271] = "Apple"
    exif[272] = "iPhone 16"
    exif[274] = 6
    person_exif = _make_jpeg((40, 20), exif=exif)

    captured = {}

    async def fake_post(url, headers=None, files=None, data=None):
        captured.update(files)
        resp = MagicMock()
        resp.status_code = 200
        resp.content = _make_jpeg()
        resp.headers = {"content-type": "image/png"}
        return resp

    mock_client = AsyncMock()
    mock_client.__aenter__.return_value = mock_client
    mock_client.post = AsyncMock(side_effect=fake_post)

    with patch("app.api.routes.tryon.httpx.AsyncClient", return_value=mock_client):
        r_ok = client.post(
            "/api/v1/tryon",
            files={
                "person_image": ("mobile.jpg", person_exif, "image/jpeg"),
                "cloth_image": ("c.jpg", valid_cloth, "image/jpeg"),
            },
            data={"category": "upper"},
        )

    exif_stripped = False
    if r_ok.status_code == 200 and "person_image" in captured:
        with Image.open(io.BytesIO(captured["person_image"][1])) as clean_im:
            exif_stripped = len(clean_im.getexif()) == 0 and clean_im.size == (20, 40)

    record(
        "PRIVACY-EXIF",
        "Legitimate JPEG accepted & EXIF GPS/device tags stripped cleanly",
        [200],
        r_ok.status_code if exif_stripped else 500,
        "EXIF stripped and portrait orientation normalized" if exif_stripped else "EXIF check failed",
    )

    return results


def main():
    parser = argparse.ArgumentParser(description="Run W9 security verification suite")
    parser.add_argument(
        "--out",
        default=os.path.join(ROOT_DIR, "Evidence", "W09", "security-test-results.json"),
        help="Path to write JSON results",
    )
    args = parser.parse_args()

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    cases = run_backend_ai_matrix()
    passed = sum(1 for c in cases if c["passed"])
    total = len(cases)

    report = {
        "week": "W09",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "target": "backend-ai (FastAPI TestClient)",
        "summary": {
            "total": total,
            "passed": passed,
            "failed": total - passed,
            "passRate": round(100.0 * passed / total, 2) if total else 0.0,
        },
        "cases": cases,
    }

    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, ensure_ascii=False)

    print(f"Security test suite completed: {passed}/{total} passed ({report['summary']['passRate']}%)")
    print(f"Report written to: {args.out}")
    for c in cases:
        flag = "PASS" if c["passed"] else "FAIL"
        print(f"  [{flag}] {c['caseId']:<18} HTTP {c['actualStatus']} - {c['name']}")

    if passed != total:
        sys.exit(1)


if __name__ == "__main__":
    main()
