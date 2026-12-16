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

## Phép thử nhãn màu và họa tiết trên catalog cục bộ

[Bộ nhãn](catalog_attribute_pilot_labels.csv) gồm 52 ảnh trang phục thân trên được đối chiếu bằng mắt trước khi xem dự đoán. Có 14 ảnh chọn ngưỡng, 21 ảnh kiểm tra, 12 ảnh thử thách chọn có chủ đích và 5 ảnh chẩn đoán từ phiên trước. Các nhãn nối bằng `|` là các đáp án có thể chấp nhận. `MULTI` và `AMBIGUOUS` đánh dấu ảnh chưa nên gán một màu duy nhất. Hộp thủ công là vùng tham chiếu, gồm trang phục và phần nền còn lại trong hộp.

[Script](catalog_attribute_pilot.py) chạy bằng Python trong service AI với các tham số `--labels`, `--detector` và `--output`. Trọng số ONNX dùng cùng mô hình với [script chuẩn bị detector](../../scripts/setup_onnx_model.py). Bản chạy này nạp trọng số riêng cho tiến trình thí nghiệm. Script đọc ảnh từ Java qua `--image-base` và ghi [kết quả từng ảnh, mã SHA-256 và thống kê](catalog_attribute_pilot_results.json). Nó so ảnh đầy đủ, crop thủ công, crop tự động và cách chỉ công nhận màu khi hai vùng crop cho cùng nhãn. Ngưỡng khoảng cách giữa hai nhãn đầu được chọn trên nhóm chọn ngưỡng.

Trên 21 ảnh kiểm tra, cả ba cách gán màu trực tiếp đúng 18 ảnh. Nhận dạng họa tiết đúng 21 ảnh khi dùng ảnh đầy đủ và 19 ảnh khi dùng crop tự động. Quy tắc chỉ công nhận màu khi hai vùng đồng ý trả màu cho 19 ảnh và đúng 17 ảnh. Trên 12 ảnh thử thách, quy tắc vẫn gán một màu cho 5 trong 6 ảnh được chấm là nhiều màu. Đây là phép đo chất lượng nhãn với một người chấm. Độ chính xác xếp hạng truy vấn cần được đánh giá qua benchmark tìm kiếm.

Một phép thử thăm dò thực hiện sau lượt trên đếm tỷ lệ pixel theo nhóm màu HSV trong hai vùng bên trong crop tự động. Với quy tắc hai vùng cùng có ít nhất hai nhóm màu, mỗi nhóm chiếm từ 20% diện tích ở cả hai vùng, phép thử đánh dấu được 5/6 áo nhiều màu và đánh dấu nhầm 1/6 ảnh còn lại của nhóm thử thách. Trên nhóm kiểm tra, quy tắc bỏ sót áo nhiều màu duy nhất và đánh dấu nhầm một áo khác. Quy tắc cũng bỏ sót áo caro đỏ–xanh ở nhóm chẩn đoán. Các số này được đo lại trên các ảnh đã xem.

## Benchmark top 5 theo ảnh thực tế

[Bộ 16 truy vấn](catalog_color_queries.tsv) gồm bốn loại áo và bốn màu đích, mỗi tổ hợp xuất hiện một lần. Hai phương án dùng cùng kết quả trả từ API Composed Search cục bộ. Bản hiện tại lấy năm ảnh đầu. Bản thử giữ thứ tự trong 20 ảnh đầu, bỏ ảnh có cảnh báo nhiều màu theo quy tắc 20% đã thử ở trên và lấy ảnh tiếp theo để bù. Quy trình này đánh giá một biến thể chạy ngoại tuyến trên kết quả của API.

Một người chấm 85 cặp truy vấn–ảnh theo màu chủ đạo và loại áo. Bảng chấm xáo trộn thứ tự và ẩn phương án lẫn thứ hạng. Mỗi ký tự trong nhãn biểu thị đúng (`Y`), sai (`N`), hoặc chưa chắc (`U`). Ký tự đầu là màu và ký tự thứ hai là loại áo. Ảnh đúng cả hai được tính vào Precision@1, Precision@5 và Hit@5. Precision@5 chia cho năm vị trí mỗi truy vấn. Hit@5 đếm các truy vấn có ít nhất một ảnh đúng.

