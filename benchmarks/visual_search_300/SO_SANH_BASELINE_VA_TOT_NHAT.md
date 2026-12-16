# So sánh Baseline và Phiên bản tốt nhất trên bộ chuẩn 300 truy vấn / module

Tài liệu này tổng hợp kết quả đo thực tế qua API Spring Boot (`http://127.0.0.1:8080/visual-search/v1`) cho cả **3 module tìm kiếm** (`Search by Image`, `Semantic Search`, `Composed Search`) trên **cùng bộ manifest đã khóa 300 truy vấn/module (tổng 900 truy vấn)** và **cùng snapshot catalog 11.028 ảnh đã lập chỉ mục**.

## 1. Xác minh tính công bằng của phép đo

- **Catalog hash (`catalog_sha256`):** `f95e6883313c1dd6fadc91f49d3f0d9c1c6c2dabb343e8fa8b7240eb34462db1` — **khớp 100%** giữa Baseline và Bản tốt nhất ở cả 3 module.
- **Manifest hash (`manifest_sha256`):** **khớp 100%** ở cả 3 module (`image`, `semantic`, `composed`).
- **Tỷ lệ thành công API:** `300/300` (0 lỗi, 0 kết quả rỗng, 0 thiếu nhãn catalog) trên cả 6 lượt chạy (1.800 request đo chính thức, chưa tính warmup).
- **Thư mục dữ liệu gốc (JSON từng truy vấn):**
  - Search by Image: `image/baseline_v1_20261215/summary.json` vs `image/current_20261214/summary.json`
  - Semantic Search: `semantic/baseline_pure_vector_20261215/summary.json` vs `semantic/current_20261214/summary.json`
  - Composed Search: `composed/baseline_legacy_20261215/summary.json` vs `composed/current_20261214/summary.json`

---

## 2. Bảng tổng hợp 3 module (Baseline vs Phiên bản tốt nhất)

| Module | Phiên bản | Tập chấm tự động | Top-1 (`Recall@1` / `Hit@1`) | Top-5 (`Recall@5` / `Hit@5`) | Top-10 (`Recall@10` / `Hit@10`) | `Precision@5` | `MRR@10` | Độ trễ `p50 / p95` (ms) |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Search by Image** | **Baseline (V1 — full-image, không YOLO crop)** | 300 | `200/300` (**66.67%**) | `245/300` (**81.67%**) | `251/300` (**83.67%**) | — | **0.7284** | `236.71 / 318.39` |
| **Search by Image** | **Tốt nhất (V2 — YOLOv8n crop + `images_v2`)** | 300 | `241/300` (**80.33%**) | `254/300` (**84.67%**) | `260/300` (**86.67%**) | — | **0.8229** | `268.06 / 324.54` |
| **Search by Image** | *Chênh lệch (`Δ`)* | — | **+13.66% (+41 ca)** | **+3.00% (+9 ca)** | **+3.00% (+9 ca)** | — | **+0.0945** | `+31.35 / +6.15` |
| **Semantic Search** | **Baseline (Pure Vector — tắt Hard Filter)** | 285 (+15 holdout) | `105/285` (**36.84%**) | `156/285` (**54.74%**) | `170/285` (**59.65%**) | **0.3453** | **0.4414** | `304.39 / 503.00` |
| **Semantic Search** | **Tốt nhất (Hybrid Hard Filter 2 tầng + Fallback)** | 285 (+15 holdout) | `282/285` (**98.95%**) | `283/285` (**99.30%**) | `283/285` (**99.30%**) | **0.9502** | **0.9906** | `294.97 / 447.24` |
| **Semantic Search** | *Chênh lệch (`Δ`)* | — | **+62.11% (+177 ca)** | **+44.56% (+127 ca)** | **+39.65% (+113 ca)** | **+0.6049** | **+0.5492** | `-9.42 / -55.76` |
| **Composed Search** | **Baseline (Legacy `a248c7c` — trước `ComposedIntentParser`)** | 300 | `175/300` (**58.33%**) | `202/300` (**67.33%**) | `216/300` (**72.00%**) | **0.5147** | **0.6227** | `760.16 / 1014.63` |
| **Composed Search** | **Tốt nhất (`ComposedIntentParser` + Qdrant `must/must_not` + `rank_candidates`)** | 300 | `300/300` (**100.00%**) | `300/300` (**100.00%**) | `300/300` (**100.00%**) | **0.9747** | **1.0000** | `180.09 / 216.82` |
| **Composed Search** | *Chênh lệch (`Δ`)* | — | **+41.67% (+125 ca)** | **+32.67% (+98 ca)** | **+28.00% (+84 ca)** | **+0.4600** | **+0.3773** | `-580.07 / -797.81` |

