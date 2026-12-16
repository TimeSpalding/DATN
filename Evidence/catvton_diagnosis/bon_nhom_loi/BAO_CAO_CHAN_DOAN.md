# Chẩn đoán bốn lỗi CatVTON trước khi chọn cách sửa

Bộ khám phá có 41/100 ca TB hoặc Y. Nhãn chính gồm 17 sai áo, 14 sai màu, 5 mất chi tiết và 5 sai độ dài. Các nhãn ghi hiện tượng thấy trên ảnh. Một ca có thể có nhiều nguyên nhân và một nguyên nhân có thể tạo ra nhiều hiện tượng. Ví dụ, P-28 và P-30 có nhãn sai áo trên C2, đồng thời áo tối bị kéo sáng mạnh với ΔL* lần lượt +65,44 và +47,01. Cần kiểm tra phom và hoa văn trước khi quy hai ca đó cho sai cấu trúc áo. [Bảng 41 ca](../doi_chieu_plan/pha1_41_ca_loi.csv) · [Nhãn và số đo C2](../../W09/step2_33_ca_loi_C2_so_bo.csv)

Các hình lấy từ output đã lưu. Với các phép thay ảnh đầu vào, mask hoặc guidance, so sánh giữ cùng người, seed và các biến còn lại theo từng thí nghiệm. Các ca VITON-HD unpaired chỉ có ảnh áo catalog làm mốc màu. Ánh sáng và hình dạng vải khi mặc có thể khác ảnh phẳng. [Giao thức của đề tài](../../../Kế%20hoạch%20đồ%20án%20chẩn%20đoán%20và%20cải%20thiện%20CatVTON%20không%20cần%20train.pdf)

Xem [Phân tích cơ chế từng bước](CO_CHE_TRONG_CATVTON.md) để đối chiếu chính xác dữ liệu đi vào VAE, UNet, CFG và DDIM. [Hình ảnh người ngay trước VAE](05_dieu_kien_nguoi_truoc_vae.jpg)

## 1. Sai áo

![Sai áo do tách nhầm và do mask bỏ sót](01_sai_ao.jpg)

**Ảnh áo đầu vào bị mất thông tin trước khi CatVTON chạy.** Ở B-0038, SCHP LIP gán **82,6% vùng giữa thân trên đang xét** cho lớp Dress. Quy tắc chỉ lấy lớp top/coat giữ lại phần vải bên dưới nhưng xóa phần lớn thân trên và cổ cao. Cùng người, seed 42 và mask, ảnh catalog nguyên bản cho áo cổ cao. Bản đưa ảnh đã tách vào tạo cổ khoét rộng và lộ lớp áo trắng. Như vậy, phần tách ảnh áo là nguyên nhân trực tiếp ở ca này. Trong benchmark catalog, tách áo có lợi ở vài ca nhưng cũng gây lỗi mới ở một ca. Cổng kiểm tra chất lượng vùng tách là bước sửa phù hợp trước khi dùng rộng. [Bản đồ lớp của B-0038](../pilot_01569ea612_B0038_nhan_dress.jpg) · [Audit phân đoạn](../pilot_01569ea612_input_guard_replay.json) · [Benchmark catalog đã soát](../benchmark_catalog_moi/review_67f833dcd4/review.html)

**Một phần áo cũ vẫn hiện diện trong ảnh người đã che.** Ở T-074, mask gốc chỉ phủ **1.306/4.157 pixel (31,42%)** vùng gấu ren được đánh dấu. Mở thêm vùng vải làm ren giảm rõ ở seed 42 và giảm nhẹ ở seed 137. Đây là bằng chứng cho ảnh hưởng của mask ở vị trí này. Ở T-068, mask đã phủ **88,59%** vùng cổ ren được đánh dấu, nhưng seed 42 vẫn sinh lại hình cổ cũ. Độ phủ cao vẫn có thể để lại tín hiệu ở mép hoặc cho phép mô hình tái tạo hình dáng tương tự. Ảnh ở vị trí các ngón tay, tóc hoặc cạp quần cần được giữ khi sửa mask. [Các ô pixel và thí nghiệm hai seed](../mat_na_tham_chieu_ao_cu/review_1b77664b422c/audit.json)

