"""
scripts/benchmark_w10_e2e.py
--------------------------
End-to-end benchmark and demo rehearsal script for the W10 Docker Compose stack.
Reads credentials exclusively from CLI arguments or environment variables (no hardcoded secrets).

Covers:
1. Service health, Nginx cache/gzip headers, and RabbitMQ queue inspection.
2. Async image upload & RabbitMQ indexing verification using datacard images.
3. E2E Search benchmarks (Text Semantic, Image, Similar, Composed, OCR) with pagination checks.
4. Async Virtual Try-On E2E lifecycle + concurrent spike test (12 try-on + 12 search in parallel).
5. Full user/admin demo rehearsal (Auth, Catalog, Cart, Order Checkout, Bookmarks, Dashboard).
"""

from __future__ import annotations

import argparse
import concurrent.futures
import http.server
import io
import json
import os
import statistics
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from PIL import Image

ROOT_DIR = Path(__file__).resolve().parent.parent


def _percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = (len(ordered) - 1) * (p / 100.0)
    lo = int(idx)
    hi = min(lo + 1, len(ordered) - 1)
    frac = idx - lo
    return ordered[lo] * (1.0 - frac) + ordered[hi] * frac


def _summarize(values: list[float]) -> dict[str, Any]:
    if not values:
        return {"count": 0, "mean_ms": 0.0, "p50_ms": 0.0, "p95_ms": 0.0, "min_ms": 0.0, "max_ms": 0.0}
    return {
        "count": len(values),
        "mean_ms": round(statistics.mean(values), 2),
        "p50_ms": round(_percentile(values, 50), 2),
        "p95_ms": round(_percentile(values, 95), 2),
        "min_ms": round(min(values), 2),
        "max_ms": round(max(values), 2),
    }