*Chỉ số phụ của Composed Search:*
- **Strict-shape Top-1** (107 ca giữ phom dáng): Baseline `76/107` (**71.03%**) → Tốt nhất `100/107` (**93.46%**, **+22.43%**).
- **Strict-shape Hit@5**: Baseline `80/107` (**74.77%**) → Tốt nhất `100/107` (**93.46%**, **+18.69%**).
- **Self-reference leaks** (trả lại chính ảnh mẫu): `0/300` ở cả hai phiên bản.

---

## 3. Chi tiết theo từng nhóm truy vấn

### 3.1. Search by Image (300 ảnh biến đổi — 6 nhóm × 50)

| Nhóm biến đổi | Số ca | Baseline V1 `Recall@1` | Best V2 `Recall@1` | `Δ Recall@1` | Baseline V1 `MRR@10` | Best V2 `MRR@10` |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| `background` (đổi nền nhiễu) | 50 | `27/50` (54.00%) | `48/50` (96.00%) | **+42.00%** | 0.6776 | 0.9800 |
| `compression` (nén JPEG mạnh) | 50 | `42/50` (84.00%) | `47/50` (94.00%) | **+10.00%** | 0.8923 | 0.9542 |
| `crop` (cắt xén khung) | 50 | `45/50` (90.00%) | `50/50` (100.00%) | **+10.00%** | 0.9342 | 1.0000 |
| `lighting` (tăng/giảm sáng) | 50 | `32/50` (64.00%) | `36/50` (72.00%) | **+8.00%** | 0.7455 | 0.7817 |
| `occlusion` (che khuất một phần) | 50 | `46/50` (92.00%) | `48/50` (96.00%) | **+4.00%** | 0.9450 | 0.9640 |
| `resize` (thu nhỏ mạnh 120×160) | 50 | `8/50` (16.00%) | `12/50` (24.00%) | **+8.00%** | 0.1758 | 0.2578 |
| **Tổng** | **300** | **`200/300` (66.67%)** | **`241/300` (80.33%)** | **+13.66%** | **0.7284** | **0.8229** |

**Nhận xét:** Bước cắt trang phục bằng YOLOv8n (`images_v2`) cải thiện mạnh nhất ở nhóm **nền nhiễu (`background`: +42%)**, tăng đồng đều ở cả 6 nhóm biến đổi, và chỉ thêm `~31 ms` độ trễ trung vị (`p50`).

---

### 3.2. Semantic Search (285 câu chấm tự động theo nhãn catalog + 15 câu visual holdout)

| Nhóm truy vấn | Số ca chấm tự động | Baseline Pure Vector `Hit@1` | Best Hybrid `Hit@1` | Baseline `P@5` | Best `P@5` | Baseline `MRR@10` | Best `MRR@10` |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `S` (1–2 thuộc tính có dấu) | 10 | `7/10` (70.00%) | `10/10` (100.00%) | 0.7000 | 1.0000 | 0.7000 | 1.0000 |
| `U` (không dấu tiếng Việt) | 10 | `0/10` (0.00%) | `10/10` (100.00%) | 0.0000 | 1.0000 | 0.0000 | 1.0000 |
| `M` (nhiều thuộc tính) | 10 | `6/10` (60.00%) | `10/10` (100.00%) | 0.5800 | 1.0000 | 0.6625 | 1.0000 |
| `B` (thương hiệu / mở rộng) | 10 | `8/10` (80.00%) | `9/10` (90.00%) | 0.7600 | 0.9200 | 0.8333 | 0.9333 |
| `category_color` | 60 | `33/60` (55.00%) | `60/60` (100.00%) | 0.5333 | 0.9700 | 0.6300 | 1.0000 |
| `pattern` (họa tiết) | 60 | `19/60` (31.67%) | `60/60` (100.00%) | 0.2867 | 0.9300 | 0.3986 | 1.0000 |
| `sleeve` (độ dài tay) | 60 | `17/60` (28.33%) | `60/60` (100.00%) | 0.2700 | 0.9833 | 0.3548 | 1.0000 |
| `multi_attribute` (đa thuộc tính) | 65 | `15/65` (23.08%) | `63/65` (96.92%) | 0.1938 | 0.9015 | 0.3205 | 0.9692 |
| **Tổng chấm tự động** | **285** | **`105/285` (36.84%)** | **`282/285` (98.95%)** | **0.3453** | **0.9502** | **0.4414** | **0.9906** |

*Lưu ý:* 15 câu holdout chấm bằng mắt (các nhóm `có dấu / không dấu`, `ngữ cảnh`, `ràng buộc`, `ngoài danh mục`) không có nhãn catalog tự động nên tách riêng khỏi mẫu số 285 (bảng chấm rỗng của lượt baseline được xuất tại `semantic/baseline_pure_vector_20261215/review_legacy_holdout.tsv`).

