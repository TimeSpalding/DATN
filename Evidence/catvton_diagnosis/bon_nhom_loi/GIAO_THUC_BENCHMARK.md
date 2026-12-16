# Giao thức benchmark cải tiến CatVTON không train

Dự thảo cho lượt kiểm chứng tiếp theo. Giữ nguyên bộ 0b đã khóa và các bộ phát triển hiện có. Trước mỗi phép thử, lưu danh sách cặp, phiên bản mã, trọng số, quy tắc bật can thiệp và quy tắc chấm. Bảng ghi rõ nhóm nào từng dùng để chọn quy tắc. [Kế hoạch đồ án](../../../Kế%20hoạch%20đồ%20án%20chẩn%20đoán%20và%20cải%20thiện%20CatVTON%20không%20cần%20train.pdf)

## 1. Đo tác dụng của từng cách sửa trên đúng nhóm lỗi

Hai nhánh dùng cùng cặp người–áo, seed, checkpoint, độ phân giải, scheduler, số bước, guidance và xử lý biên. Mỗi lượt chỉ bật hoặc tắt can thiệp đang kiểm. Nếu đo thêm vào bản đang chạy, dùng **cùng bản V3 ở cả hai nhánh**, cùng điều kiện bật V3. Bắt đầu với DDIM 50, guidance 2,5, blur 9 và seed 42 để so được với các lượt trước. Khi kiểm độ ổn định có thể thêm seed 137, báo số cặp độc lập và số lượt theo seed riêng. [Cấu hình nghiên cứu đã xác nhận](../config_v0.json)

| Giả thuyết và đối chứng | Chỉ số chính cho lỗi đang kiểm | Đối chứng giữ chất lượng |
| --- | --- | --- |
| **Sai áo do tiền xử lý.** Cách đưa ảnh áo hiện tại so với cách có kiểm chất lượng ảnh tách và dùng lại ảnh nguyên bản khi tách hỏng. Nếu nguồn lỗi là mask bỏ sót áo cũ, đo lượt riêng giữ nguyên ảnh áo. | Chấm đúng loại, cổ và tay áo. Ghi riêng vải áo cũ còn sót. Nếu có vùng cổ/thân đã đánh dấu, đo độ phủ của phần áo cần giữ trên ảnh tách. | Có ảnh áo chụp riêng và ảnh đã tách tốt. Chấm xem có mất áo đúng, sinh thêm phụ kiện hay làm hỏng vùng tay. |
| **Sai màu.** Dùng chung ảnh diffusion, đối chiếu ảnh chưa chỉnh, V3 và cách sửa mới nếu có. Có thể thêm dịch Lab trung vị dùng cùng vùng đo làm đối chứng đơn giản. | ΔE00 trên vùng áo đo cố định. Tách áo trơn và áo nhiều màu. Với sọc, ghi màu từng dải và chênh L* giữa dải sáng và tối. Với unpaired, ghi rõ ảnh catalog là mốc tham chiếu. | Có các ca baseline vốn đúng màu. Chấm riêng mất nếp, logo và vùng sáng bị bệt hoặc cháy. |
| **Mất chi tiết.** Cùng dữ liệu và cấu hình, bật/tắt cách khôi phục từng vùng. | Tỷ lệ giữ đúng chữ/logo hoặc sọc theo checklist đã đặt. Nếu có chữ đọc được, đối chiếu nội dung ký tự. Đo tương phản sọc và mức giữ mép hình in trên vùng đã đánh dấu. Báo DINO/CLIP-I vùng áo làm chỉ số phụ. | Có ca baseline vốn giữ logo tốt và ca vùng cần giữ bị che một phần. Chấm chữ vẽ sai, sọc đứt và mất nếp. |
| **Sai độ dài.** Giữ V3 giống nhau, so mask mặc định với mask nới có điều kiện. Dùng nhãn chiều dài từ ảnh mặc hoặc dữ liệu sản phẩm. | Chấm gấu cụt, hợp phom hoặc quá dài. Khi có mốc gấu và hông nhất quán, đo vị trí gấu so với mốc hông theo tỷ lệ chiều dài thân. Với ảnh catalog chụp riêng, báo khớp phom theo rubric. | Có blazer ngang eo cùng loại. Ghi lỗi mới ở tay, cạp, túi và quần, kể cả khi gấu tốt lên. |

Vùng dùng để chấm pixel hoặc trích đặc trưng được xác định trước từ ảnh nguồn, ảnh chuẩn hoặc chú thích thủ công và dùng giống nhau giữa hai nhánh khi hình học cho phép. Nếu hình dáng đổi quá nhiều khiến vùng đo không còn đại diện cho áo, gắn cờ và đọc riêng. Các lỗi vùng ngoài áo dùng chung vùng bảo vệ để đo. CLIP/DINO và LPIPS hỗ trợ giải thích, còn nhãn quyết định chất lượng ảnh cuối.

## 2. Đo hiệu quả của cả pipeline trên cùng một tập

