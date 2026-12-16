# Ba benchmark Visual Search trên 300 truy vấn mỗi chế độ

Đo ba API qua Spring Boot trên catalog cục bộ. Mỗi bộ lưu manifest, hash catalog, kết quả từng truy vấn và thống kê riêng. Kết quả của các lượt cũ phục vụ đối chiếu lịch sử. Những gì dùng lại ở lượt này là câu truy vấn, ảnh đầu vào và tiêu chí khớp.

| Bộ | Đầu vào cũ | Đầu vào bổ sung |
| --- | --- | --- |
| Semantic Search | 40 câu kiểm tra bộ lọc và 15 câu giữ riêng có rubric thị giác | 245 câu phân tầng theo loại áo, màu, tay áo, họa tiết và tổ hợp thuộc tính |
| Search by Image | 18 ảnh biến đổi đã đối chiếu trùng SHA-256 với bản tạo lại từ API hiện tại | 282 ảnh nguồn khác nhau. Tổng cộng 300 truy vấn và 294 ảnh nguồn. Sáu nhóm biến đổi, mỗi nhóm 50 truy vấn |
| Composed Search | 96 bộ ảnh tham chiếu, truy vấn và điều kiện giữ/đổi đã có | 204 ca chia đều giữa đổi màu, giữ kiểu, bỏ họa tiết và hai tổ hợp thuộc tính |

Bộ DeepFashion cũ trong `composed_search/cases.tsv` dùng tên ảnh tham chiếu và ảnh đích. Catalog hiện tại không chứa 40 ảnh tham chiếu đó. Danh sách tách riêng ở [legacy_excluded.json](composed/legacy_excluded.json).

## Mốc đánh giá

- **Semantic Search:** top 1, Hit@5/10, Precision@5/10 và MRR@10 theo điều kiện trên nhãn catalog cho 285 câu. Nhóm 15 câu có tiêu chí ngữ cảnh, chữ in hoặc ngoài danh mục được xem xét riêng trên ảnh trả về. Những câu này nằm ngoài mẫu số của điểm theo nhãn catalog.
- **Search by Image:** Recall@1/5/10 và MRR@10 theo ID ảnh gốc. 18 ảnh cũ được lưu theo byte. Mỗi ảnh mới được tạo bằng đúng biến đổi của manifest. Độ trễ API tính từ lúc gửi tệp, còn thời gian tải ảnh gốc và tạo fixture ghi riêng. Đây là phép thử tìm lại ảnh gốc trong kho.
- **Composed Search:** Hit@1/5/10, Precision@1/5/10 và MRR@10. Hai vế lựa chọn giữ các thuộc tính thành từng tổ hợp. Với câu giữ kiểu, báo thêm độ trùng các trường tay, cổ và họa tiết, khi trường đó có nhãn. Kết quả tham chiếu được tính là trượt nếu API trả lại chính ảnh nguồn.
- Các điểm về thuộc tính do nhãn AI trong catalog quyết định. Chúng đo mức khớp nhãn của kết quả tìm kiếm. Các nhãn này cũng tham gia một số bộ lọc của hệ thống, nên điểm cần được đọc cùng đánh giá bằng ảnh khi kết luận về chất lượng thị giác. Precision dùng số vị trí (k) nhân số truy vấn làm mẫu số. Điểm truy xuất tính cả truy vấn rỗng hoặc lỗi. Phân vị độ trễ tính trên request API thành công.

## Tái lập

Catalog được xuất chỉ đọc từ bảng `images`, với `index_status='INDEXED'` và `is_deleted=FALSE`. Bản xuất lưu ID, tên ảnh, checksum và `metadata_ai`. `runtime_images.txt` ghi digest image Docker của Java, AI và Qdrant ở lượt này. Các manifest được cố định trước khi gọi API.

```powershell
python benchmarks/visual_search_300/prepare.py
python benchmarks/visual_search_300/run.py all
```

Có thể thay `all` bằng `semantic`, `image` hoặc `composed`. Cần Python 3.10+ và Pillow cho ảnh biến đổi. Mặc định runner đo lần lượt, mỗi API làm nóng ba request. `--api` nhận base URL Java và `--label` đặt tên lượt đo. Lượt cũ có cùng nhãn chỉ được tiếp tục khi hash giao thức khớp. Muốn đo một baseline, chạy lại manifest với URL của bản đối chứng và một nhãn lượt đo khác trên cùng catalog. Kết quả hiện tại ghi theo phiên bản API được đo trong lượt này.
