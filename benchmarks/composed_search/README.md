# Benchmark Composed Search

Benchmark so sánh hai phiên bản Composed Search qua API Spring Boot. Bộ cố định gồm 40 truy vấn tiếng Việt, chia đều cho bốn nhóm đổi màu, giữ và đổi, bỏ họa tiết và thay bằng họa tiết khác, cùng truy vấn chấp nhận nhiều lựa chọn.

## Bộ truy vấn và đáp án

[`cases.tsv`](cases.tsv) ghi ảnh mẫu, câu truy vấn, tên tệp đích được chấp nhận và tiêu chí chấm. Các ảnh mẫu và ảnh đích được chọn bằng cách đối chiếu mô tả gốc ở phần `Chi tiết mô tả` trong [dữ liệu nhập Datacard](../../scripts/import_datacard.sql). Mỗi dòng Datacard tương ứng một sản phẩm và một ảnh chính. Mỗi tập đích có một hoặc hai ví dụ phù hợp theo mô tả, không dùng `metadata_ai` của hệ thống để tạo đáp án.

Các ca bỏ họa tiết yêu cầu một họa tiết thay thế được nêu trong mô tả đích. Mô tả gốc chưa đủ chi tiết để xác nhận toàn bộ họa tiết phụ trong ảnh. Nhóm chất liệu chưa có trong tập đo vì script nhập gán trường chất liệu sản phẩm ngẫu nhiên. Chỉ thêm nhóm này khi có nguồn mô tả chất liệu xác minh được. [Script nhập Datacard](../../scripts/import_datacard.py)

## Cách chạy

1. Dùng Python 3.10 trở lên. Kiểm tra bộ truy vấn từ thư mục gốc của repo.

   ```powershell
   python benchmarks/composed_search/benchmark.py validate
   ```

2. Khởi chạy hai bản Java và AI trên hai địa chỉ API. Dùng cùng một snapshot ảnh MinIO, PostgreSQL và Qdrant có đủ dữ liệu Datacard đã lập chỉ mục. Snapshot phải giữ cùng ID ảnh trên cả hai bản. Ghi rõ commit hoặc nhãn triển khai, cấu hình Gemini, collection và cấu hình máy trước khi đo.

3. Xuất kết quả truy vấn sau từ PostgreSQL ra `indexed_images.csv`, giữ hàng tiêu đề và mã hóa UTF-8. Script kiểm tra toàn bộ ảnh mẫu và ảnh đích đều có ID duy nhất trong bản xuất.

   ```sql
   SELECT id AS image_id, original_filename
   FROM images
   WHERE index_status = 'INDEXED' AND is_deleted = FALSE
   ORDER BY id;
   ```

4. Chạy runner. Thay hai địa chỉ và nhãn bên dưới bằng giá trị của lần triển khai thực tế.

   ```powershell
   python benchmarks/composed_search/benchmark.py run `
     --baseline-url http://localhost:8081/visual-search/v1 `
     --candidate-url http://localhost:8080/visual-search/v1 `
     --baseline-label 23bdd44 `
     --candidate-label composed-v2 `
     --image-map indexed_images.csv `
     --output composed-search-results.json
   ```

Runner gọi `POST /search/composed` bằng `imageId` và `text`, với `imageWeight=0.6`, `limit=100` và `pageSize=10` cho cả hai bản. Nó làm nóng từng bản bằng hai ca rồi luân phiên thứ tự gọi trước–sau cho từng truy vấn. Khi làm nóng thất bại hoặc trả danh sách rỗng, runner dừng trước khi ghi báo cáo. Lỗi trong lượt đo được tính là ca trượt và báo cáo mang trạng thái `partial`.

## Đọc kết quả

| Chỉ số | Cách tính |
| --- | --- |
| `known_hit_counts` và `known_hit_rates` | Số ca và tỷ lệ có ít nhất một ảnh đích đã biết trong top 1, 5 hoặc 10. |
| `known_mrr_at_10` | Trung bình nghịch đảo thứ hạng của ảnh đích đã biết đầu tiên trong top 10. Ca trượt đóng góp 0. |
| `known_hit_at_5_comparison` | Số ca từ trượt thành đạt, từ đạt thành trượt, giữ nguyên, cùng chênh lệch theo điểm phần trăm. |
| `successful_latency_ms` | p50 và p95 theo nearest rank, tính trên các request thành công sau khi làm nóng. |

JSON lưu chỉ số tổng, kết quả từng nhóm, thứ hạng từng ca và mã SHA-256 của bộ truy vấn, SQL danh mục và CSV ánh xạ ID. Chỉ số `known_hit` đo khả năng tìm được ví dụ đích đã xác nhận. Để đánh giá tất cả sản phẩm thay thế phù hợp, gộp top 10 từ hai bản theo từng ca và chấm mù các kết quả chưa có trong tập đích.