- **A · CatVTON gốc.** AutoMasker và cấu hình suy luận đã ghi, xuất ảnh thô.
- **B · Bản hiện tại với V3.** Dùng đúng mã V3 mà bản đề xuất định thay thế. Ghi trạng thái bật và phiên bản nguồn. Nhãn của V3 lịch sử áp dụng cho đúng PNG đã chấm.
- **C · Pipeline đề xuất.** Giữ cấu hình so sánh, bật các quy tắc đã qua đối chứng riêng ở mục 1. Ghi theo cặp can thiệp nào thực sự chạy.

So **A với C** để đo giá trị của toàn pipeline so với CatVTON gốc. So **B với C** để đo phần tăng thêm sau V3. Dùng cùng tập cho từng bảng ghép cặp. Các tập catalog, blazer và 0b có nguồn khác nhau, nên giữ kết quả từng tập. Ảnh 0b đã xem trong quá trình phát triển vẫn dùng cho kiểm tra hồi quy. Tuyên bố khả năng khái quát cần một tập chưa dùng để chọn hay chỉnh quy tắc.

Chỉ số chính là tỷ lệ TB/Y theo lượt chấm mù G/K/TB/Y. Báo bốn ô chuyển trạng thái: cả hai đạt, cả hai lỗi, **cứu** khi TB/Y → G/K, **xấu đi** khi G/K → TB/Y. Báo chênh lệch tỷ lệ lỗi trên cặp ghép và khoảng tin cậy. Khi dùng nhiều seed, số cặp độc lập vẫn là số cặp người–áo. Các pilot ít cặp đọc theo số ca và ảnh đối chiếu; bảng tổng hợp có thể dùng McNemar exact và bootstrap ghép cặp. Ghi rõ ai chấm, ai kiểm lại và mức độ che tên phiên bản. [Mã tính điểm đã kiểm](../../../scripts/catvton_frozen_eval.py)

Mỗi bản ghi có mã cặp, seed, loại nguồn, can thiệp và trạng thái kích hoạt, điểm hai ảnh, lỗi chính, các metric hợp lệ và thời gian. Đo thời gian ảnh thô và hậu xử lý riêng trên cùng GPU. Nếu đem lên web, ghi thêm thời gian chờ hàng đợi và thời gian trả kết quả. Phiếu chấm giữ ví dụ được cứu lẫn ví dụ phát sinh lỗi.

## 3. Tận dụng benchmark và ảnh đã có

| Nhánh | Dữ liệu dùng ngay | Việc còn thiếu trước khi triển khai |
| --- | --- | --- |
| V3 lưu ở 6A | 100 cặp 0b. TB/Y **61 → 59**, cứu **2**, xấu đi **0**, McNemar **p = 0,50**. Trên 30 ảnh được chỉnh, ΔE00 trung vị **33,25 → 4,06**. AI chấm mù, người dùng xác nhận 60 ảnh khác nhau. | Số liệu này gắn với bản V3 lưu ở 6A. Muốn báo kết quả bản demo có nhánh phục hồi mask áo trắng, xác minh phiên bản và chấm các ảnh đầu ra thay đổi. [Benchmark 0b](../doi_chieu_plan/pha4_0b_tong_hop.json) |
| Chuẩn hóa ảnh áo catalog | 12 cặp, 2 seed, kết quả sau soát **9 → 7/24 lượt TB/Y**, cứu **3**, xấu đi **1**. | Đo cổng phát hiện ảnh tách hỏng. Giữ riêng các ca cổng cứu được và các ca vốn ổn mà cổng chọn sai. [Ảnh và phiếu catalog](../benchmark_catalog_moi/review_67f833dcd4/review.html) |
| Nới mask hông | 4 blazer dài và 4 đối chứng. Gấu blazer tốt hơn **8/8 lượt**. Nới đồng loạt làm gấu áo ngang eo dài quá mức **7/8 lượt**. | Đo cổng xác nhận chiều dài, nhất là blazer ngang eo. Khi tích hợp, đo V3 hiện tại so với **cùng V3 + mask nới có điều kiện**. [Ảnh và phiếu gấu](../benchmark_catalog_moi/kiem_chung_mask_hong_mau_moi/review_a2c4541b/review.html) |

Ưu tiên CPU để tính lại các metric vùng đã lưu, kiểm rủi ro chọn sai và chuẩn bị phiếu chấm. Đầu ra diffusion đã khớp ảnh đầu vào, mask, cấu hình và phiên bản có thể dùng lại. Chỉnh hậu xử lý dùng chung ảnh diffusion. Với tích hợp mới, dùng quota cho các cặp mà ảnh đưa vào model hoặc mask hiệu lực thật sự thay đổi. Chốt trước phiên bản và cặp đối chiếu rồi mới chạy.

## 4. Đánh đổi thời gian cho thử lại có điều kiện

