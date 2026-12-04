# Kết quả đo kiểm thực nghiệm E2E và diễn tập demo tuần 10

- Thời điểm thực hiện (UTC): `2026-12-04T18:26:41.119904+00:00`
- Giao thức thử nghiệm: Docker Compose cục bộ (`postgres`, `qdrant`, `minio`, `rabbitmq`, `redis`, `backend-ai`, `backend-java`, `frontend`), dữ liệu mẫu từ `datacard/test_color` (25 ảnh).
- Ghi chú GPU Try-On: máy cục bộ dùng RTX 3050 Ti 4 GB VRAM không đủ tải trọng số CatVTON FP16/BF16 (~4,33 GB VRAM theo đo đạc W08 trên Kaggle T4), nên bước gọi dịch vụ suy luận CatVTON dùng HTTP stub nội bộ (độ trễ giả lập 150 ms) để đo chính xác toàn bộ chuỗi hàng đợi RabbitMQ + MinIO + PostgreSQL + polling.

## 1. Đồng bộ chỉ mục bất đồng bộ qua RabbitMQ
- Tải lên 10 ảnh: 75.97 ms
- Thời gian xử lý xong toàn bộ job #1 (COMPLETED): 30.28 ms

## 2. Độ trễ tìm kiếm E2E qua Spring Boot -> RabbitMQ RPC -> FastAPI -> Qdrant -> PostgreSQL

| Chế độ tìm kiếm | Số lần | Mean (ms) | p50 (ms) | p95 (ms) | Max (ms) | Số mục trang 1 / tổng |
|---|---:|---:|---:|---:|---:|---|
| Tìm kiếm văn bản ngữ nghĩa | 10 | 39.21 | 38.7 | 43.56 | 43.8 | 5 / 25 |
| Tìm kiếm bằng ảnh tải lên | 10 | 124.44 | 121.96 | 138.47 | 143.6 | 5 / 25 |
| Tìm kiếm ảnh tương tự theo ID | 10 | 82.51 | 82.83 | 90.07 | 90.88 | 5 / 24 |
| Tìm kiếm kết hợp ảnh + văn bản | 10 | 305.99 | 304.91 | 324.09 | 325.7 | 5 / 24 |
| Tìm kiếm chữ OCR (PostgreSQL) | 10 | 11.94 | 11.13 | 14.68 | 15.94 | 0 / 0 |

## 3. Thử đồ ảo bất đồng bộ (RabbitMQ) và chịu tải đồng thời
- Đơn lẻ: phản hồi `202 Accepted` trong 53.42 ms, hoàn tất vòng đời qua polling trong 325.06 ms.
- Thử nghiệm đồng thời (12 Try-On + 12 Search): 12/12 Try-On nhận 202 (mean 134.31 ms, p95 184.93 ms), 12/12 hoàn tất, 0 lỗi; 12/12 Search đạt HTTP 200 (mean 309.71 ms, p95 354.25 ms).

## 4. Diễn tập kịch bản demo tổng thể
- Tài khoản khách hàng đăng ký mới: `demo_1507e911`
- Kiểm tra giỏ hàng và đặt đơn `ORD-104286`: tồn kho giảm từ 20 xuống 18, admin cập nhật trạng thái `confirmed`.
- Bookmark (thêm/xóa mềm/khôi phục) và thống kê Admin Dashboard: đạt.
- Header Cache-Control `/assets/`: `max-age=31536000, public, max-age=31536000, immutable` (`index.html`: `no-cache, no-cache, no-store, must-revalidate`).