**Nhận xét:**
- Pure Vector Search thất bại hoàn toàn ở tiếng Việt không dấu (`U`: `0/10`) do MarianMT dịch sai khi thiếu dấu, và tụt mạnh ở các truy vấn có thuộc tính chi tiết (`multi_attribute`: `23.08%`, `sleeve`: `28.33%`, `pattern`: `31.67%`).
- Kiến trúc Hybrid Hard Filter + Fallback không chỉ nâng `Hit@1` thêm **+62.11%** và `Precision@5` thêm **+0.6049**, mà còn giảm nhẹ độ trễ (`p95` từ `503.00 ms` xuống `447.24 ms`) nhờ thu hẹp không gian tìm kiếm trên chỉ mục payload Qdrant.

---

### 3.3. Composed Search (300 ca truy vấn kết hợp ảnh mẫu + văn bản điều chỉnh)

| Nhóm truy vấn | Số ca | Baseline Legacy `Hit@1` | Best `Hit@1` | Baseline `P@5` | Best `P@5` | Baseline `MRR@10` | Best `MRR@10` |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `attribute_pairs` (đổi 2 thuộc tính) | 51 | `11/51` (21.57%) | `51/51` (100.00%) | 0.1725 | 1.0000 | 0.2397 | 1.0000 |
| `remove_pattern` (bỏ họa tiết) | 51 | `18/51` (35.29%) | `51/51` (100.00%) | 0.3020 | 0.9686 | 0.3996 | 1.0000 |
| `change_color` (đổi màu) | 51 | `35/51` (68.63%) | `51/51` (100.00%) | 0.5922 | 0.9961 | 0.7381 | 1.0000 |
| `keep_style` (giữ kiểu, đổi màu) | 51 | `37/51` (72.55%) | `51/51` (100.00%) | 0.5569 | 0.8863 | 0.7392 | 1.0000 |
| `legacy_A` (đổi màu cơ bản) | 10 | `10/10` (100.00%) | `10/10` (100.00%) | 0.9600 | 1.0000 | 1.0000 | 1.0000 |
| `legacy_K` (giữ và đổi) | 10 | `8/10` (80.00%) | `10/10` (100.00%) | 0.8000 | 1.0000 | 0.9000 | 1.0000 |
| `legacy_N` (loại trừ họa tiết) | 10 | `1/10` (10.00%) | `10/10` (100.00%) | 0.1800 | 1.0000 | 0.2869 | 1.0000 |
| `legacy_P` (nhiều lựa chọn / `hoặc`) | 10 | `3/10` (30.00%) | `10/10` (100.00%) | 0.4000 | 1.0000 | 0.3667 | 1.0000 |
| `legacy_keep_style` | 56 | `52/56` (92.86%) | `56/56` (100.00%) | 0.8607 | 1.0000 | 0.9524 | 1.0000 |
| **Tổng** | **300** | **`175/300` (58.33%)** | **`300/300` (100.00%)** | **0.5147** | **0.9747** | **0.6227** | **1.0000** |

**Nhận xét (phát hiện thực tế từ log chạy):**
1. **Độ chính xác tăng mạnh nhất ở các nhóm ràng buộc phức tạp:** `legacy_N` (loại trừ họa tiết: `10% → 100%`), `attribute_pairs` (`21.57% → 100%`), `legacy_P` (nhiều lựa chọn: `30% → 100%`), và `remove_pattern` (`35.29% → 100%`), vì bản cũ không phân tách ý định `keep / change / exclude / alternatives` và không lọc cứng `must / must_not` trên Qdrant.
2. **Độ trễ giảm gấp 4.2 lần (`p50: 760.16 ms → 180.09 ms`):** Log thực thi cho thấy bản cũ `build_target_prompt()` ghép khung tiếng Anh với nhãn tiếng Việt thô (ví dụ: `'a photo of a nam tối giản cam trơn áo polo with ngắn tay and có cổ'`), khiến mỗi truy vấn đều kích hoạt bộ dịch MarianMT tốn ~550 ms và dịch méo ngữ nghĩa (`ngắn tay → shortsve`, `có cổ → collated`). Bản mới `composed_target_prompt()` ánh xạ trực tiếp sang từ vựng tiếng Anh chuẩn hóa nên vừa bỏ được nút cổ chai dịch máy vừa tránh méo vector FashionCLIP.
3. **Lưu ý trung thực khi báo cáo:** Các chỉ số 100% ở bảng trên là **đánh giá tự động theo nhãn catalog** (`metadata_ai`). Như đã ghi nhận trong `KET_QUA.md`, khi kiểm tra mắt ngẫu nhiên 20 ca ở bản tốt nhất, tỷ lệ khớp hoàn toàn về mặt thị giác là `10/20`, một phần/chưa rõ `6/20`, và lệch do nhiễu nhãn catalog gốc `4/20`.