- **Bằng chứng đang có.** Pilot 24 cặp có 9 cặp đạt ở cả hai seed, 2 cặp đang đạt ở seed 42 nhưng lỗi ở seed 137, và 13 cặp lỗi ở cả hai. Chọn theo nhãn tốt nhất trong hai ảnh cứu thêm 0 cặp. Kết quả chỉ nói về hai seed đã thử trên bộ này. [Bảng Best-of-2](../doi_chieu_plan/pha2_best_of_2.csv)
- **Mốc tiếp theo phù hợp quota.** Ưu tiên kiểm quy tắc trả ảnh catalog nguyên bản khi tách hỏng, nhờ dùng lại hai đầu ra đã lưu. Nếu cần khảo sát seed, chọn trước một pilot nhỏ có các ca lỗi và nhóm đã đạt. Ví dụ 12 ca lỗi và 4 đối chứng, N=3, lưu trước seed và dùng lại seed 42 nếu đúng phiên bản. Khi đó cần 32 ảnh mới, khoảng 30–32 phút suy luận lý tưởng trên hai T4, chưa tính setup. Chỉ mở rộng số seed/cặp sau khi xem cận trên theo nhãn, bằng cách chọn kết quả tốt nhất trong các ảnh đã có cho từng cặp.
- **Kết luận có phạm vi.** Một seed cứu được ca lỗi cho thấy ca đó nhạy với seed. Lỗi ở mọi seed đã thử được ghi là lỗi lặp trong cấu hình đó. Chỉ đưa vào phần dư sau khi đã kiểm ảnh đầu vào, mask và các biến suy luận phù hợp. Phần dư mô tả phạm vi khảo sát, chưa xác định giới hạn tuyệt đối của CatVTON.
- **Tách cận trên và chất lượng thực tế.** Trên nhóm vốn lỗi, báo số ca có ít nhất một ảnh đạt theo nhãn. Khi kiểm bộ chọn, dùng cả ca vốn đạt để thấy thoái lui. Nếu tinh chỉnh trọng số metric, chia theo cặp người–áo, giữ toàn bộ seed của một cặp trong cùng tập. So chất lượng ảnh bộ chọn thực sự trả về với seed mặc định và với cận trên theo nhãn. Số tổng ở pilot được phân tầng theo nhóm vì tỷ lệ ca khó được chọn chủ đích.
- **Đo chi phí khi vận hành.** Đối chiếu một lượt sinh, nhiều lượt cho mọi job và thử lại có điều kiện nếu có tín hiệu nhận biết đủ tin cậy. Báo TB/Y, tỷ lệ job thử lại, số ảnh sinh mỗi job, thời gian chờ hàng đợi và thời gian trả ảnh p50/p95. Đo trên luồng thật vì tải song song, cache và hậu xử lý làm độ trễ hiệu dụng khác tích của N với thời gian một ảnh.

## 5. Kiểm tra cổng tách áo trên CPU

- **Ca tái hiện B-0038.** Cổng phát hiện SCHP gán 82,6% vùng giữa thân trên đang xét thành Dress và giữ ảnh catalog gốc. Trong benchmark đã lưu, ảnh gốc đạt G/K ở hai seed, còn ảnh dùng áo đã tách bị TB ở cả hai do mất cổ cao. Đây là ca đã dùng để hình thành quy tắc. [Ảnh đối chiếu](kiem_tra_cat_ao/doi_chieu.jpg) · [Benchmark đã lưu](../ket_qua_cham_mu_ai_theo_cap_01569ea612.csv)
- **96 ảnh VITON-HD có người mặc.** Lấy 72 ảnh train và 24 validation từ archive màu, giữ nguyên 36 ảnh test. Cổng giữ ảnh gốc ở 4/96 ca, gồm ba ca vùng áo quá nhỏ và một ca xung đột nhãn Dress. Trong 95 ảnh đo được vùng giữa thân trên, có chín ca mask tách giữ dưới 90% mask tham chiếu ở vùng này. Cổng bắt bốn ca và cho qua năm ca. D-0003 mất vùng cổ/ngực của áo in và D-0023 mất một mảng lớn thân áo. D-0098 có vùng đo cục bộ rỗng nên chỉ đóng góp vào phép đo toàn áo. [Số liệu từng ảnh](kiem_tra_cat_ao/tung_anh.csv) · [Tổng hợp và hash](kiem_tra_cat_ao/tong_hop.json)
- **Quyết định.** Giữ cổng trong luồng thí nghiệm. Cổng chặn được vài ca tách hỏng rõ, đồng thời vẫn bỏ lọt ca mất nhiều vải. Phép đo CPU dùng mask tham chiếu của VITON-HD làm chỉ báo độ phủ. Muốn đánh giá ảnh thử đồ, chạy A/B cùng người và seed trên các ca mà cổng đổi đầu vào, kèm ca đối chứng có ảnh tách hợp lệ. Nếu có đúng ảnh áo chụp riêng cùng sản phẩm, ưu tiên dùng nó làm đầu vào. Với quota hiện tại, ưu tiên nhánh nới mask hông giới hạn cho sản phẩm có phom dài đã xác nhận. Đo thêm trên blazer ngang eo vì nhóm đối chứng cũ chủ yếu là các kiểu áo ngắn khác.
- **Luồng web đã có nền bất đồng bộ.** Spring Boot lưu job trạng thái `QUEUED` và gửi qua RabbitMQ. AI worker xử lý rồi trả trạng thái, giao diện truy vấn theo `jobId`. Phần chất lượng và chi phí của việc thử nhiều seed vẫn cần benchmark riêng. [Tạo và gửi job](../../../backend-java/src/main/java/com/imagesearch/backend_java/tryon/service/TryOnService.java) · [AI worker](../../../backend-ai/app/mq/consumer.py) · [Truy vấn trạng thái](../../../frontend/src/services/tryonService.js)