| Chỉ số | Hiện tại | Kiểm tra nhiều màu |
| --- | ---: | ---: |
| Precision@1 | 12/16 | 13/16 |
| Precision@5 | 60/80 | 63/80 |
| MRR@5 | 0,865 | 0,896 |
| Hit@5 | 16/16 | 16/16 |
| Ảnh sai màu rõ ràng | 3/80 | 2/80 |

Bản thử thay đổi top 5 của 5 truy vấn, thêm 5 lượt ảnh đúng và bỏ 2 lượt ảnh đúng. Mẫu được chọn cân bằng theo màu và loại áo. Kết quả chưa đo độ giống kiểu dáng với ảnh tham chiếu, và chưa ước lượng hiệu năng khi triển khai bộ kiểm tra màu cùng API.

[Script](catalog_color_benchmark.py) có lệnh `collect` để lấy kết quả qua API và tạo bảng chấm mù trong service AI. Lệnh `score` dùng kết quả thu được và nhãn chấm để tính số liệu. [Báo cáo JSON](catalog_color_benchmark_results.json) chứa truy vấn, thứ hạng, ánh xạ mã ảnh và nhãn chấm cho từng ca.

## Cấu hình chọn cho demo

Luồng demo dùng hai nhánh tìm ứng viên và chỉ hiển thị trong nhóm khớp các ảnh đáp ứng điều kiện theo nhãn catalog. Người dùng có thể chủ động mở mẫu gần đúng. Với yêu cầu màu chưa nhận diện được, API trả trạng thái cần làm rõ. Câu như “đổi sang áo sơ mi đen hoặc trắng” giữ chung loại áo cho cả hai lựa chọn màu.

Bản thử dùng phân bố màu thuộc phần thực nghiệm. Mức tăng Precision@5 từ 60/80 lên 63/80 là kết quả trên 16 truy vấn, với 2 lượt ảnh đúng bị loại nhầm. Số liệu của bài chấm tính màu chính và loại áo, còn nội dung bảo vệ có thể trình bày riêng các ví dụ về hoa văn, kiểu dáng và trường hợp ảnh nhiều màu.

### So với phiên bản Composed Search trước đợt sửa

Baseline của bản demo là engine trong commit `9177351`. Engine cũ được nạp trong một tiến trình riêng bằng `composed_prepare_sync` và `composed_rank_sync` của commit đó, dùng cùng FashionCLIP, vector tham chiếu, catalog, 16 truy vấn, trọng số ảnh 0,6 và giới hạn 100. Kết quả bản chốt lấy từ API đã nghiệm thu. Các cặp truy vấn–ảnh trùng dùng lại nhãn chấm cũ. Mười tám cặp mới được chấm theo mã ảnh với thứ hạng ẩn, đưa tổng số cặp của phép so sánh lên 98.

| Chỉ số | Baseline `9177351` | Bản chốt |
| --- | ---: | ---: |
| Precision@1 | 12/16 | 12/16 |
| Precision@5 | 51/80 | 60/80 |
| Hit@5 | 15/16 | 16/16 |
| Ảnh sai màu rõ ràng | 6/80 | 3/80 |

[Kết quả so với engine cũ](catalog_color_release_baseline_results.json) lưu thứ hạng và nhãn theo từng truy vấn. Đây là phép đo trên 16 câu đổi màu có yêu cầu giữ loại áo. Trong phép thử bộ lọc nhiều màu ở phần trên, mốc so sánh là bản chốt, với Precision@5 là 60/80.

## Benchmark giữ kiểu dáng ở vị trí đầu

