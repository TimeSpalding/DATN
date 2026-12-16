# Kết quả 900 truy vấn Visual Search

Đo ngày 14/12/2026 trên API Java cục bộ, theo thứ tự Semantic Search, Search by Image và Composed Search. Mỗi chế độ chạy 300 truy vấn sau 3 lượt làm nóng. Cả 900 truy vấn trả kết quả và không ghi nhận lỗi API. Catalog 11.028 ảnh đã lập chỉ mục có cùng SHA-256 trước và sau khi chạy. [Digest các container](runtime_images.txt) · [Giao thức và cách chạy lại](README.md)

| Phép đo | Top 1 | Top 5 | Top 10 | MRR@10 | Độ trễ API p50 / p95 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Semantic Search theo nhãn catalog | 282/285 | 283/285 | 283/285 | 0,9906 | 294,97 / 447,24 ms trên 300 truy vấn |
| Search by Image theo đúng ID ảnh gốc | 241/300 | 254/300 | 260/300 | 0,8229 | 268,06 / 324,54 ms |
| Composed Search theo nhãn catalog | 300/300 | 300/300 | 300/300 | 1,0000 | 180,09 / 216,82 ms |

Top 5 và top 10 đếm truy vấn có ít nhất một ảnh đạt tiêu chí. Hai cột này không phải tỷ lệ tất cả ảnh trả về đều đúng. Precision@5 là 0,9502 với Semantic Search trên 285 câu có điều kiện catalog, và 0,9747 với Composed Search trên 300 câu.

## Semantic Search

Chạy lại 40 câu có điều kiện thuộc tính, 15 câu giữ riêng có tiêu chí thị giác và 245 câu mới. Top 1 theo nhãn catalog đạt **39/40** trên 40 câu cũ và **243/245** trên câu mới. Bộ lọc của hệ thống cũng sử dụng nhãn catalog, nên tỷ lệ này đo mức tuân thủ thuộc tính.

Chấm lại 73 ảnh thật trả cho 15 câu giữ riêng. Có **8/15** câu khớp đầy đủ ở top 1 và **11/15** câu có ít nhất một ảnh khớp trong top 5. Riêng 4 câu theo ngữ cảnh, chỉ 1 câu đúng ở top 1. Câu ngoài danh mục về áo giáp trả ba ảnh trang phục trẻ em. Một lượt chấm AI theo rubric có sẵn, có thấy thứ hạng. [Tổng hợp catalog](semantic/current_20261214/summary.json) · [Phiếu chấm thị giác](semantic/current_20261214/visual_review_ai.tsv)

## Search by Image

Giữ 18 fixture cũ đã kiểm trùng SHA-256, thêm 282 biến thể từ ảnh nguồn khác. Có 294 ID gốc trong 300 truy vấn vì một số ảnh cũ xuất hiện ở nhiều phép biến đổi. Kết quả đo khả năng tìm lại **đúng ảnh gốc trong kho** bằng ảnh đã biến đổi.

| Biến đổi | Đúng ảnh gốc ở top 1 |
| --- | ---: |
| Cắt ảnh | 50/50 |
| Đặt lại nền | 48/50 |
| Nén JPEG | 47/50 |
| Che một phần | 48/50 |
| Thay độ sáng | 36/50 |
| Thu nhỏ ảnh trong khung | 12/50 |

Log ghi nhận **252/300** lượt qua `images_v2` và **48/300** lượt qua tuyến ảnh đầy đủ. Riêng nhóm thu nhỏ, 37/50 lượt đi qua tuyến ảnh đầy đủ. Kết quả top 1 lần lượt là 3/37 và 9/13 theo tuyến mà hệ thống chọn. Các mẫu ở hai tuyến khác nhau, nên chỉ dùng quan sát này để khoanh vùng lỗi. [Kết quả theo biến đổi](image/current_20261214/summary.json) · [Tuyến theo từng ca](image/current_20261214/runtime_modes.json)

## Composed Search

Chạy lại 96 cặp ảnh tham chiếu và câu truy vấn cũ, thêm 204 truy vấn trên ảnh tham chiếu khác. Top 1 theo nhãn catalog khớp ở cả 300 truy vấn. Trong 107 câu có tiêu chí giữ thêm tay áo, cổ và họa tiết, **100/107** đạt tiêu chí bổ sung ở top 1. Có **0** lượt trả lại chính ảnh tham chiếu.

Chấm lại top 1 của 20 ca mới lấy ngẫu nhiên, 5 ca cho mỗi nhóm. Có **10/20 khớp đầy đủ**, **6/20 khớp một phần hoặc chưa rõ** và **4/20 sai** qua một lượt chấm AI. Ví dụ C300-255 yêu cầu hoodie vàng dài tay hoặc be sát nách. Top 1 là hoodie be dài tay dù nhãn catalog gán sát nách. Các lỗi tương tự cho thấy nhãn catalog và chất lượng ảnh thực tế có thể chênh nhau. [Kết quả theo nhóm](composed/current_20261214/summary.json) · [Phiếu chấm thị giác](composed/current_20261214/visual_review_ai.tsv)

## Phạm vi kết luận

Lượt này đo phiên bản API hiện tại trên ba bộ 300 truy vấn. Những điểm số của lượt đo cũ không được ghép vào kết quả mới. Các so sánh trước–sau cần dùng cùng manifest và một lượt chạy mới qua API bản đối chứng. Trong bộ đề Composed chạy bằng tên tệp ở mốc cũ, 40 ảnh tham chiếu DeepFashion không có trong catalog hiện tại, nên 40 ca đó được ghi vào [danh sách loại](composed/legacy_excluded.json).