## 6. Kiểm tra tương tác V3 và nới mask hông

Notebook tái sử dụng 32 ảnh CatVTON gốc theo hai nhánh mask của pilot đã lưu. Kiểm SHA-256 của từng ảnh theo audit, tái dựng mask rồi so với mask đã dùng khi render. Chạy cùng mã V3 của API trên cả hai nhánh, với mask tương ứng. Chấm mù 16 bảng A/B về độ dài, lỗi tay/quần, gấu cắt ngang và điểm G/K/TB/Y. Báo ổn định ở cấp cặp khi nhánh nới được ưu tiên về gấu ở cả hai seed. Báo riêng điểm tổng thể và các lỗi mới. [Notebook](../../../catvton_v3_mask_hong.ipynb) · [ZIP input](../../../catvton_v3_mask_hong_input.zip)

Chính sách thử nghiệm chọn nhánh nới cho bốn mẫu đã gắn nhãn blazer dài và giữ mask mặc định cho bốn áo ngang eo. Nhãn lấy từ pilot dựa vào phom ảnh sản phẩm. Phép thử đo tác động của mask khi có V3 và cho đối chiếu với nới đồng loạt. Kiểm chứng phân loại chiều dài tự động cần blazer ngang eo cùng loại và mẫu độc lập.

Lượt Kaggle `032512e6` đã kiểm đủ hai ZIP. Chấm AI trước khi mở khóa ghi nhận **4/4 blazer dài tốt hơn về gấu ở cả hai seed**, và toàn bộ 16 lượt có **11 TB/Y với mask mặc định, 7 với nới đồng loạt, 4 với nới theo nhãn phom**. Áo cam H-S03 lộ lỗi riêng do V3 chọn vùng màu tham chiếu lẫn nền. Đọc các số theo phạm vi 8 cặp pilot đã dùng. [Kết quả và ảnh đối chiếu](v3_mask_hong_032512e6/KET_QUA.md)

## 7. Thử cổng kiểm tra vùng lấy màu của V3 trên CPU

Giữ ảnh CatVTON gốc nếu mask lấy màu phủ ít nhất 80% khung, màu đại diện có chroma Lab tối đa 15, và ít nhất 30% pixel trong mask có chroma từ 35. Ba điều kiện cùng xuất hiện ở H-S03, nơi vùng áo cam và nền gần trung tính bị gộp lại. Ngưỡng được chọn từ ca phát triển này. Phép thử đối chiếu ba nhánh bằng ảnh đã lưu: CatVTON gốc, V3 và V3 có cổng. Cổng chọn một trong hai ảnh đã có, tùy tín hiệu từ ảnh mẫu. [Mã benchmark](../../../scripts/benchmark_v3_reference_guard.py)

Trong pilot hông, V3 đổi 5/32 ảnh. Cổng chặn đúng bốn ảnh H-S03 của cùng một áo qua hai seed và hai mask. Trên 96 ảnh paired thuộc train/validation của archive màu, cổng giữ cả 6 ảnh V3 đã chỉnh. ΔE00 của màu trung vị so với vùng áo ảnh người chuẩn giảm từ 23,93 xuống 2,62 trên sáu ảnh ấy, và cổng giữ mức 2,62. Trên archive 100 cặp unpaired có phiên bản V3 cũ, cổng giữ cả 11 ảnh V3 đã chỉnh. Hai archive kiểm hồi quy cung cấp ca giữ lại; H-S03 vẫn là áo duy nhất gây lỗi mà cổng đã chặn. [Kết quả và ngưỡng](kiem_tra_vung_lay_mau/tong_hop.json) · [Số đo từng ảnh](kiem_tra_vung_lay_mau/tung_anh.csv)

Trước khi đề nghị tích hợp vào web, đối chiếu trên catalog mới có áo màu bão hòa trên nền không đều và áo nhiều màu thật có vùng trung tính chiếm đa số. Cố định ngưỡng, chấm mù màu và chi tiết trên các ca V3 thực sự đổi ảnh. Báo riêng ca sửa sai tránh được, ca chỉnh đúng bị tắt và ca giữ nguyên. Tập test paired đã khóa giữ nguyên trong lượt này.

### Thay nền có kiểm soát để thử lại nguyên nhân

