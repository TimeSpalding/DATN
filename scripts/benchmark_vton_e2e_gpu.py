"""End-to-End GPU VTON verification through the live Java API + RabbitMQ + FastAPI Worker + Kaggle T4 GPU.

Measures real end-to-end latency for the deliverable configuration (DDIM 50 steps + FP16 + V3)
and saves complete JSON evidence plus downloaded PNG outputs in `Evidence/vton_e2e_gpu/`.
"""

from datetime import datetime, timezone
import io
import json
import os
from pathlib import Path
import statistics
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from PIL import Image

REPO_ROOT = Path(__file__).resolve().parents[1]
API = os.environ.get("VISUAL_SEARCH_API_URL", "http://127.0.0.1:8080/visual-search/v1")
GPU_HEALTH = os.environ.get("CATVTON_HEALTH_URL", "http://127.0.0.1:8001/api/health")
INPUT_DIR = Path(os.environ.get("VTON_E2E_INPUT_DIR", str(REPO_ROOT / "evaluation" / "step6_kiem_chung_tay_input")))
OUT_DIR = Path(os.environ.get("VTON_E2E_OUT_DIR", str(REPO_ROOT / "Evidence" / "vton_e2e_gpu")))

PAIRS = [
    ("E2E-01", INPUT_DIR / "people" / "s1.jpg", INPUT_DIR / "cloth" / "v1.jpg", "upper"),
    ("E2E-02", INPUT_DIR / "people" / "s2.jpg", INPUT_DIR / "cloth" / "v2.jpg", "upper"),
    ("E2E-03", INPUT_DIR / "people" / "s3.jpg", INPUT_DIR / "cloth" / "v3.jpg", "upper"),
]


def http_json(url: str, method: str = "GET", headers: dict | None = None, body: bytes | None = None, timeout: float = 30.0):
    req = Request(url, data=body, headers=headers or {}, method=method)
    t0 = time.perf_counter()
    try:
        with urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            ms = round((time.perf_counter() - t0) * 1000, 2)
            return resp.status, json.loads(raw.decode("utf-8")), ms
    except HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="ignore")
        ms = round((time.perf_counter() - t0) * 1000, 2)
        try:
            data = json.loads(raw)
        except Exception:
            data = {"raw": raw[:300]}
        return exc.code, data, ms


def get_jwt_token() -> str:
    creds = {
        "username": "vton_e2e_tester",
        "email": "vton_e2e_tester@example.com",
        "password": "StrongPassword@2026!",
    }
    # Try login first; register if not existing
    st, data, _ = http_json(
        f"{API}/auth/login",
        method="POST",
        headers={"Content-Type": "application/json"},
        body=json.dumps({"usernameOrEmail": creds["username"], "password": creds["password"]}).encode("utf-8"),
    )
    if st == 200 and data.get("data", {}).get("accessToken"):
        return data["data"]["accessToken"]

    st_reg, reg_data, _ = http_json(
        f"{API}/auth/register",
        method="POST",
        headers={"Content-Type": "application/json"},
        body=json.dumps(creds).encode("utf-8"),
    )
    if st_reg in (200, 201) and reg_data.get("data", {}).get("accessToken"):
        return reg_data["data"]["accessToken"]

    # Fallback login with username field name variations
    for login_payload in (
        {"username": creds["username"], "password": creds["password"]},
        {"email": creds["email"], "password": creds["password"]},
    ):
        st2, d2, _ = http_json(
            f"{API}/auth/login",
            method="POST",
            headers={"Content-Type": "application/json"},
            body=json.dumps(login_payload).encode("utf-8"),
        )
        if st2 == 200 and d2.get("data", {}).get("accessToken"):
            return d2["data"]["accessToken"]
    raise RuntimeError(f"Auth failed: login={st}/{data}, register={st_reg}/{reg_data}")