[Bộ 16 truy vấn](catalog_style_queries.tsv) dùng ảnh tham chiếu khác với bộ benchmark màu ở trên. [Script](catalog_style_benchmark.py) lấy tối đa tám ứng viên đã qua bộ lọc của API rồi so thứ tự ban đầu với hai phương án xếp lại theo embedding của vùng áo. Một phương án dùng crop RGB, phương án còn lại chuyển crop sang ảnh xám. Hai phương án cùng dùng trọng số 65% thứ tự theo crop và 35% thứ tự ban đầu. Chúng giữ vị trí của ảnh thiếu crop hợp lệ. Mô hình và detector chạy ngoại tuyến trong lượt benchmark.

Ảnh đứng đầu của mỗi phương án được gộp và xáo thứ tự theo từng truy vấn. Người chấm kiểm tra màu và loại áo trên ảnh màu, rồi so chiều dài tay, cổ áo và dạng họa tiết với ảnh tham chiếu. Điểm kiểu dáng là 2 khi các chi tiết nhìn thấy tương đồng, 1 khi có khác biệt hoặc có chi tiết khó xác định, và 0 khi kiểu dáng khác rõ rệt. Một ca đạt đồng thời khi màu, loại áo đều đúng và điểm kiểu dáng bằng 2.

| Phương án | Top 1 đúng màu và loại áo | Top 1 đạt thêm tiêu chí kiểu dáng | Điểm kiểu dáng trung bình (0–2) |
| --- | ---: | ---: | ---: |
| Bản demo | 13/16 | 6/16 | 1,438 |
| Xếp lại bằng crop RGB | 13/16 | 7/16 | 1,438 |
| Xếp lại bằng crop ảnh xám | 13/16 | 7/16 | 1,500 |
| Giữ cấu trúc theo nhãn ảnh mẫu | 12/16 | 7/16 | 1,563 |
| Giữ cấu trúc kèm cảnh báo nhiều màu | 13/16 | 7/16 | 1,500 |

Hai dòng cuối là phép thử thăm dò trên cùng bộ truy vấn sau khi xem kết quả crop. Phép thử giữ cấu trúc gọi lại API với các yêu cầu giữ tay, cổ và họa tiết đọc từ nhãn ảnh mẫu. Khi không có ảnh khớp cả ba, nó thử giữ tay và cổ, rồi giữ tay. Biến thể có cảnh báo giữ lại kết quả ban đầu nếu ảnh đứng đầu thay thế có hai nhóm màu lớn theo quy tắc 20% đã dùng ở benchmark trước. [Kết quả chi tiết](catalog_style_results.json) lưu thứ tự, mã chấm và thuộc tính đã giữ. Cả hai phép thử dùng một người chấm. Mức tăng chung tương ứng một truy vấn, nên các biến thể này được giữ trong benchmark nghiên cứu.

## Benchmark nhiều tổ hợp thuộc tính

[Bộ 40 truy vấn mới](catalog_combinations_queries.tsv) được cố định trước khi sửa engine, gồm bốn nhóm, mỗi nhóm 10 ca. Ba nhóm đối chứng kiểm tra giữ và đổi, loại bỏ, và lựa chọn một thuộc tính. Nhóm còn lại kiểm tra các tổ hợp như “đen tay dài hoặc trắng tay ngắn”. Hai lần đo đi qua cùng API và catalog cục bộ. [Script](catalog_combinations_benchmark.py) lưu kết quả, đối chiếu với điều kiện ghi trong bộ truy vấn, tạo bảng chấm mù ảnh top 1 và tính chỉ số.

| Chỉ số | Trước | Sau |
| --- | ---: | ---: |
| Top 1 đúng theo chấm ảnh trên cả 40 truy vấn | 25/40 | 32/40 |
| Top 1 đúng ở nhóm tổ hợp mới | 0/10 | 7/10 |
| Truy vấn trả được ảnh ở nhóm tổ hợp mới | 0/10 | 10/10 |
| Top 5 của 30 truy vấn đối chứng được giữ nguyên | — | 30/30 |