Tái sử dụng 36 cặp paired, gồm toàn bộ 24 cặp validation và 12 cặp train có tỷ lệ màu bão hòa cao nhất trong vùng áo mẫu lưu sẵn. Mỗi cặp có một ảnh catalog sạch làm đối chứng và hai nền xám tổng hợp. Khi thay nền, giữ nguyên pixel trong vùng áo đã lưu, ảnh CatVTON thô, ba mask trên ảnh người và cấu hình V3. Phép đo ΔE00 dùng màu Lab trung vị trên giao của mask áo trên ảnh chuẩn, mask phân đoạn áo sinh và vùng inpaint đã lưu. Mốc thay đổi trên 2 điểm được dùng để đếm lượt lợi/hại trong phép thử này. Đơn vị độc lập là cặp người–áo. Mỗi nền là một lượt lặp theo cặp. [Cấu hình](kiem_tra_vung_lay_mau/stress_nen/setting.json) · [Mã tái lập](../../../scripts/benchmark_v3_background_stress.py)

| Phép đo | V3 | V3 có cổng |
| --- | ---: | ---: |
| Lượt thay nền có ΔE00 cao hơn ảnh thô trên 2 điểm | 19/72 | 13/72 |
| Riêng nhóm validation, số lượt xấu hơn ảnh thô trên 2 ΔE00 | 7/48 | 6/48 |
| ΔE00 trung vị trên nhóm nền thay thế | 5,10 | 5,01 |

Ảnh thô có ΔE00 trung vị 4,10 trên cùng nhóm. Cổng chặn 8 lượt V3 chỉnh màu, gồm 6 lượt làm xấu trên 2 điểm, 1 lượt có lợi trên 2 điểm và 1 lượt thay đổi trong biên 2 điểm. Các lượt làm xấu thuộc 11 cặp, cổng chặn được ít nhất một lượt ở 5 cặp. Trên 36 đối chứng nền sạch, cổng không đổi ảnh nào. [Tổng hợp](kiem_tra_vung_lay_mau/stress_nen/tong_hop.json) · [Theo từng lượt](kiem_tra_vung_lay_mau/stress_nen/tung_anh.csv)

**D-0060 tái hiện cơ chế trên một áo khác.** Cùng áo đỏ và cùng ảnh CatVTON, cả hai nền xám làm gần một nửa vùng lấy màu rơi vào nền, khiến thân áo ngả xám. Hai mức phủ 79,7% và 80,8% nằm hai phía ngưỡng 80%, nên cổng chỉ cứu một trong hai lượt. Trên nền gradient, ΔE00 tăng 1,86 → 24,08 và cổng giữ kết quả đã chỉnh sai. Trên nền không đều, ΔE00 tăng 1,86 → 24,32 và cổng trả lại ảnh thô ở mức 1,86. Nền nhân tạo giúp đối chứng nguyên nhân, còn đo khả năng dùng trên catalog thực cần ảnh có nền tự nhiên. Giữ cổng ở nhánh nghiên cứu. Lượt tiếp theo có thể so mask heuristic với IS-Net đã thử trước đây, dùng cùng ảnh thô và kiểm cả cảnh áo in hoặc nhiều màu thật. [Ảnh hai lượt D-0060](kiem_tra_vung_lay_mau/stress_nen/doi_chieu.jpg)

### Đối chứng IS-Net để tách vùng áo mẫu

Chạy IS-Net cùng checkpoint với notebook tách nền trước đây. Chỉ lấy mask mới để tính màu tham chiếu. Giữ nguyên mã V3, ảnh CatVTON, vùng chỉnh trên ảnh người và chỉ số đo. Xác minh đủ 108 lượt gồm 36 nền sạch và 72 lượt thay nền. IS-Net tốn trung vị 1,43 giây mỗi ảnh áo trên CPU của máy chạy thử. [Mã](../../../scripts/benchmark_v3_isnet.py) · [Số liệu](kiem_tra_vung_lay_mau/stress_nen/isnet/tong_hop.json)

| Trên 72 lượt thay nền | CatVTON thô | V3 | V3 có cổng | V3 + IS-Net |
| --- | ---: | ---: | ---: | ---: |
| ΔE00 trung vị so với áo trên ảnh người chuẩn | 4,10 | 5,10 | 5,01 | 4,39 |
| Lượt ΔE00 tăng trên 2 điểm so với ảnh thô | 0 | 19 | 13 | 3 |
| Riêng validation, lượt ΔE00 tăng trên 2 điểm | 0/48 | 7/48 | 6/48 | 3/48 |

So với V3, nhánh IS-Net tránh được 17 lượt làm xấu trên 2 điểm, còn 2 lượt xấu cũ và phát sinh 1 lượt xấu mới. Trên 36 đối chứng nền sạch, cả hai nhánh có một lượt lệch hơn ảnh thô trên 2 điểm. D-0060 giữ được màu đỏ trên cả hai nền. Phản ví dụ D-0070 cho thấy IS-Net bỏ mất mảng vải sáng giữa một áo sọc, khiến ΔE00 tăng 2,10 → 30,67 ở nền gradient. Ở D-0069, mask IS-Net có IoU khoảng 0,995–0,998 với vùng áo lưu sẵn, nhưng V3 vẫn đổi màu theo hướng bất lợi với ảnh người paired, nên còn cần xem thống kê màu và điều kiện bật V3. [Ảnh ca tốt và ca xấu](kiem_tra_vung_lay_mau/stress_nen/isnet/doi_chieu.jpg) · [Theo từng lượt](kiem_tra_vung_lay_mau/stress_nen/isnet/tung_anh.csv)

