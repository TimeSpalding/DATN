# Báo cáo đánh giá độc lập 3 module tìm kiếm trên tập 300 truy vấn / module (Ground Truth ngoài hệ thống)

Tài liệu này thay thế cách chấm tự quy chiếu theo `metadata_ai` bằng **nguồn Ground Truth hoàn toàn độc lập** cho cả 3 module tìm kiếm trên **cùng hệ thống live (API Spring Boot `http://127.0.0.1:8080/visual-search/v1`) và cùng kho 11.028 ảnh đã lập chỉ mục**:

- **Search by Image (300 ảnh biến đổi):** Chấm theo **đúng `image_id` ảnh gốc** trong kho sau 6 phép biến đổi (`crop`, `background`, `compression`, `occlusion`, `lighting`, `resize`).
- **Semantic Search (300 câu tiếng Việt) & Composed Search (300 ca ảnh mẫu + chỉnh sửa tiếng Việt):** Sinh đề và chấm **hoàn toàn bằng nhãn thương mại gốc do con người biên soạn từ bộ H&M Personalized Fashion Recommendations (`articles.csv`)** khớp 100% với **8.060/11.028 ảnh (73.1%)** trong kho hiện tại. Hệ thống tìm kiếm **chưa từng nhìn thấy `articles.csv`** — không sử dụng `metadata_ai` ở bất kỳ bước sinh đề hay chấm điểm nào.

---

## 1. Kiểm toán độ chính xác bộ gắn nhãn Zero-shot FashionCLIP (`metadata_ai`) trên 8.060 ảnh H&M

Trước khi đánh giá tìm kiếm, đối chiếu trực tiếp nhãn `metadata_ai` (do FashionCLIP gán tự động khi lập chỉ mục) với nhãn người gốc của H&M (`hm_ground_truth.csv`) trên toàn bộ **8.060 ảnh H&M**:

| Thuộc tính | Số ảnh khớp / Tổng số ảnh có nhãn H&M | Độ chính xác Zero-shot FashionCLIP |
| :--- | ---: | ---: |
| **Màu sắc (`color`)** | `6.564 / 7.995` | **82.10%** |
| **Họa tiết (`pattern`)** | `5.894 / 7.279` | **80.97%** |
| **Độ dài tay áo (`sleeve`)** | `2.155 / 2.922` | **73.75%** |
| **Danh mục (`category`)** | `5.175 / 7.458` | **69.39%** |
| **Giới tính (`gender`)** | `5.548 / 7.998` | **69.37%** |

**Ý nghĩa khoa học:** Bảng này giải thích trực tiếp lý do các bài chấm tự đối chiếu theo `metadata_ai` trước đây cho con số gần 99–100% (chỉ phản ánh độ tuân thủ bộ lọc), trong khi **độ chính xác tìm kiếm thực tế** trên nhãn độc lập chịu giới hạn trần từ độ chính xác `69%–82%` của tầng gắn nhãn Zero-shot CLIP.

---

## 2. Bảng tổng hợp so sánh Baseline vs Phiên bản tốt nhất (300 truy vấn / module)

- Xác minh toàn vẹn: `manifest_sha256` và `hm_ground_truth_sha256` **khớp 100%** giữa Baseline và Bản tốt nhất ở cả 3 module; **0 lỗi API** (`300/300` request thành công ở mọi lượt chạy).
- Lưu ý cách đọc 2 cột chỉ số ở Semantic & Composed (do 26.9% kho là ảnh shop VN không nằm trong `articles.csv`):
  - **`Verified` (chính):** Tính trên các kết quả trả về có nhãn H&M gốc (loại trừ công bằng các ảnh ngoài H&M khỏi mẫu số, không lấy `metadata_ai` chấm bù). Kèm cột `H&M Coverage` để minh bạch tỷ lệ ảnh được chấm.
  - **`Strict` (cận dưới bảo thủ):** Coi mọi ảnh ngoài H&M hoặc thiếu trường mô tả là sai (`False`).

