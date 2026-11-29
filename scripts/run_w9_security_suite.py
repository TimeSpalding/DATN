"""
W9 Security Verification, Java Surefire Parser & Validator Latency Benchmark.
1. Runs the automated malicious upload & privacy test matrix against backend-ai (FastAPI TestClient).
2. Benchmarks real CPU overhead (ms) of image upload validation & EXIF sanitization (N=50, 5 warm-ups).
3. Collects JUnit Surefire XML results from backend-java/target/surefire-reports (after `mvn test`).
4. Outputs structured verification artifacts into Evidence/W09/.
"""

from __future__ import annotations

import argparse
import csv
import glob
import io
import json
import os
import struct
import sys
import time
import xml.etree.ElementTree as ET
import zlib
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import numpy as np
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
BACKEND_AI_DIR = os.path.join(ROOT_DIR, "backend-ai")
sys.path.insert(0, BACKEND_AI_DIR)

from app.api.routes import tryon  # noqa: E402
from app.security.file_validator import (  # noqa: E402
    DEFAULT_MAX_IMAGE_SIZE_BYTES,
    sanitize_image_bytes,
    validate_storage_path,
)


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
            "layer": "backend-ai (FastAPI)",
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


def parse_java_surefire_reports(surefire_dir: str) -> dict:
    xml_files = sorted(glob.glob(os.path.join(surefire_dir, "TEST-*.xml")))
    suites = []
    total_tests = 0
    total_failures = 0
    total_errors = 0
    total_skipped = 0
    security_cases = []

    for xml_path in xml_files:
        tree = ET.parse(xml_path)
        root = tree.getroot()
        suite_name = root.attrib.get("name", os.path.basename(xml_path))
        tests = int(root.attrib.get("tests", "0"))
        failures = int(root.attrib.get("failures", "0"))
        errors = int(root.attrib.get("errors", "0"))
        skipped = int(root.attrib.get("skipped", "0"))
        time_s = float(root.attrib.get("time", "0.0"))

        total_tests += tests
        total_failures += failures
        total_errors += errors
        total_skipped += skipped

        suites.append({
            "suite": suite_name,
            "tests": tests,
            "failures": failures,
            "errors": errors,
            "skipped": skipped,
            "timeSec": round(time_s, 4),
        })

        if ".security." in suite_name:
            for tc in root.findall("testcase"):
                tc_name = tc.attrib.get("name", "")
                tc_time = float(tc.attrib.get("time", "0.0"))
                failed = (tc.find("failure") is not None) or (tc.find("error") is not None)
                security_cases.append({
                    "suite": suite_name.split(".")[-1],
                    "testMethod": tc_name,
                    "passed": not failed,
                    "timeMs": round(tc_time * 1000.0, 2),
                })

    passed = total_tests - total_failures - total_errors - total_skipped
    return {
        "executed": len(xml_files) > 0,
        "totalSuites": len(suites),
        "totalTests": total_tests,
        "passed": passed,
        "failures": total_failures,
        "errors": total_errors,
        "skipped": total_skipped,
        "suites": suites,
        "securityCases": security_cases,
    }