Trên ảnh nguồn H-S03, phần pixel cam trong vùng lấy màu tăng khoảng 40,2% → 96,8% với IS-Net. Mask giữ 99,1% pixel cam theo ngưỡng RGB mô tả. Phép đo này thuộc bước chọn vùng áo mẫu. Kết luận ở mức ảnh thử đồ dùng bộ thay nền tổng hợp, nơi IS-Net giảm tác hại của nền so với V3 hiện tại. Ảnh thô vẫn có ΔE00 trung vị thấp nhất trong bảng. [Mask H-S03](kiem_tra_vung_lay_mau/stress_nen/isnet/H-S03_mask.jpg) · [Số đo vùng tham chiếu](kiem_tra_vung_lay_mau/stress_nen/isnet/H-S03_mask.json)

### Tách lỗi thiếu vải ở mask ảnh mẫu và lỗi lấy mẫu trên ảnh sinh

Với mask IS-Net của ảnh mẫu, dùng tỷ lệ diện tích lỗ kín so với diện tích mask sau khi lấp. Đặt ngưỡng phát triển **3%** từ ca D-0070. Đối chiếu hai nhánh khi vượt ngưỡng: lấp lỗ và chạy V3, hoặc giữ ảnh CatVTON thô. Đo trên cùng 108 lượt từ 36 cặp. Tám lượt của ba cặp vượt ngưỡng, trong đó chỉ hai lượt D-0070 có V3 chỉnh ảnh. Trên 72 lượt thay nền, số lượt xấu hơn ảnh thô trên 2 ΔE00 là **3** với IS-Net, **3** khi lấp lỗ và **2** khi giữ ảnh thô có điều kiện. ΔE00 trung vị tương ứng là **4,39**, **4,39** và **4,28**. Trên 36 lượt nền sạch, điểm không đổi. [Tổng hợp](kiem_tra_vung_lay_mau/stress_nen/isnet_holes/tong_hop.json) · [Từng lượt](kiem_tra_vung_lay_mau/stress_nen/isnet_holes/tung_anh.csv)

Ở nền gradient của D-0070, lấp lỗ làm ΔE00 giảm **30,66 → 9,54** nhưng sót mảng vải bị khoét thông ra ngoài. Cổng giữ ảnh thô đạt **2,10**. Ở nền xám không đều, lỗ khép kín và cả hai nhánh trả về ảnh thô ở mức **2,10**. Kết quả cho thấy cổng xử lý được ca dùng đặt ngưỡng. Cần áo sọc độc lập có cả khe thật như khoảng hở cổ hoặc nách để đo độ khái quát trước khi tích hợp. [Mask và ảnh D-0070](kiem_tra_vung_lay_mau/stress_nen/isnet_holes/D-0070_mask.jpg)

Ở D-0069, mask inpaint bao phủ toàn bộ áo chuẩn, còn phân đoạn áo trên ảnh sinh chỉ bao phủ 6,7% mask áo chuẩn. Vùng V3 dùng để đo màu sau erosion bao phủ khoảng 4,0% vùng áo chuẩn, đồng thời 57,7% pixel của vùng đo rơi ra ngoài vùng áo chuẩn. Trên ảnh có thể thấy phần đo dồn vào quai và một dải ở cạp quần. Giữ nguyên ảnh sinh, ảnh mẫu, mask mẫu và mask inpaint. Khi chỉ thay mask phân đoạn áo sinh bằng mask áo của ảnh paired, ΔE00 dùng để kích hoạt V3 giảm **25,08 → 3,61**. V3 giữ nguyên ảnh và ΔE00 so với ảnh người chuẩn trở về **1,91**, so với **10,76** khi dùng mask sinh lưu sẵn. Mask của ảnh paired được dùng làm đối chứng chẩn đoán, vì luồng unpaired không có ảnh thật để cung cấp mask đó. [Vùng V3 lấy màu](kiem_tra_vung_lay_mau/stress_nen/isnet_holes/D-0069_vung_do.jpg) · [Đối chiếu hình ảnh](kiem_tra_vung_lay_mau/stress_nen/isnet_holes/D-0069_anh_doi_chieu.jpg) · [Số liệu](kiem_tra_vung_lay_mau/stress_nen/isnet_holes/D-0069_Lab.json)

### Cổng kiểm diện tích vùng áo sinh