**Phạm vi quyết định.** Kiểm chất lượng ảnh tách trước, dùng ảnh áo chụp riêng cùng sản phẩm nếu có, và giữ ảnh catalog nguyên bản khi tách làm mất vùng cổ/thân áo. Với sót vải, chỉ mở ở nơi xác định được vật liệu của áo cũ. Trong tiền kiểm CPU, hạ ngưỡng SCHP chung cho T-074 mở **1.997 pixel** nhưng chạm tay và bỏ qua vùng ren đã đánh dấu. Mức giảm lỗi trên toàn bộ 17 ca sai áo còn cần đối chứng riêng. [Kiểm tra ngưỡng SCHP](../phan_tich_mat_na_ao_cu_do_tin_cay.json)

## 2. Sai màu

![VAE, bước suy luận và ảnh cuối của hai ca lệch màu](02_sai_mau.jpg)

**Lệch màu lớn có thể xuất hiện khi chuyển từ áo mẫu sang người trong quá trình sinh.** W09 có round-trip áo mẫu qua VAE trên 63 áo. ΔE00 của phép đo màu tổng thể có trung vị **0,3115**, lớn nhất **1,3346**. Với B-0081, áo mẫu có L* **93,87** và ảnh giải mã trực tiếp từ latent áo thực sự đưa vào mô hình có L* **93,57**. Ở phía người, ảnh (x_0) được scheduler dự đoán và giải mã ở bước 15 đã xuống **71,57**, ảnh cuối **70,09**. Do đó, kiểm tra trên các ca này không ủng hộ giả thuyết VAE làm lệch phần lớn màu ngay lúc mã hóa áo mẫu. Sai lệch đã thấy trên phía người trong quá trình khử nhiễu. Phép thử chưa cô lập hoàn toàn đóng góp của UNet, scheduler và bộ giải mã trên ảnh đã mặc. [Số đo theo vùng](mau_theo_vung.csv) · [Mã theo dõi latent](../../../step6_catvton_nguyen_nhan.ipynb)