def build_multipart(person_path: Path, cloth_path: Path, category: str) -> tuple[bytes, str]:
    boundary = "----DATNVtonE2EBoundary20261215"
    parts = []

    def add_field(name: str, value: str):
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n".encode("utf-8")
        )

    def add_file(name: str, path: Path):
        parts.append(
            (
                f"--{boundary}\r\n"
                f"Content-Disposition: form-data; name=\"{name}\"; filename=\"{path.name}\"\r\n"
                f"Content-Type: image/jpeg\r\n\r\n"
            ).encode("utf-8")
            + path.read_bytes()
            + b"\r\n"
        )

    add_file("person_image", person_path)
    add_file("cloth_image", cloth_path)
    add_field("category", category)
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    started_utc = datetime.now(timezone.utc).isoformat()

    h_st, health_data, h_ms = http_json(
        GPU_HEALTH, headers={"ngrok-skip-browser-warning": "true"}, timeout=15.0
    )
    print(f"[HEALTH] HTTP={h_st} ({h_ms} ms): {health_data}", flush=True)
    if h_st != 200 or health_data.get("status") != "HEALTHY":
        raise RuntimeError(f"GPU health check failed: {h_st} {health_data}")

    token = get_jwt_token()
    auth_hdr = {"Authorization": f"Bearer {token}"}
    print("[AUTH] Obtained JWT token", flush=True)

    runs = []
    for case_id, person_p, cloth_p, category in PAIRS:
        print(f"\n[{case_id}] Submitting {person_p.name} + {cloth_p.name} ({category})...", flush=True)
        body, ctype = build_multipart(person_p, cloth_p, category)
        t_e2e_start = time.perf_counter()
        sub_st, sub_json, submit_ms = http_json(
            f"{API}/tryon",
            method="POST",
            headers={**auth_hdr, "Content-Type": ctype},
            body=body,
            timeout=30.0,
        )
        print(f"  POST /tryon -> HTTP={sub_st} submit_ms={submit_ms} body={sub_json}", flush=True)
        if sub_st != 202:
            runs.append({"case_id": case_id, "error": f"POST HTTP {sub_st}: {sub_json}"})
            continue

        d = sub_json["data"]
        job_id = d["jobId"]
        history_id = d["historyId"]

        poll_count = 0
        final_payload = None
        deadline = time.perf_counter() + 260.0
        while time.perf_counter() < deadline:
            time.sleep(2.0)
            poll_count += 1
            pst, pjson, pms = http_json(f"{API}/tryon/jobs/{job_id}", headers=auth_hdr, timeout=15.0)
            status = (pjson.get("data") or {}).get("status")
            if poll_count % 10 == 0 or status in ("COMPLETED", "FAILED"):
                elapsed_s = round(time.perf_counter() - t_e2e_start, 2)
                print(f"  poll #{poll_count} ({elapsed_s}s): HTTP={pst} status={status}", flush=True)
            if status in ("COMPLETED", "FAILED"):
                final_payload = pjson.get("data")
                break

        e2e_ms = round((time.perf_counter() - t_e2e_start) * 1000, 2)
        if not final_payload or final_payload.get("status") != "COMPLETED":
            runs.append({
                "case_id": case_id,
                "job_id": job_id,
                "history_id": history_id,
                "submit_http": sub_st,
                "submit_ms": submit_ms,
                "poll_count": poll_count,
                "e2e_ms": e2e_ms,
                "final": final_payload,
                "status": "FAILED_OR_TIMEOUT",
            })
            continue

        # Download result PNG via authenticated history endpoint
        img_url = f"{API}/tryon/history/{history_id}/image/result"
        t_dl = time.perf_counter()
        req = Request(img_url, headers=auth_hdr)
        with urlopen(req, timeout=30.0) as resp:
            img_bytes = resp.read()
            dl_http = resp.status
            dl_ctype = resp.headers.get("Content-Type")
        dl_ms = round((time.perf_counter() - t_dl) * 1000, 2)

        with Image.open(io.BytesIO(img_bytes)) as im:
            width, height = im.size
            fmt = im.format

        saved_png = OUT_DIR / f"{case_id}_{person_p.stem}_{cloth_p.stem}.png"
        saved_png.write_bytes(img_bytes)

        # Verify unauthenticated request is rejected
        unauth_http = None
        try:
            with urlopen(Request(img_url), timeout=10.0) as r_u:
                unauth_http = r_u.status
        except HTTPError as exc:
            unauth_http = exc.code

        row = {
            "case_id": case_id,
            "person": person_p.name,
            "cloth": cloth_p.name,
            "category": category,
            "job_id": job_id,
            "history_id": history_id,
            "submit_http": sub_st,
            "submit_ms": submit_ms,
            "poll_count": poll_count,
            "worker_processing_time_ms": final_payload.get("processingTimeMs"),
            "e2e_total_ms": e2e_ms,
            "e2e_total_s": round(e2e_ms / 1000.0, 2),
            "result_download_http": dl_http,
            "result_download_ms": dl_ms,
            "result_content_type": dl_ctype,
            "result_bytes": len(img_bytes),
            "result_dimensions": [width, height],
            "result_format": fmt,
            "unauth_history_image_http": unauth_http,
            "saved_file": saved_png.name,
            "status": "COMPLETED",
        }
        print("  DONE:", json.dumps(row, ensure_ascii=False), flush=True)
        runs.append(row)

    completed = [r for r in runs if r.get("status") == "COMPLETED"]
    summary = {
        "started_at_utc": started_utc,
        "finished_at_utc": datetime.now(timezone.utc).isoformat(),
        "api_base": API,
        "gpu_health_snapshot": health_data,
        "gpu_health_ms": h_ms,
        "total_jobs": len(runs),
        "completed_jobs": len(completed),
        "submit_ms_mean": round(statistics.mean(r["submit_ms"] for r in completed), 2) if completed else None,
        "worker_processing_s_mean": round(statistics.mean(r["worker_processing_time_ms"] / 1000.0 for r in completed), 2) if completed else None,
        "worker_processing_s_median": round(statistics.median(r["worker_processing_time_ms"] / 1000.0 for r in completed), 2) if completed else None,
        "e2e_total_s_mean": round(statistics.mean(r["e2e_total_s"] for r in completed), 2) if completed else None,
        "e2e_total_s_median": round(statistics.median(r["e2e_total_s"] for r in completed), 2) if completed else None,
        "e2e_total_s_min": min((r["e2e_total_s"] for r in completed), default=None),
        "e2e_total_s_max": max((r["e2e_total_s"] for r in completed), default=None),
        "runs": runs,
    }
    out_json = OUT_DIR / "vton_e2e_gpu_results.json"
    out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("\n=== SUMMARY ===", flush=True)
    print(json.dumps({k: v for k, v in summary.items() if k != "runs"}, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    main()