Tính diện tích giao giữa mask áo sinh và mask inpaint, chia cho diện tích inpaint. Giữ ảnh thô nếu kết quả dưới **5%**, ngưỡng phát triển dựa trên D-0069 có tỷ lệ **3,61%**. Trên 96 cặp paired phát triển, cổng chặn đúng lượt D-0069 và giữ 5 lượt chỉnh màu khác. Trên 100 cặp unpaired của archive V3 cũ, giữ 11/11 lượt chỉnh màu. Trên bộ paired, thay đổi ở D-0069 thể hiện trên vùng áo giao với mask chỉnh. ΔE00 trung vị toàn vùng áo chuẩn của riêng ca này gần như ngang nhau, khoảng **3,43** với ảnh thô và **3,39** sau V3. [Kết quả theo cặp](kiem_tra_vung_lay_mau/cong_vung_ao_sinh/tung_cap_luu.csv)

Khi ghép IS-Net, cổng lỗ kín ảnh mẫu và cổng diện tích áo sinh, số lượt xấu hơn ảnh thô trên 2 ΔE00 trên bộ thay nền giảm theo thứ tự **19 → 3 → 2 → 0/72**. Hai lượt được cổng áo sinh chặn vẫn là cùng một cặp D-0069. Ở ngưỡng hơn 2 điểm, cấu hình ghép có 0 lượt tốt hơn ảnh thô trên bộ thay nền tổng hợp, nên kết quả hiện hỗ trợ giảm lỗi do chỉnh màu. [Tổng hợp và ngưỡng](kiem_tra_vung_lay_mau/cong_vung_ao_sinh/tong_hop.json)

### Kiểm hồi quy cấu hình màu cố định trên 36 cặp paired

Chốt IS-Net, ngưỡng lỗ kín 3% và ngưỡng diện tích áo sinh 5% trước khi đọc ảnh của 36 cặp thuộc tập test paired. Danh sách này từng dùng trong thí nghiệm học bộ chỉnh màu và không giao với 96 cặp dùng cho các ngưỡng trên. Chạy lại V3 trên CPU cho cả hai nhánh với cùng ảnh CatVTON. V3 replay trùng 34/36 ảnh lưu. Hai trường hợp khác biệt có sai số RGB trung bình dưới 0,00002 trên thang 0–255, được ghi rõ do phép so dùng cùng mã replay cho hai nhánh. [Cấu hình đã chốt](kiem_tra_vung_lay_mau/mau_36_cap_da_khoa/setting.json)

V3 và ứng viên đều chỉnh 2/36 lượt, cả hai lượt giảm trên 2 ΔE00 so với ảnh thô trên vùng áo chuẩn. Ứng viên khác V3 ở một lượt, chênh ΔE00 toàn áo khoảng 0,02 điểm. Hai cặp bị gắn cờ lỗ ở IS-Net vốn cho kết quả V3 y hệt ảnh thô. Trung vị toàn bộ 36 cặp theo vùng áo chuẩn là **3,62** với cả ảnh thô, V3 và ứng viên. Phép thử cho thấy giữ được hai ca V3 sửa màu hiệu quả trên bộ này. Mức cải thiện giảm lỗi trên nền tổng hợp cần báo riêng. [Số liệu](kiem_tra_vung_lay_mau/mau_36_cap_da_khoa/tong_hop.json) · [Ảnh ca D-0082](kiem_tra_vung_lay_mau/mau_36_cap_da_khoa/doi_chieu.jpg)

Ứng viên màu đã có thể đưa vào phép đo pipeline cuối. Lượt cuối cần so CatVTON gốc, V3 và cấu hình theo điều kiện trên cùng cặp unpaired. Đo riêng blazer đã xác nhận phom và cấu hình nới hông, dùng cùng hậu xử lý khi đo riêng tác dụng của mask. Các chỉ số màu paired ở trên không thay cho chấm mù chất lượng thử đồ tổng thể.

### Benchmark hồi cứu trên 100 cặp VITON-HD unpaired

Khóa phiên bản DDIM 50, guidance 2,5, seed 42 và đúng manifest của archive 100 cặp. Dùng chung ảnh CatVTON thô, ảnh áo mẫu, mask áo sinh và mask inpaint. So ảnh thô, mã V3 hiện tại có phục hồi vải trắng, và cùng mã V3 dùng IS-Net cùng hai cổng đã chốt. Có 90 cặp trùng từng pixel ở ba nhánh và giữ nhãn thô đã chấm. Chấm lại 28 ảnh khác nhau trong 10 bảng xáo thứ tự. Đây là đánh giá hồi cứu cho nhánh hậu xử lý màu. Nới mask hông có benchmark riêng. [Cấu hình](kiem_tra_vung_lay_mau/mau_100_unpaired/setting.json) · [Phiếu chấm](kiem_tra_vung_lay_mau/mau_100_unpaired/phieu_cham_mu_ai.csv)

| Chỉ số | CatVTON thô | V3 hiện tại | V3 + IS-Net và hai cổng |
| --- | ---: | ---: | ---: |
| Ảnh TB/Y trên 100 cặp | 35 | 34 | 34 |
| Ca cứu / ca xấu đi so với CatVTON thô | — | 1 / 0 | 1 / 0 |
| ΔE00 trung vị theo một mask áo mẫu lưu sẵn | 3,79 | 3,47 | 3,55 |