Ở nhóm tổ hợp mới, một ảnh top 1 được chấm sai vì áo xanh có họa tiết dù nhãn catalog là áo trơn, và hai ảnh được chấm chưa chắc. Phép chấm do một người thực hiện, ẩn thứ hạng và nhãn phiên bản. Tất cả 50 kết quả của nhóm tổ hợp sau sửa đều đáp ứng tổ hợp theo nhãn catalog. Khi chạy phép đối chiếu thăm dò bằng cách tách riêng hai bộ giá trị, có 25/50 vị trí bị ghép sai tổ hợp theo nhãn. Ví dụ, câu “đen tay dài hoặc trắng tay ngắn” cho ra áo trắng tay dài khi tách riêng điều kiện, còn bản dùng tổ hợp đứng đầu bằng áo trắng tay ngắn. [Kết quả từng truy vấn](catalog_combinations_results.json)

## Ưu tiên giữ kiểu trong top 5

[Bộ 24 truy vấn](catalog_rank_validation.tsv) dùng ảnh tham chiếu khác các bộ trước. Mỗi loại áo có ba ca chọn phương án và ba ca giữ riêng. [Script](catalog_rank_benchmark.py) lấy kết quả API trước thay đổi, so truy xuất có bổ sung điều kiện cấu trúc với kiểm tra màu trên crop, rồi tạo bảng chấm ẩn phiên bản cho ảnh đứng đầu. Mỗi ca đạt khi đúng màu, đúng loại áo và tương đồng về tay áo, cổ áo và dạng họa tiết nhìn thấy.

Theo nhãn catalog, có 5/24 ca mà ảnh đứng đầu chưa giữ đủ chi tiết từ ảnh mẫu. Ở 4 ca, ảnh giữ được nhiều chi tiết hơn đã có trong top 8. Tìm bổ sung theo cấu trúc và xếp lại trong top 8 cho cùng ảnh đứng đầu trên 24 ca. Bản tích hợp giới hạn việc đưa ảnh lên đầu trong top 5 để giữ nguyên tập kết quả top 5. Giới hạn này được chọn sau khi thấy phép tìm bổ sung đưa một áo khoác bị gắn nhầm loại từ hạng 8 lên đầu. Trên nhóm giữ riêng, giới hạn top 5 cho cùng top 1 với phương án cấu trúc đã chọn trên nhóm phát triển.

| Phép đo top 1 đồng thời đúng màu, loại áo và kiểu dáng | Chọn phương án | Giữ riêng |
| --- | ---: | ---: |
| Bản đang chạy trước cải tiến | 7/12 | 6/12 |
| Kiểm tra màu trên crop | 7/12 | 7/12 |
| Tìm theo cấu trúc | 8/12 | 7/12 |
| Tìm theo cấu trúc kết hợp kiểm tra màu | 8/12 | 8/12 |
| Bản tích hợp xếp lại trong top 5 | 8/12 | 7/12 |

Kiểm tra màu chỉ phát hiện một ca xung đột rõ trong 24 truy vấn. Bản dùng cấu trúc được chọn trước khi xem nhóm giữ riêng vì có kết quả ngang bản kết hợp trên nhóm phát triển và dùng được nhãn đã có. Phương án kết hợp trên nhóm giữ riêng được lưu làm kết quả bổ sung.

Bản tích hợp áp dụng khi truy vấn yêu cầu giữ kiểu và đổi một màu cho ảnh tham chiếu đã lập chỉ mục, với các điều kiện rõ ràng được xử lý trước khi ưu tiên kiểu. Qua API cục bộ, 24 truy vấn giữ nguyên tập ảnh top 5 và 40 truy vấn đối chứng giữ nguyên thứ tự top 5. Trên 24 truy vấn, trung vị thời gian là 154 ms trước và 153 ms sau, còn p95 lần lượt là 186 ms và 215 ms. Số liệu từ một lượt đo cục bộ và một người chấm ảnh. [Kết quả chấm, chẩn đoán và nghiệm thu API](catalog_rank_results.json)