**Classifier-free guidance có ảnh hưởng, với hiệu ứng trái chiều theo ca.** Phép thử giữ guidance 2,5 và đặt về 0 phần latent nhiễu của áo ở nhánh vô điều kiện. B-0019 giảm ΔE00 **27,81 → 15,69**. B-0081 lại tăng **16,64 → 27,95**, kèm chi tiết kéo dài ở cổ áo. Trong tám ca chọn trước, ba giảm và năm tăng ΔE00. Các vùng đo giữ cố định giữa biến thể, nên thay đổi đường viền áo cũng có thể ảnh hưởng số đo. Bài DeCo-VTON giải thích một cơ chế thông tin áo đi vào nhánh vô điều kiện qua latent ghép. Công thức của bài được kiểm với quy trình huấn luyện riêng. Kết quả trên trọng số CatVTON gốc của nhóm chỉ hỗ trợ vai trò của cấu hình ở các ca đã thử. [Số đo CFG theo ca](tong_hop_do.json) · [DeCo-VTON](https://arxiv.org/html/2511.18775v2#S4.SS2)

**Phạm vi quyết định.** Giữ V3 làm đối chứng hậu xử lý và dùng trong nhóm lỗi màu mà dữ liệu ủng hộ. Trên 30 ca 0b V3 làm đổi ảnh, ΔE00 trung vị **33,25 → 4,06**. Trên cả 100 cặp, số TB/Y chỉ giảm **61 → 59**. Người dùng đã kiểm và đồng ý với 60 ảnh khác nhau trong lượt chấm mù AI. Vì vậy, báo cáo hiệu quả màu và chất lượng thử đồ tổng thể bằng hai kết quả riêng. Với áo sọc hoặc phối màu, đối chiếu màu từng vùng và mức giữ tương phản thay vì chọn phương pháp chỉ theo một ΔE toàn áo. [Kết quả 0b](../doi_chieu_plan/pha4_0b_tong_hop.json) · [Xác nhận người dùng](../../SO_THEO_DOI_DO_AN.md)

## 3. Mất chi tiết

![Đối chiếu vùng chữ in và sọc cùng các đầu ra trung gian](03_mat_chi_tiet.jpg)

**Thông tin chi tiết còn trong ảnh áo nhưng bị làm yếu khi vẽ lên người.** Ở B-0029, chữ in lớn và chữ nhỏ còn nhìn được khi giải mã latent áo. Nửa áo được dự đoán ở bước cuối vẫn thể hiện chữ. Ảnh thử mặc gốc giữ được chữ lớn nhưng làm chữ nhỏ kém rõ và thay đổi nét in. Khi giữ DDIM 50, ảnh và mask, chỉ đưa guidance từ 2,5 xuống 1,0, chữ in mờ đi rõ. ΔE00 toàn vùng áo lại giảm **11,15 → 7,16**. Ca này xác nhận chỉ số màu thấp hơn vẫn có thể đi cùng chi tiết tệ hơn. [Đo theo vùng của B-0029](mau_theo_vung.csv)

**Họa tiết có thể đúng vị trí đại thể nhưng mất tương phản.** B-0019 có chênh độ sáng (L^*_	ext{sọc sáng} - L^*_	ext{sọc tối}) khoảng **52,24** ở áo mẫu và **52,08** sau round-trip từ latent áo. Trên người, mức này còn **21,51** ở baseline, **37,25** khi đổi nhánh CFG và **1,60** tại guidance 1,0. Phép đo dùng các vùng sọc cố định đã đánh dấu. Kết quả chỉ ra sọc nhạt ngay trong quá trình sinh, dù đầu vào vẫn có hai dải sáng tối rõ. Chữ nhỏ bị sai nét và sọc bị nén tương phản là hai lỗi khác nhau. CatVTON ghép hai latent theo không gian và học truyền thông tin trong UNet. Mã suy luận không truyền một trường biến dạng áp đặt tương ứng từng điểm vật liệu, nên vẫn cần đánh giá hoa văn trên ảnh mặc bằng các vùng có thể so được. [Mã suy luận CatVTON](../../../CatVton/model/pipeline.py) · [Bài CatVTON](https://arxiv.org/abs/2407.15886)

**Phạm vi quyết định.** Với sọc vẫn hiện diện, thử khôi phục tương phản riêng ở các dải đã khớp đáng tin trên ảnh có sẵn. Chấm đủ sắc độ của cả hai dải, lượng chi tiết và lỗi mới ở nếp vải. Với logo biến dạng hoặc bị mất, trước tiên vẽ cặp điểm tương ứng trên các ca có nhãn kiểm tra. Chỉ thử chuyển chi tiết khi còn thấy đủ mốc và tránh chỗ tay/tóc che. Bộ khớp vùng cũ chỉ cho tín hiệu độ phủ, nên chưa dùng nó làm căn cứ khẳng định chi tiết đã cải thiện. [Kết quả mức phủ của thử nghiệm khớp vùng](../../vton_patch_correspondence/summary.json)

## 4. Sai độ dài

![Cùng người, cùng seed và hai cách đặt mask cho áo dài lẫn áo ngang eo](04_sai_do_dai.jpg)

**Mask ở hông là nguyên nhân đã được can thiệp và kiểm chứng rõ nhất.** H-L02 dùng người H-P02 ở seed 42. Mask gốc để lại vùng quần/cạp ngay bên dưới thân áo nguồn, blazer sinh ra dừng ngang eo. Cùng ảnh và cấu hình, mask nới thêm **20.331 pixel hiệu lực, tương ứng 317 ô latent**. Phần gấu qua hông và túi thấp được hình thành. Trên bốn blazer dài đã chọn, cả hai seed đều ưu tiên nhánh nới về độ dài, **8/8 lượt**, và TB/Y giảm **8/8 → 1/8**. Nhãn phom dài xác định từ ảnh sản phẩm. [Kết quả từng cặp](../benchmark_catalog_moi/kiem_chung_mask_hong_mau_moi/review_a2c4541b/ket_qua_theo_cap.csv)

**Nới mask sai đối tượng cho kết quả ngược.** Ảnh H-S02 seed 42 cùng người bị vẽ lại cạp quần. Trên nhóm áo ngang eo, 7/8 lượt bị kéo gấu quá mức. Đồng thời, ở W09, P-99 được chấm TB/Y vì chiều dài ở cấu hình gốc và lên G khi chỉ giảm guidance, cùng scheduler và mask. Vậy sai chiều dài có thể chịu ảnh hưởng của phạm vi mask hoặc cấu hình, tùy ca. LiveMirror cũng quan sát model gặp khó khi phân biệt áo dài phủ quần với áo ngắn hoặc váy. Số liệu của bài thuộc loại trang phục và điều kiện thử khác, nên dùng để đối chiếu cơ chế. [CSV W09](doi_chieu_cau_hinh_W09.csv) · [LiveMirror](https://arxiv.org/html/2611.30461v1#S4.SS2)

**Phạm vi quyết định.** Thử tích hợp nới hông khi ảnh mặc cùng sản phẩm hoặc thông tin sản phẩm xác định được áo dài qua hông. Ghi riêng gấu, tay áo và quần. Nếu thông tin đầu vào chưa xác nhận được độ dài, dùng mask gốc. Bằng chứng hiện có đủ để chọn nhánh thử có điều kiện và chưa chứng minh một cổng tự nhận biết áp dụng được cho mọi blazer.

## Đối chứng cấu hình và thứ tự sửa

W09 giữ DPM++ 20 bước, seed 42 và mask khi so C0′, C1, C3. Chỉ thay guidance 4,5 → 2,5 làm **5 ca được cứu, 8 ca xấu đi trên 56 cặp**. Chỉ thay 4,5 → 3,5 làm **4 ca được cứu, 6 ca xấu đi trên 55 cặp**. C0′ → C2 thay đồng thời scheduler, số bước và guidance, nên xem như một phép so cấu hình tổng thể. Đây là lý do giữ cấu hình gốc khi chọn đối chứng và chưa hạ guidance đồng loạt. [Notebook W09](../../../step1_phaA_gpu_sinh_anh_va_goi_cham_mu.ipynb) · [Đối chiếu theo cặp](doi_chieu_cau_hinh_W09.csv)

| Ưu tiên | Can thiệp không train | Bằng chứng cần bổ sung |
| --- | --- | --- |
| 1 | Kiểm tra ảnh tách bị mất cổ/thân và dùng ảnh gốc khi tách hỏng. Nới hông theo độ dài áo đích đã được xác nhận. | Với ảnh tách, rà trên các đầu vào chưa dùng chọn quy tắc. Với nới hông, kiểm đối chứng blazer ngang eo cùng loại. Tách phép đo chọn đúng cổng khỏi chất lượng ảnh sinh. |
| 2 | Giữ V3 trong phạm vi đã đo. Đối chiếu màu cục bộ cho áo phối màu hoặc có sọc trên ảnh đã lưu. | Dùng cùng vùng sáng/tối hoặc màu chính/phụ cho các phương án. Giữ độ tương phản, vùng ngoài áo và chấm độ tự nhiên. |
| 3 | Kiểm tra khớp chi tiết vùng logo/sọc trên ảnh đã sinh, rồi mới thử khôi phục chi tiết khi khớp đủ tin cậy. | Chấm chữ đúng, sọc không đứt và giữ nếp gấp. Có nhóm đối chứng vốn giữ chi tiết tốt để phát hiện thoái lui. |

Mốc đánh giá theo plan là ca TB/Y chuyển sang G/K và thống kê cả ca xấu đi. Metric vùng dùng để giải thích thay đổi. Khi mở phép thử mới, chốt ca, nhóm đối chứng và tiêu chí trước khi xem đầu ra. Số ca độc lập tính theo cặp người–áo. Lặp seed đo độ ổn định theo từng cặp. Các ca chưa có đối chứng tách biến tiếp tục ghi là chưa rõ nguyên nhân.

Phân tích này dùng lại output và mã nguồn hiện có. Các nguồn ngoài dùng để đối chiếu cơ chế, không thay nhãn cho ảnh của nhóm. [Script dựng lại hình và bảng](../../../scripts/analyze_catvton_four_failures.py)