def benchmark_validator_latency(warmup: int = 5, runs: int = 50) -> list[dict]:
    samples_dir = os.path.join(ROOT_DIR, "frontend", "public", "samples")
    targets = [
        ("model-1.jpg", "image/jpeg"),
        ("cloth-1.jpg", "image/jpeg"),
        ("cloth-2.webp", "image/webp"),
    ]
    rows = []

    for fname, mime in targets:
        fpath = os.path.join(samples_dir, fname)
        if not os.path.exists(fpath):
            continue
        with open(fpath, "rb") as f:
            raw = f.read()

        for _ in range(warmup):
            sanitize_image_bytes(raw, fname, mime)

        timings_ms = []
        out_size = 0
        dims = (0, 0)
        for _ in range(runs):
            t0 = time.perf_counter()
            res = sanitize_image_bytes(raw, fname, mime)
            timings_ms.append((time.perf_counter() - t0) * 1000.0)
            out_size = len(res.sanitized_bytes)
            dims = (res.width, res.height)

        arr = np.array(timings_ms, dtype=np.float64)
        rows.append({
            "sample": fname,
            "declaredMime": mime,
            "resolution": f"{dims[0]}x{dims[1]}",
            "inputBytes": len(raw),
            "sanitizedBytes": out_size,
            "warmupRuns": warmup,
            "measuredRuns": runs,
            "meanMs": round(float(np.mean(arr)), 2),
            "p50Ms": round(float(np.percentile(arr, 50)), 2),
            "p95Ms": round(float(np.percentile(arr, 95)), 2),
            "maxMs": round(float(np.max(arr)), 2),
        })

    # Also measure fast-fail rejection latency on malicious/bomb inputs (N=50)
    bomb_bytes = _make_png_bomb(50_000, 50_000)
    spoof_bytes = b"PLAIN_TEXT_SPOOFING_IMAGE_JPEG"
    for label, raw, fname, mime in [
        ("malicious_mime_spoof.jpg", spoof_bytes, "spoof.jpg", "image/jpeg"),
        ("pixel_flood_bomb_50kx50k.png", bomb_bytes, "bomb.png", "image/png"),
    ]:
        timings_ms = []
        for _ in range(runs):
            t0 = time.perf_counter()
            try:
                sanitize_image_bytes(raw, fname, mime)
            except Exception:
                pass
            timings_ms.append((time.perf_counter() - t0) * 1000.0)
        arr = np.array(timings_ms, dtype=np.float64)
        rows.append({
            "sample": label,
            "declaredMime": mime,
            "resolution": "blocked_pre_decode",
            "inputBytes": len(raw),
            "sanitizedBytes": 0,
            "warmupRuns": 0,
            "measuredRuns": runs,
            "meanMs": round(float(np.mean(arr)), 3),
            "p50Ms": round(float(np.percentile(arr, 50)), 3),
            "p95Ms": round(float(np.percentile(arr, 95)), 3),
            "maxMs": round(float(np.max(arr)), 3),
        })

    return rows


def main():
    parser = argparse.ArgumentParser(description="Run W9 security verification suite")
    parser.add_argument(
        "--out-dir",
        default=os.path.join(ROOT_DIR, "Evidence", "W09"),
        help="Directory to write W09 evidence files",
    )
    args = parser.parse_args()

    os.makedirs(args.out_dir, exist_ok=True)
    ai_cases = run_backend_ai_matrix()
    surefire_dir = os.path.join(ROOT_DIR, "backend-java", "target", "surefire-reports")
    java_summary = parse_java_surefire_reports(surefire_dir)
    latency_rows = benchmark_validator_latency(warmup=5, runs=50)

    ai_passed = sum(1 for c in ai_cases if c["passed"])
    ai_total = len(ai_cases)

    csv_path = os.path.join(args.out_dir, "validator-latency-metrics.csv")
    if latency_rows:
        with open(csv_path, "w", newline="", encoding="utf-8") as cf:
            writer = csv.DictWriter(cf, fieldnames=list(latency_rows[0].keys()))
            writer.writeheader()
            writer.writerows(latency_rows)

    out_json = os.path.join(args.out_dir, "security-test-results.json")
    report = {
        "week": "W09",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "backendAiMatrix": {
            "target": "backend-ai (FastAPI TestClient)",
            "total": ai_total,
            "passed": ai_passed,
            "failed": ai_total - ai_passed,
            "passRate": round(100.0 * ai_passed / ai_total, 2) if ai_total else 0.0,
            "cases": ai_cases,
        },
        "backendJavaSurefire": java_summary,
        "validatorLatencyBenchmark": latency_rows,
    }

    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, ensure_ascii=False)

    print(f"[Python FastAPI Matrix] {ai_passed}/{ai_total} passed")
    if java_summary["executed"]:
        print(
            f"[Java JUnit Surefire]   {java_summary['passed']}/{java_summary['totalTests']} passed "
            f"across {java_summary['totalSuites']} suites "
            f"({len(java_summary['securityCases'])} W09 security/privacy tests)"
        )
    else:
        print("[Java JUnit Surefire]   Not yet executed (no XML files in target/surefire-reports)")

    print(f"Latency CSV written to: {csv_path}")
    print(f"JSON report written to: {out_json}")

    if ai_passed != ai_total or java_summary["failures"] > 0 or java_summary["errors"] > 0:
        sys.exit(1)


if __name__ == "__main__":
    main()
