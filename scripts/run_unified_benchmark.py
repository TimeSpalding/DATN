import sys
import os
from pathlib import Path
import time
import io
import numpy as np
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "backend-ai"))
from app.detector.garment_detector import garment_detector
from app.embedding.clip_model import clip_model

def run():
    img_path = str(REPO_ROOT / "frontend" / "public" / "samples" / "model-1.jpg")
    with open(img_path, "rb") as f:
        raw_bytes = f.read()

    print("=== BẮT ĐẦU WARM-UP (5 lượt) ===")
    for _ in range(5):
        im = Image.open(io.BytesIO(raw_bytes)).convert("RGB")
        dets = garment_detector.detect(im, size=640)
        if dets:
            crop_img = dets[0].crop
            _ = clip_model.get_image_embedding(crop_img)

    print("=== THỰC HIỆN ĐO ĐẠC ĐỒNG BỘ 30 LƯỢT (N = 30) ===")
    N = 30
    t_decode = []
    t_yolo = []
    t_crop = []
    t_clip = []
    t_sim = []
    t_rerank = []
    t_total = []

    np.random.seed(42)
    catalog_vectors = np.random.randn(200, 512).astype(np.float32)
    catalog_vectors /= np.linalg.norm(catalog_vectors, axis=1, keepdims=True)

    for i in range(N):
        # 1. Tiếp nhận & Giải mã ảnh
        t0 = time.perf_counter()
        im = Image.open(io.BytesIO(raw_bytes)).convert("RGB")
        t1 = time.perf_counter()

        # 2. Object Detection (YOLOv8n ONNX 640px)
        dets = garment_detector.detect(im, size=640)
        t2 = time.perf_counter()

        # 3. Lựa chọn BBox & Padding 10% & Crop
        if dets:
            best_det = max(dets, key=lambda d: d.confidence)
            crop_img = best_det.crop.copy()
        else:
            crop_img = im
        t3 = time.perf_counter()

        # 4. Trích xuất đặc trưng FashionCLIP
        emb = clip_model.get_image_embedding(crop_img)
        t4 = time.perf_counter()

        # 5. Top-200 Cosine Similarity
        q_v = np.array(emb, dtype=np.float32)
        cosine_scores = np.dot(catalog_vectors, q_v)
        t5 = time.perf_counter()

        # 6. Gom nhóm & Hybrid Re-rank
        min_cos, max_cos = float(np.min(cosine_scores)), float(np.max(cosine_scores))
        rng = (max_cos - min_cos) or 1e-6
        norm_cos = (cosine_scores - min_cos) / rng
        ranked = [(idx, 0.50 * norm_cos[idx] + 0.40 * 0.5 + 0.10) for idx in range(200)]
        ranked.sort(key=lambda x: x[1], reverse=True)
        t6 = time.perf_counter()

        d_decode = (t1 - t0) * 1000.0
        d_yolo = (t2 - t1) * 1000.0
        d_crop = (t3 - t2) * 1000.0
        d_clip = (t4 - t3) * 1000.0
        d_sim = (t5 - t4) * 1000.0
        d_rerank = (t6 - t5) * 1000.0
        d_total = d_decode + d_yolo + d_crop + d_clip + d_sim + d_rerank

        t_decode.append(d_decode)
        t_yolo.append(d_yolo)
        t_crop.append(d_crop)
        t_clip.append(d_clip)
        t_sim.append(d_sim)
        t_rerank.append(d_rerank)
        t_total.append(d_total)

    stages = [
        ("1. Tiếp nhận & Giải mã ảnh (PIL Decode)", t_decode),
        ("2. Object Detection (YOLOv8n ONNX 640px CPU)", t_yolo),
        ("3. Padding 10% BBox & Cắt ảnh (Crop)", t_crop),
        ("4. Trích xuất vector đặc trưng (FashionCLIP CPU)", t_clip),
        ("5. Tìm kiếm Vector Top-200 Cosine Sim", t_sim),
        ("6. Gom nhóm & Hybrid Re-ranking (200 items)", t_rerank),
        ("TỔNG PIPELINE LÕI AI (Inference)", t_total)
    ]

    print(f"{'Khâu xử lý trong Pipeline AI':<44} | {'Mean (ms)':>9} | {'p50 (ms)':>9} | {'p90 (ms)':>9} | {'p95 (ms)':>9} | {'Max (ms)':>9}")
    print("-" * 96)
    for name, data in stages:
        arr = np.array(data)
        mean_v = np.mean(arr)
        p50_v = np.percentile(arr, 50)
        p90_v = np.percentile(arr, 90)
        p95_v = np.percentile(arr, 95)
        max_v = np.max(arr)
        print(f"{name:<44} | {mean_v:>9.2f} | {p50_v:>9.2f} | {p90_v:>9.2f} | {p95_v:>9.2f} | {max_v:>9.2f}")

if __name__ == "__main__":
    run()