Cả hai nhánh hậu xử lý cứu B-0057. B-0019 giữ được dải trắng và tránh nhuộm tím vùng cổ nhờ bỏ qua mask IS-Net có lỗ lớn, nhưng ảnh vẫn TB do màu còn lệch. Ở B-0042, nhánh IS-Net bỏ gần hết vải trắng và ưu tiên họa tiết. L* trung vị vùng tham chiếu từ **93,92 xuống 60,25**, khiến V3 chỉnh áo trắng thành xám. Mask tham chiếu lưu để tính ΔE00 ở ca này cũng đã bỏ phần lớn vải trắng, nên ΔE00 giảm **24,68 → 4,38** dù ảnh xấu đi ở màu thân áo. Lỗi vải sót ở cổ tay có sẵn giữ cả ba ảnh ở mức TB. Chấm mù và đối chiếu ảnh giải thích được điều mà ΔE00 đơn lẻ bỏ sót. [Bảng theo cặp](kiem_tra_vung_lay_mau/mau_100_unpaired/ket_qua_cham.csv) · [Đối chứng B-0042](kiem_tra_vung_lay_mau/mau_100_unpaired/B-0042_mat_na.jpg) · [Audit mask](kiem_tra_vung_lay_mau/mau_100_unpaired/ca_mask_tham_chieu.json)

Giữ V3 làm cấu hình màu mặc định theo bằng chứng hiện có. Cấu hình IS-Net giảm tác hại của nền trên bộ thay nền tổng hợp, nhưng không giảm TB/Y thêm trên 100 cặp catalog lưu sẵn và có lỗi màu mới ở B-0042. Tách số 100 cặp VITON-HD này khỏi số 0b và khỏi pilot nới hông. [Tổng hợp chấm](kiem_tra_vung_lay_mau/mau_100_unpaired/tong_hop_cham.json) · [Tổng hợp màu](kiem_tra_vung_lay_mau/mau_100_unpaired/tong_hop_dinh_luong.json)

### Giao thức kiểm lại nới mask theo phom trên tập con 0b

So **CatVTON + V3 với mask gốc** và **CatVTON + V3 với mask nới sát hông**. Hai nhánh giữ chung ảnh đầu vào, DDIM 50 bước, guidance 2,5, blur 9, mã V3 và seed 42/137. V3 nhận mask trước blur của từng nhánh. Quy tắc thử nghiệm chỉ nới khi đã xác nhận áo phom dài và việc mở rộng thay đổi mask ở latent. Áo crop hoặc chưa rõ phom giữ ảnh gốc của pipeline V3. Nhánh nới cưỡng bức ở hai ca đối chứng dùng để quan sát rủi ro bật nhầm.

Chọn từ ảnh áo tham chiếu của 0b trước khi sinh lượt này. Bốn blazer dài theo phom quan sát là T-001, T-011, T-018 và T-099. Đối chứng gồm blazer crop T-052 và ảnh áo phối lớp chưa rõ chiều dài T-075. Kiểm SHA-256 pixel RGB để loại ảnh trùng với pilot hông trước. Đây là sáu cặp của một tập con chọn theo phom, mỗi cặp có hai lượt lặp. Chiều dài khi mặc chưa có ảnh đối chiếu. Phom được gán thủ công, độ chính xác của một bộ nhận dạng phom tự động chưa được đo.

Tiêu chí pilot đã khóa. Ít nhất **3/4 cặp dài** được chọn gấu của nhánh nới ở cả hai seed. Kết quả hòa hoặc không rõ không tính thắng. Trong mọi lượt nhóm dài, cần tránh phát sinh TB/Y và lỗi rõ mới ở tay, quần ngoài phần được che đúng phom hoặc gấu cắt ngang. Báo riêng số ca từ TB/Y lên G/K, ca đi ngược chiều và ảnh không đổi. Ghi ΔMAE dưới vùng mở mask để đối chiếu khi thấy dấu hiệu ảnh hưởng đến quần. Chốt kết luận sau khi đọc phiếu mù và mở khóa nhánh.

[Notebook](../../../catvton_blazer_do_dai_kiem_chung_0b.ipynb) · [Input và manifest](../../../catvton_blazer_do_dai_kiem_chung_0b_input.zip). Manifest SHA-256 `425eaa72af83d3b8824b47ed5919655a4b516786346606975bf94c4a59e32994`.

**Kết quả lượt `7a8b0f9ff397`.** Chấm mù AI 24 ảnh trước khi mở khóa. Nhánh nới thắng về gấu ở 5/8 lượt nhóm dài, tương ứng **2/4 cặp** thắng ở cả hai seed. TB/Y nhóm dài **8/8 → 8/8**. Áp quy tắc có điều kiện cho toàn bộ sáu cặp cho TB/Y **12/12 → 12/12**, tính hai seed mỗi cặp. Có một lượt gấu bị cắt ngang mới ở T-001. Bật nới cưỡng bức ở blazer crop T-052 làm vạt kéo dài thêm qua hông ở cả hai seed. Lượt này chưa đạt tiêu chí đã khóa. [Kết quả và phiếu chấm](blazer_do_dai_0b/KET_QUA.md)