| Module | Phiên bản | Top-1 (`Recall@1` / `Verified Top-1`) | `Verified Precision@5` | `Verified Hit@5` (`Recall@5`) | `Strict Hit@5 / Hit@10` | `Strict MRR@10` | Độ trễ `p50 / p95` (ms) |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| **Search by Image** *(300 ca)* | **Baseline V1** *(full-image, tắt YOLO)* | **66.67%** (`200/300`) | — | **81.67%** (`245/300`) | `81.67% / 83.67%` | **0.7284** | `236.71 / 318.39` |
| **Search by Image** *(300 ca)* | **Tốt nhất V2** *(YOLOv8n crop + `images_v2`)* | **80.33%** (`241/300`) | — | **84.67%** (`254/300`) | `84.67% / 86.67%` | **0.8229** | `268.06 / 324.54` |
| **Search by Image** | *Chênh lệch (`Δ`)* | **+13.66% (+41 ca)** | — | **+3.00%** | `+3.00% / +3.00%` | **+0.0945** | `+31.35 / +6.15` |
| **Semantic Search** *(300 ca H&M)* | **Baseline A** *(Pure Vector, tắt Hard Filter)* | **37.23%** (`70/188`, cov 62.7%) | **33.48%** | **46.90%** (`121/258`) | `40.33% / 47.33%` | **0.3006** | `262.72 / 441.14` |
| **Semantic Search** *(300 ca H&M)* | **Tốt nhất** *(Hybrid Hard Filter 2 tầng + Fallback)* | **60.54%** (`135/223`, cov 74.3%) | **64.39%** | **84.56%** (`241/285`) | `80.33% / 86.67%` | **0.5948** | `400.75 / 638.82` |
| **Semantic Search** | *Chênh lệch (`Δ`)* | **+23.31%** | **+30.91%** | **+37.66%** | `+40.00% / +39.34%` | **+0.2942** | `+138.03 / +197.68` |
| **Composed Search** *(300 ca H&M)* | **Baseline A** *(Legacy `a248c7c`)* | **45.36%** (`127/280`, cov 93.3%) | **41.08%** | **63.21%** (`189/299`) | `63.00% / 71.67%` | **0.5188** | `722.49 / 934.08` |
| **Composed Search** *(300 ca H&M)* | **Tốt nhất** *(`ComposedIntentParser` + `must/must_not`)* | **66.54%** (`179/269`, cov 90.9%) | **67.75%** | **94.88%** (`278/293`) | `92.67% / 96.33%` | **0.7363** | `237.27 / 308.87` |
| **Composed Search** | *Chênh lệch (`Δ`)* | **+21.18%** | **+26.67%** | **+31.67%** | `+29.67% / +24.66%` | **+0.2175** | **-485.22 / -625.21** |

*(Composed Search có `0/300` self-reference leaks ở cả hai phiên bản.)*

---

## 3. Chi tiết theo từng nhóm truy vấn

### 3.1. Search by Image (300 ảnh biến đổi — 6 nhóm × 50)

| Nhóm biến đổi | Số ca | Baseline V1 `Recall@1` | Best V2 `Recall@1` | `Δ Recall@1` | Baseline V1 `MRR@10` | Best V2 `MRR@10` |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| `background` (đổi nền nhiễu) | 50 | `27/50` (54.00%) | `48/50` (96.00%) | **+42.00%** | 0.6776 | 0.9800 |
| `compression` (nén JPEG) | 50 | `42/50` (84.00%) | `47/50` (94.00%) | **+10.00%** | 0.8923 | 0.9542 |
| `crop` (cắt khung) | 50 | `45/50` (90.00%) | `50/50` (100.00%) | **+10.00%** | 0.9342 | 1.0000 |
| `lighting` (thay đổi ánh sáng) | 50 | `32/50` (64.00%) | `36/50` (72.00%) | **+8.00%** | 0.7455 | 0.7817 |
| `occlusion` (che khuất một phần) | 50 | `46/50` (92.00%) | `48/50` (96.00%) | **+4.00%** | 0.9450 | 0.9640 |
| `resize` (thu nhỏ 120×160) | 50 | `8/50` (16.00%) | `12/50` (24.00%) | **+8.00%** | 0.1758 | 0.2578 |
| **Tổng** | **300** | **`200/300` (66.67%)** | **`241/300` (80.33%)** | **+13.66%** | **0.7284** | **0.8229** |

---

### 3.2. Semantic Search (300 truy vấn tiếng Việt — chấm bằng H&M `articles.csv`)

| Nhóm truy vấn | Số ca | Baseline `Verified Top-1` | Best `Verified Top-1` | Baseline `Verified P@5` | Best `Verified P@5` | Baseline `Verified Hit@5` | Best `Verified Hit@5` | Baseline `MRR@10` | Best `MRR@10` |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `category_color` | 75 | `36/62` (58.06%) | `52/67` (**77.61%**) | 53.63% | **78.22%** | 68.00% | **91.89%** | 0.5623 | **0.7841** |
| `unaccented` (không dấu) | 45 | `0/6` (0.00%) | `15/27` (**55.56%**) | 0.00% | **67.15%** | 0.00% | **94.59%** | 0.0037 | **0.4946** |
| `pattern` (họa tiết) | 60 | `16/44` (36.36%) | `24/49` (**48.98%**) | 27.19% | **57.78%** | 41.38% | **81.67%** | 0.3085 | **0.5685** |
| `sleeve` (độ dài tay) | 60 | `8/38` (21.05%) | `19/36` (**52.78%**) | 20.59% | **51.79%** | 33.93% | **73.21%** | 0.2179 | **0.4754** |
| `multi_attribute` (3–4 thuộc tính) | 60 | `10/38` (26.32%) | `25/44` (**56.82%**) | 23.23% | **57.38%** | 47.37% | **82.76%** | 0.2710 | **0.5788** |
| **Tổng** | **300** | **`70/188` (37.23%)** | **`135/223` (60.54%)** | **33.48%** | **64.39%** | **46.90%** | **84.56%** | **0.3006** | **0.5948** |