def _make_stub_png(width: int = 512, height: int = 640) -> bytes:
    img = Image.new("RGB", (width, height), color=(215, 222, 232))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class _CatVtonStubHandler(http.server.BaseHTTPRequestHandler):
    png_bytes = _make_stub_png()
    simulated_delay_s = 0.15

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def do_POST(self) -> None:  # noqa: N802
        content_len = int(self.headers.get("Content-Length", "0"))
        if content_len > 0:
            _ = self.rfile.read(content_len)
        time.sleep(self.simulated_delay_s)
        self.send_response(200)
        self.send_header("Content-Type", "image/png")
        self.send_header("Content-Length", str(len(self.png_bytes)))
        self.end_headers()
        self.wfile.write(self.png_bytes)

    def do_GET(self) -> None:  # noqa: N802
        payload = json.dumps({"status": "ok", "mode": "w10-local-catvton-stub"}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def start_catvton_stub(port: int) -> http.server.ThreadingHTTPServer:
    server = http.server.ThreadingHTTPServer(("0.0.0.0", port), _CatVtonStubHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


def _pick_sample_images(limit: int) -> list[Path]:
    test_color = ROOT_DIR / "datacard" / "test_color"
    candidates = sorted(p for p in test_color.glob("*.jpg") if p.is_file())
    if not candidates:
        raise RuntimeError(f"No sample .jpg files found in {test_color}")
    return candidates[:limit]


def _make_person_jpeg_bytes() -> bytes:
    img = Image.new("RGB", (384, 512), color=(190, 175, 165))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=90)
    return buf.getvalue()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run W10 E2E benchmarks and demo rehearsal against Docker Compose stack.")
    parser.add_argument("--api-base", default=os.environ.get("API_BASE_URL", "http://127.0.0.1:8080/visual-search/v1"))
    parser.add_argument("--ai-base", default=os.environ.get("AI_BASE_URL", "http://127.0.0.1:8000"))
    parser.add_argument("--frontend-base", default=os.environ.get("FRONTEND_BASE_URL", "http://127.0.0.1:3000"))
    parser.add_argument("--rabbitmq-mgmt", default=os.environ.get("RABBITMQ_MGMT_URL", "http://127.0.0.1:15672"))
    parser.add_argument("--rabbitmq-user", default=os.environ.get("RABBITMQ_USER", "visualsearch"))
    parser.add_argument("--rabbitmq-password", default=os.environ.get("RABBITMQ_PASSWORD", ""))
    parser.add_argument("--admin-user", default=os.environ.get("APP_ADMIN_USERNAME", "w10admin"))
    parser.add_argument("--admin-password", default=os.environ.get("APP_ADMIN_PASSWORD", ""))
    parser.add_argument("--seed-count", type=int, default=20)
    parser.add_argument("--search-runs", type=int, default=10)
    parser.add_argument("--spike-concurrency", type=int, default=12)
    parser.add_argument("--catvton-stub-port", type=int, default=18900)
    parser.add_argument("--json-out", default="Evidence/W10/w10-e2e-benchmark.json")
    parser.add_argument("--md-out", default="docs/demo-rehearsal-summary.md")
    args = parser.parse_args()

    if not args.admin_password:
        raise SystemExit("Error: pass --admin-password or set APP_ADMIN_PASSWORD env var.")

    api_base = args.api_base.rstrip("/")
    ai_base = args.ai_base.rstrip("/")
    frontend_base = args.frontend_base.rstrip("/")

    stub_server = start_catvton_stub(args.catvton_stub_port)
    report: dict[str, Any] = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "api_base": api_base,
        "frontend_base": frontend_base,
        "notes": [
            "Virtual Try-On E2E queue benchmark uses a local HTTP CatVTON stub because host GPU (4 GB RTX 3050 Ti) has insufficient VRAM for CatVTON FP16/BF16 inference (~4.33 GB peak in W08 Kaggle T4 runs).",
            "Search, Indexing, RabbitMQ RPC, Qdrant, MinIO, Redis, PostgreSQL, and Frontend run natively in Docker Compose.",
        ],
    }

    try:
        with httpx.Client(timeout=60.0) as client:
            # 1. Health & Frontend Nginx checks
            ai_health = client.get(f"{ai_base}/health")
            ai_health.raise_for_status()
            fe_index = client.get(f"{frontend_base}/", headers={"Accept-Encoding": "gzip"})
            fe_index.raise_for_status()
            asset_paths = []
            for marker in ('src="/assets/', 'href="/assets/'):
                idx = fe_index.text.find(marker)
                if idx != -1:
                    start = idx + len(marker) - len("/assets/")
                    end = fe_index.text.find('"', start)
                    if end != -1:
                        asset_paths.append(fe_index.text[start:end])
            asset_cache_header = ""
            if asset_paths:
                asset_resp = client.get(f"{frontend_base}{asset_paths[0]}", headers={"Accept-Encoding": "gzip"})
                asset_cache_header = asset_resp.headers.get("cache-control", "")

            report["health"] = {
                "backend_ai_status": ai_health.status_code,
                "backend_ai_body": ai_health.json(),
                "frontend_status": fe_index.status_code,
                "frontend_index_cache_control": fe_index.headers.get("cache-control", ""),
                "frontend_asset_sample": asset_paths[0] if asset_paths else "",
                "frontend_asset_cache_control": asset_cache_header,
            }

            # 2. Admin login
            login_resp = client.post(
                f"{api_base}/auth/login",
                json={"usernameOrEmail": args.admin_user, "password": args.admin_password},
            )
            login_resp.raise_for_status()
            admin_token = login_resp.json()["data"]["accessToken"]
            admin_headers = {"Authorization": f"Bearer {admin_token}"}

            # 3. Upload sample images & wait for RabbitMQ async indexing
            sample_paths = _pick_sample_images(args.seed_count)
            files_payload = [("files", (p.name, p.read_bytes(), "image/jpeg")) for p in sample_paths]
            t_upload0 = time.perf_counter()
            up_resp = client.post(f"{api_base}/images/upload", headers=admin_headers, files=files_payload)
            up_resp.raise_for_status()
            up_items = up_resp.json()["data"]
            upload_ms = round((time.perf_counter() - t_upload0) * 1000.0, 2)
            uploaded_image_ids = [item["imageId"] for item in up_items]
            anchor_file_url = up_items[0].get("fileUrl", "") if up_items else ""
            if up_items:
                job_id = up_items[0]["indexJobId"]
            else:
                jobs_resp = client.get(f"{api_base}/admin/indexing-jobs", params={"page": 0, "size": 5}, headers=admin_headers)
                jobs_resp.raise_for_status()
                jobs_list = jobs_resp.json()["data"]["content"]
                if not jobs_list:
                    raise RuntimeError("No uploaded images or existing indexing jobs found")
                job_id = jobs_list[0]["id"]
                items_resp = client.get(
                    f"{api_base}/admin/indexing-jobs/{job_id}/items",
                    params={"page": 0, "size": 10},
                    headers=admin_headers,
                )
                items_resp.raise_for_status()
                job_items = items_resp.json()["data"]["content"]
                uploaded_image_ids = [it["imageId"] for it in job_items if it.get("imageId")]
                anchor_file_url = job_items[0].get("fileUrl", "") if job_items else ""

            # Poll indexing job until COMPLETED
            t_idx0 = time.perf_counter()
            idx_status = "PENDING"
            idx_body: dict[str, Any] = {}
            for _ in range(120):
                job_resp = client.get(f"{api_base}/admin/indexing-jobs/{job_id}", headers=admin_headers)
                job_resp.raise_for_status()
                idx_body = job_resp.json()["data"]
                idx_status = idx_body.get("status", "")
                if idx_status in ("COMPLETED", "FAILED", "PARTIAL_SUCCESS", "CANCELLED"):
                    break
                time.sleep(1.0)
            indexing_total_ms = round((time.perf_counter() - t_idx0) * 1000.0, 2)

            processed_images = idx_body.get("successCount")
            if processed_images is None:
                processed_images = idx_body.get("processedImages")
            failed_images = idx_body.get("failedCount")
            if failed_images is None:
                failed_images = idx_body.get("failedImages")

            report["indexing"] = {
                "uploaded_count": len(uploaded_image_ids),
                "job_id": job_id,
                "final_status": idx_status,
                "upload_ms": upload_ms,
                "async_indexing_wait_ms": indexing_total_ms,
                "processed_images": processed_images,
                "failed_images": failed_images,
            }
            if idx_status not in ("COMPLETED", "PARTIAL_SUCCESS"):
                raise RuntimeError(f"Indexing job {job_id} did not complete: {idx_body}")

            # 4. E2E Search & Vector Pagination Benchmark
            query_img_bytes = sample_paths[0].read_bytes()
            anchor_image_id = uploaded_image_ids[0]

            def run_timed(fn, warmup: int = 2, runs: int = args.search_runs) -> tuple[list[float], dict[str, Any]]:
                last_payload: dict[str, Any] = {}
                for _ in range(warmup):
                    last_payload = fn()
                timings: list[float] = []
                for _ in range(runs):
                    t0 = time.perf_counter()
                    last_payload = fn()
                    timings.append((time.perf_counter() - t0) * 1000.0)
                return timings, last_payload

            def _do_text_sem(page: int = 1, page_size: int = 5) -> dict[str, Any]:
                r = client.get(
                    f"{api_base}/search/text",
                    params={"q": "red casual top", "mode": "semantic", "page": page, "pageSize": page_size},
                    headers=admin_headers,
                )
                r.raise_for_status()
                return r.json()["data"]

            def _do_text_ocr(page: int = 1, page_size: int = 5) -> dict[str, Any]:
                r = client.get(
                    f"{api_base}/search/text",
                    params={"q": "fashion", "mode": "ocr", "page": page, "pageSize": page_size},
                    headers=admin_headers,
                )
                r.raise_for_status()
                return r.json()["data"]

            def _do_by_image(page: int = 1, page_size: int = 5) -> dict[str, Any]:
                r = client.post(
                    f"{api_base}/search/image",
                    params={"page": page, "pageSize": page_size},
                    files={"image": ("query.jpg", query_img_bytes, "image/jpeg")},
                    headers=admin_headers,
                )
                r.raise_for_status()
                return r.json()["data"]

            def _do_similar(page: int = 1, page_size: int = 5) -> dict[str, Any]:
                r = client.post(
                    f"{api_base}/search/image/similar",
                    params={"page": page, "pageSize": page_size},
                    json={"imageId": anchor_image_id},
                    headers=admin_headers,
                )
                r.raise_for_status()
                return r.json()["data"]

            def _do_composed(page: int = 1, page_size: int = 5) -> dict[str, Any]:
                r = client.post(
                    f"{api_base}/search/composed",
                    params={"page": page, "pageSize": page_size},
                    data={"imageId": str(anchor_image_id), "text": "mau den", "imageWeight": "0.6"},
                    headers=admin_headers,
                )
                r.raise_for_status()
                return r.json()["data"]

            t_sem, sem_p1 = run_timed(lambda: _do_text_sem(1, 5))
            sem_p2 = _do_text_sem(2, 5)
            t_img, img_p1 = run_timed(lambda: _do_by_image(1, 5))
            img_p2 = _do_by_image(2, 5)
            t_sim, sim_p1 = run_timed(lambda: _do_similar(1, 5))
            t_cmp, cmp_p1 = run_timed(lambda: _do_composed(1, 5))
            t_ocr, ocr_p1 = run_timed(lambda: _do_text_ocr(1, 5))

            report["search_e2e"] = {
                "text_semantic": {
                    **_summarize(t_sem),
                    "p1_page": sem_p1.get("page"),
                    "p1_size": sem_p1.get("size"),
                    "p1_items": len(sem_p1.get("results", [])),
                    "p1_total": sem_p1.get("totalElements"),
                    "p2_page": sem_p2.get("page"),
                    "p2_items": len(sem_p2.get("results", [])),
                },
                "image_search": {
                    **_summarize(t_img),
                    "p1_items": len(img_p1.get("results", [])),
                    "p1_total": img_p1.get("totalElements"),
                    "p2_page": img_p2.get("page"),
                    "p2_items": len(img_p2.get("results", [])),
                },
                "similar_image_search": {
                    **_summarize(t_sim),
                    "p1_items": len(sim_p1.get("results", [])),
                    "p1_total": sim_p1.get("totalElements"),
                },
                "composed_search": {
                    **_summarize(t_cmp),
                    "p1_items": len(cmp_p1.get("results", [])),
                    "p1_total": cmp_p1.get("totalElements"),
                },
                "text_ocr": {
                    **_summarize(t_ocr),
                    "p1_items": len(ocr_p1.get("results", [])),
                    "p1_total": ocr_p1.get("totalElements"),
                },
            }

            # 5. Async Try-On Queue E2E + Concurrent Spike Test
            person_bytes = _make_person_jpeg_bytes()
            cloth_bytes = sample_paths[1].read_bytes()

            t_sub0 = time.perf_counter()
            tryon_sub = client.post(
                f"{api_base}/tryon",
                headers=admin_headers,
                files={
                    "person_image": ("person.jpg", person_bytes, "image/jpeg"),
                    "cloth_image": ("cloth.jpg", cloth_bytes, "image/jpeg"),
                },
                data={"category": "upper"},
            )
            tryon_sub_ms = round((time.perf_counter() - t_sub0) * 1000.0, 2)
            assert tryon_sub.status_code == 202, f"Expected 202, got {tryon_sub.status_code}: {tryon_sub.text}"
            tryon_data = tryon_sub.json()["data"]
            tryon_job_id = tryon_data["jobId"]
            tryon_hist_id = tryon_data["historyId"]

            final_tryon: dict[str, Any] = {}
            for _ in range(60):
                st = client.get(f"{api_base}/tryon/jobs/{tryon_job_id}", headers=admin_headers)
                st.raise_for_status()
                final_tryon = st.json()["data"]
                if final_tryon.get("status") in ("COMPLETED", "FAILED"):
                    break
                time.sleep(0.25)
            tryon_e2e_ms = round((time.perf_counter() - t_sub0) * 1000.0, 2)
            assert final_tryon.get("status") == "COMPLETED", f"Try-On failed: {final_tryon}"

            # Verify result image is reachable and valid PNG
            res_img = client.get(f"{api_base}/tryon/history/{tryon_hist_id}/image/result", headers=admin_headers)
            res_img.raise_for_status()
            assert res_img.content[:4] == b"\x89PNG", "Try-On result is not valid PNG"

            # Cleanup single rehearsal history item
            del_resp = client.delete(f"{api_base}/tryon/history/{tryon_hist_id}", headers=admin_headers)
            del_resp.raise_for_status()

            # Spike Test: N concurrent Try-On submissions + N concurrent Search requests
            spike_n = args.spike_concurrency

            def _submit_spike_tryon(_i: int) -> tuple[int, float, str | None, int | None]:
                with httpx.Client(timeout=30.0) as c:
                    t0 = time.perf_counter()
                    r = c.post(
                        f"{api_base}/tryon",
                        headers=admin_headers,
                        files={
                            "person_image": ("person.jpg", person_bytes, "image/jpeg"),
                            "cloth_image": ("cloth.jpg", cloth_bytes, "image/jpeg"),
                        },
                        data={"category": "upper"},
                    )
                    dt = (time.perf_counter() - t0) * 1000.0
                    d = r.json().get("data") or {}
                    return r.status_code, dt, d.get("jobId"), d.get("historyId")

            def _submit_spike_search(i: int) -> tuple[int, float]:
                with httpx.Client(timeout=30.0) as c:
                    t0 = time.perf_counter()
                    r = c.get(
                        f"{api_base}/search/text",
                        params={"q": f"fashion top {i}", "mode": "semantic", "page": 1, "pageSize": 5},
                        headers=admin_headers,
                    )
                    dt = (time.perf_counter() - t0) * 1000.0
                    return r.status_code, dt

            t_spike0 = time.perf_counter()
            with concurrent.futures.ThreadPoolExecutor(max_workers=spike_n * 2) as pool:
                tryon_futs = [pool.submit(_submit_spike_tryon, i) for i in range(spike_n)]
                search_futs = [pool.submit(_submit_spike_search, i) for i in range(spike_n)]
                tryon_results = [f.result() for f in tryon_futs]
                search_results = [f.result() for f in search_futs]

            tryon_submit_ms = [r[1] for r in tryon_results]
            tryon_202_count = sum(1 for r in tryon_results if r[0] == 202)
            search_200_count = sum(1 for r in search_results if r[0] == 200)
            search_spike_ms = [r[1] for r in search_results]

            # Wait for all spiked Try-On jobs to drain cleanly
            completed_jobs = 0
            failed_jobs = 0
            pending_ids = [(r[2], r[3]) for r in tryon_results if r[2]]
            deadline = time.perf_counter() + 60.0
            while pending_ids and time.perf_counter() < deadline:
                still_pending = []
                for jid, hid in pending_ids:
                    st = client.get(f"{api_base}/tryon/jobs/{jid}", headers=admin_headers).json()["data"]["status"]
                    if st == "COMPLETED":
                        completed_jobs += 1
                    elif st == "FAILED":
                        failed_jobs += 1
                    else:
                        still_pending.append((jid, hid))
                pending_ids = still_pending
                if pending_ids:
                    time.sleep(0.3)
            spike_drain_ms = round((time.perf_counter() - t_spike0) * 1000.0, 2)

            # Cleanup spiked try-on histories
            for _, hid in [(r[2], r[3]) for r in tryon_results if r[3]]:
                client.delete(f"{api_base}/tryon/history/{hid}", headers=admin_headers)

            report["tryon_async_e2e"] = {
                "catvton_mode": "local_http_stub",
                "catvton_stub_delay_ms": 150,
                "single_submit_202_ms": tryon_sub_ms,
                "single_roundtrip_ms": tryon_e2e_ms,
                "single_worker_processing_ms": final_tryon.get("processingTimeMs"),
                "spike_concurrency": spike_n,
                "spike_tryon_202_count": tryon_202_count,
                "spike_tryon_submit_stats": _summarize(tryon_submit_ms),
                "spike_tryon_completed": completed_jobs,
                "spike_tryon_failed": failed_jobs,
                "spike_tryon_total_drain_ms": spike_drain_ms,
                "spike_search_200_count": search_200_count,
                "spike_search_stats": _summarize(search_spike_ms),
            }

            # 6. Full E-Commerce & Demo Rehearsal Flow
            # Ensure category & demo product exist
            cats = client.get(f"{api_base}/categories").json()["data"]
            if not any(c.get("code") == "AO_THUN" for c in cats):
                client.post(
                    f"{api_base}/categories",
                    headers=admin_headers,
                    json={"name": "Áo thun", "code": "AO_THUN", "description": "Danh mục áo thun demo W10"},
                ).raise_for_status()

            demo_sku_name = f"Áo Thun W10 Demo {uuid.uuid4().hex[:6]}"
            prod_resp = client.post(
                f"{api_base}/admin/products",
                headers=admin_headers,
                json={
                    "name": demo_sku_name,
                    "categoryCode": "AO_THUN",
                    "subCategory": "Áo thun",
                    "gender": "unisex",
                    "basePrice": 299000,
                    "originalPrice": 350000,
                    "material": "Cotton Compact 100%",
                    "origin": "Việt Nam",
                    "badge": "NEW",
                    "description": "Sản phẩm phục vụ diễn tập demo tuần 10",
                    "image": anchor_file_url,
                    "variants": [
                        {"size": "M", "color": "Đen", "colorHex": "#1F2937", "stockQuantity": 20},
                        {"size": "L", "color": "Trắng", "colorHex": "#F9FAFB", "stockQuantity": 15},
                    ],
                },
            )
            prod_resp.raise_for_status()
            prod = prod_resp.json()["data"]
            variant_id = prod["variants"][0]["id"]
            initial_stock = prod["variants"][0]["stockQuantity"]

            # Register & login fresh customer account
            uname = f"demo_{uuid.uuid4().hex[:8]}"
            cust_pass = f"DemoW10@{uuid.uuid4().hex[:8]}"
            reg = client.post(
                f"{api_base}/auth/register",
                json={"username": uname, "email": f"{uname}@ptit.local", "password": cust_pass, "fullName": "Sinh Vien Demo"},
            )
            reg.raise_for_status()
            cust_login = client.post(f"{api_base}/auth/login", json={"usernameOrEmail": uname, "password": cust_pass})
            cust_login.raise_for_status()
            cust_token = cust_login.json()["data"]["accessToken"]
            cust_headers = {"Authorization": f"Bearer {cust_token}"}

            # Catalog browse + Cart + Checkout
            cat_list = client.get(f"{api_base}/products", params={"page": 0, "size": 10}).json()["data"]
            cart_add = client.post(f"{api_base}/cart/items", headers=cust_headers, json={"variantId": variant_id, "quantity": 2})
            cart_add.raise_for_status()
            order_resp = client.post(
                f"{api_base}/orders/checkout",
                headers=cust_headers,
                json={
                    "recipientName": "Nguyễn Văn Demo",
                    "phoneNumber": "0987654321",
                    "shippingAddress": "Km10 Nguyễn Trãi, Hà Đông, Hà Nội",
                    "notes": "Demo rehearsal W10",
                    "paymentMethod": "COD",
                    "items": [{"variantId": variant_id, "quantity": 2}],
                },
            )
            order_resp.raise_for_status()
            order = order_resp.json()["data"]
            order_id = order["id"]

            prod_after = client.get(f"{api_base}/products/{prod['id']}").json()["data"]
            stock_after = [v["stockQuantity"] for v in prod_after["variants"] if v["id"] == variant_id][0]
            assert stock_after == initial_stock - 2

            ord_upd = client.put(
                f"{api_base}/admin/orders/{order_id}/status",
                headers=admin_headers,
                json={"orderStatus": "CONFIRMED"},
            )
            ord_upd.raise_for_status()

            # Bookmark + Soft-Delete + Restore + Admin Dashboard & Stats
            bm_add = client.post(f"{api_base}/bookmarks/{anchor_image_id}", headers=cust_headers)
            bm_add.raise_for_status()
            bm_del = client.delete(f"{api_base}/bookmarks/{anchor_image_id}", headers=cust_headers)
            bm_del.raise_for_status()
            bm_res = client.post(f"{api_base}/bookmarks/{anchor_image_id}/restore", headers=cust_headers)
            bm_res.raise_for_status()

            dash = client.get(f"{api_base}/admin/dashboard/overview", headers=admin_headers)
            dash.raise_for_status()
            stats = client.get(f"{api_base}/admin/stats", headers=admin_headers)
            stats.raise_for_status()

            # RabbitMQ queues inspection if password provided
            queues_summary = []
            if args.rabbitmq_password:
                q_resp = client.get(
                    f"{args.rabbitmq_mgmt.rstrip('/')}/api/queues",
                    auth=(args.rabbitmq_user, args.rabbitmq_password),
                )
                if q_resp.status_code == 200:
                    for q in q_resp.json():
                        if q.get("name", "").startswith("ai."):
                            queues_summary.append({
                                "name": q["name"],
                                "messages": q.get("messages", 0),
                                "consumers": q.get("consumers", 0),
                                "durable": q.get("durable"),
                            })

            report["demo_rehearsal"] = {
                "customer_username": uname,
                "catalog_total_elements": cat_list.get("totalElements"),
                "created_product_id": prod["id"],
                "initial_stock": initial_stock,
                "stock_after_checkout": stock_after,
                "order_number": order["orderNumber"],
                "order_status_after_admin_update": ord_upd.json()["data"]["orderStatus"],
                "bookmark_cycle_ok": True,
                "admin_dashboard_ok": dash.status_code == 200,
                "admin_stats": stats.json().get("data"),
                "rabbitmq_queues": queues_summary,
            }

        # Write outputs
        json_out = ROOT_DIR / args.json_out
        json_out.parent.mkdir(parents=True, exist_ok=True)
        json_out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

        md_lines = [
            "# Kết quả đo kiểm thực nghiệm E2E và diễn tập demo tuần 10",
            "",
            f"- Thời điểm thực hiện (UTC): `{report['generated_at_utc']}`",
            f"- Giao thức thử nghiệm: Docker Compose cục bộ (`postgres`, `qdrant`, `minio`, `rabbitmq`, `redis`, `backend-ai`, `backend-java`, `frontend`), dữ liệu mẫu từ `datacard/test_color` ({args.seed_count} ảnh).",
            "- Ghi chú GPU Try-On: máy cục bộ dùng RTX 3050 Ti 4 GB VRAM không đủ tải trọng số CatVTON FP16/BF16 (~4,33 GB VRAM theo đo đạc W08 trên Kaggle T4), nên bước gọi dịch vụ suy luận CatVTON dùng HTTP stub nội bộ (độ trễ giả lập 150 ms) để đo chính xác toàn bộ chuỗi hàng đợi RabbitMQ + MinIO + PostgreSQL + polling.",
            "",
            "## 1. Đồng bộ chỉ mục bất đồng bộ qua RabbitMQ",
            f"- Tải lên {report['indexing']['uploaded_count']} ảnh: {report['indexing']['upload_ms']} ms",
            f"- Thời gian xử lý xong toàn bộ job #{report['indexing']['job_id']} ({report['indexing']['final_status']}): {report['indexing']['async_indexing_wait_ms']} ms",
            "",
            "## 2. Độ trễ tìm kiếm E2E qua Spring Boot -> RabbitMQ RPC -> FastAPI -> Qdrant -> PostgreSQL",
            "",
            "| Chế độ tìm kiếm | Số lần | Mean (ms) | p50 (ms) | p95 (ms) | Max (ms) | Số mục trang 1 / tổng |",
            "|---|---:|---:|---:|---:|---:|---|",
        ]
        for key, label in [
            ("text_semantic", "Tìm kiếm văn bản ngữ nghĩa"),
            ("image_search", "Tìm kiếm bằng ảnh tải lên"),
            ("similar_image_search", "Tìm kiếm ảnh tương tự theo ID"),
            ("composed_search", "Tìm kiếm kết hợp ảnh + văn bản"),
            ("text_ocr", "Tìm kiếm chữ OCR (PostgreSQL)"),
        ]:
            s = report["search_e2e"][key]
            md_lines.append(
                f"| {label} | {s['count']} | {s['mean_ms']} | {s['p50_ms']} | {s['p95_ms']} | {s['max_ms']} | {s['p1_items']} / {s['p1_total']} |"
            )

        tr = report["tryon_async_e2e"]
        md_lines.extend([
            "",
            "## 3. Thử đồ ảo bất đồng bộ (RabbitMQ) và chịu tải đồng thời",
            f"- Đơn lẻ: phản hồi `202 Accepted` trong {tr['single_submit_202_ms']} ms, hoàn tất vòng đời qua polling trong {tr['single_roundtrip_ms']} ms.",
            f"- Thử nghiệm đồng thời ({tr['spike_concurrency']} Try-On + {tr['spike_concurrency']} Search): {tr['spike_tryon_202_count']}/{tr['spike_concurrency']} Try-On nhận 202 (mean {tr['spike_tryon_submit_stats']['mean_ms']} ms, p95 {tr['spike_tryon_submit_stats']['p95_ms']} ms), {tr['spike_tryon_completed']}/{tr['spike_concurrency']} hoàn tất, {tr['spike_tryon_failed']} lỗi; {tr['spike_search_200_count']}/{tr['spike_concurrency']} Search đạt HTTP 200 (mean {tr['spike_search_stats']['mean_ms']} ms, p95 {tr['spike_search_stats']['p95_ms']} ms).",
            "",
            "## 4. Diễn tập kịch bản demo tổng thể",
            f"- Tài khoản khách hàng đăng ký mới: `{report['demo_rehearsal']['customer_username']}`",
            f"- Kiểm tra giỏ hàng và đặt đơn `{report['demo_rehearsal']['order_number']}`: tồn kho giảm từ {report['demo_rehearsal']['initial_stock']} xuống {report['demo_rehearsal']['stock_after_checkout']}, admin cập nhật trạng thái `{report['demo_rehearsal']['order_status_after_admin_update']}`.",
            f"- Bookmark (thêm/xóa mềm/khôi phục) và thống kê Admin Dashboard: đạt.",
            f"- Header Cache-Control `/assets/`: `{report['health']['frontend_asset_cache_control']}` (`index.html`: `{report['health']['frontend_index_cache_control']}`).",
        ])

        md_out = ROOT_DIR / args.md_out
        md_out.parent.mkdir(parents=True, exist_ok=True)
        md_out.write_text("\n".join(md_lines) + "\n", encoding="utf-8")
        print(f"Wrote {json_out} and {md_out}")
    finally:
        stub_server.shutdown()


if __name__ == "__main__":
    main()