**Phân tích:**
- Hybrid Hard Filter vượt trội toàn diện ở **cả 5/5 nhóm**, đặc biệt cứu hoàn toàn nhóm **tiếng Việt không dấu (`unaccented`: `0% → 94.59% Hit@5`)** và tăng gấp đôi `Verified P@5` ở nhóm `multi_attribute` (`23.23% → 57.38%`) và `sleeve` (`20.59% → 51.79%`).
- Đánh đổi: độ trễ `p50` tăng `~138 ms` (`262.72 → 400.75 ms`) do có thêm truy vấn đếm điều kiện (`count`) và nhánh LLM fallback trên một số truy vấn không khớp trực tiếp từ điển danh mục.

---

### 3.3. Composed Search (300 ca ảnh mẫu + chỉnh sửa — chấm bằng H&M `articles.csv`)

| Nhóm truy vấn | Số ca | Baseline `Verified Top-1` | Best `Verified Top-1` | Baseline `Verified P@5` | Best `Verified P@5` | Baseline `Verified Hit@5` | Best `Verified Hit@5` | Baseline `MRR@10` | Best `MRR@10` |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `exclude_pattern` (loại trừ họa tiết) | 60 | `8/54` (14.81%) | `41/51` (**80.39%**) | 15.59% | **73.93%** | 33.33% | **93.33%** | 0.2313 | **0.7794** |
| `change_two_attributes` (đổi 2 thuộc tính) | 60 | `9/50` (18.00%) | `24/39` (**61.54%**) | 11.20% | **56.61%** | 28.81% | **92.45%** | 0.2127 | **0.5890** |
| `keep_category_change_color` | 60 | `33/57` (57.89%) | `37/59` (**62.71%**) | 53.79% | **65.94%** | 83.33% | **95.00%** | 0.6760 | **0.7540** |
| `alternatives_or` (màu A hoặc màu B) | 60 | `42/60` (70.00%) | `41/60` (68.33%) | 60.75% | **71.97%** | 81.67% | **100.00%** | 0.7560 | **0.8153** |
| `change_color_implicit` (đổi màu, ẩn loại áo) | 60 | `35/59` (59.32%) | `36/60` (**60.00%**) | 57.44% | **67.02%** | 88.33% | **93.33%** | 0.7178 | **0.7439** |
| **Tổng** | **300** | **`127/280` (45.36%)** | **`179/269` (66.54%)** | **41.08%** | **67.75%** | **63.21%** | **94.88%** | **0.5188** | **0.7363** |

**Phân tích:**
- Bản tốt nhất nhảy vọt mạnh nhất ở các tác vụ suy luận cấu trúc mà bản cũ không làm được: **loại trừ họa tiết (`exclude_pattern`: `14.81% → 80.39%` Top-1, +65.58%)** và **đổi đồng thời 2 thuộc tính (`change_two_attributes`: `18.00% → 61.54%` Top-1, +43.54%)**.
- Ở nhóm `change_color_implicit` (người dùng chỉ nói *"đổi sang màu X"*, không nhắc tên loại áo), trần `Verified Top-1 ~60%` và `Verified P@5 ~67%` **khớp sát với trần độ chính xác dự đoán `category` của Zero-shot CLIP (`69.39%`)** đã đo ở Mục 1.
- **Tốc độ cải thiện 3.04 lần (`p50: 722.49 ms → 237.27 ms`)** nhờ `composed_target_prompt()` ánh xạ trực tiếp thuộc tính sang tiếng Anh chuẩn hóa thay vì ghép nhãn tiếng Việt vào câu tiếng Anh khiến bản cũ phải chạy dịch máy MarianMT ở mọi truy vấn.

---

## 4. Tệp dữ liệu bằng chứng gốc (tái lập 100%)

- Bộ nhãn độc lập H&M (8.060 ảnh): `hm_ground_truth.csv` (sinh bởi `build_ground_truth.py` từ `raw/articles.csv`)
- Script tạo đề & chạy đo: `prepare_hm_300.py`, `run_hm_300.py`
- **Semantic Search:** `semantic/manifest.json`, `semantic/baseline_pure_vector_20261215/summary.json`, `semantic/best_20261215/summary.json`
- **Composed Search:** `composed/manifest.json`, `composed/baseline_legacy_20261215/summary.json`, `composed/best_20261215/summary.json`
- **Search by Image:** `../visual_search_300/image/manifest.json`, `../visual_search_300/image/baseline_v1_20261215/summary.json`, `../visual_search_300/image/current_20261214/summary.json`
