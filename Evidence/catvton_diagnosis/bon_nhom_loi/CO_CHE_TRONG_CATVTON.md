# Cơ chế tạo lỗi trong CatVTON

Đối với mỗi ca, phân biệt tín hiệu bị mất trước khi mô hình chạy, tín hiệu còn trong latent áo nhưng suy giảm khi vẽ lên người, và lỗi xuất hiện sau khi áp V3. Dữ liệu dùng là ảnh, mask và log thật đã lưu. Tên biến dưới đây bám theo mã suy luận. Kết luận về từng lớp attention hoặc dữ liệu huấn luyện cần đối chứng riêng.

## Một lượt suy luận truyền thông tin qua đâu

```mermaid
flowchart LR
    P["Ảnh người P"] --> A["AutoMasker<br/>SCHP ATR/LIP và DensePose"]
    A --> M["Mask nhị phân M"]
    P --> PM["Ảnh người sau che Pₘ"]
    M --> PM
    M --> ML["Mask thu xuống lưới latent"]
    G["Ảnh áo đích G đã chuẩn hóa"] --> GE["VAE encode áo"]
    PM --> PE["VAE encode người"]
    GE --> U["UNet dự đoán nhiễu<br/>cả nửa người và nửa áo"]
    PE --> U
    ML --> U
    U --> S["CFG + DDIM cập nhật latent nhiễu"]
    S --> U
    S --> V["Giữ nửa người và VAE decode"]
    V --> O["Ảnh CatVTON gốc"]
    O --> W["Chỉnh màu V3 nếu bật"]
```

**Mask đi vào model bằng hai đường.** CatVTON chuẩn hóa pixel ảnh người về $[-1,1]$, nhị phân hóa mask ở ngưỡng 0,5 rồi tính $P_m=P(1-M)$. $M=1$ thay pixel nguồn bằng 0 ở thang chuẩn hóa, nhìn thành xám trung tính nếu đổi ngược về RGB. $M=0$ giữ pixel đó trong ảnh đưa vào VAE. Song song, mask được thu xuống lưới latent bằng nearest và đi thẳng vào UNet như một kênh điều kiện. Vì vậy khi thay mask, ta đổi cả **thông tin nguồn còn nhìn thấy** lẫn **tín hiệu vùng cần vẽ**. [Chuẩn hóa và nhị phân hóa](../../../CatVton/utils.py#L190) · [Hai đường mask](../../../CatVton/model/pipeline.py#L126)

**Ghép người và áo theo chiều cao.** Ở khung $768\times1024$, VAE mã hóa từng ảnh thành $4\times128\times96$. Gọi $p=E(P_m)$, $g=E(G)$, $m$ là mask latent và $\oplus$ là ghép theo chiều cao. Đầu vào UNet có dạng $9\times256\times96$ cho mỗi nhánh CFG.

$$
X_t = [\,z^p_t \oplus z^g_t,\quad m\oplus 0,\quad p\oplus g\,].
$$

Ba khối gồm **4 kênh latent nhiễu đang được cập nhật**, **1 kênh mask**, **4 kênh latent điều kiện**. $g$ là latent áo sạch được giữ làm điều kiện qua các bước. $z^g_t$ là nửa áo của trạng thái nhiễu, được scheduler cập nhật cùng nửa người. Giá trị 0 ở nửa áo của kênh mask không đóng băng nửa áo của trạng thái nhiễu. Cuối vòng lặp, pipeline chỉ giữ nửa người và VAE giải mã nửa đó. Mã suy luận không có hàm warp trực tiếp ánh xạ từng điểm của áo phẳng lên cơ thể. [Ghép latent, dự đoán và giải mã](../../../CatVton/model/pipeline.py#L138) · [Bài CatVTON](https://arxiv.org/html/2407.15886v2)

## 1. Sai áo · Mất tín hiệu áo mới hoặc giữ nhầm tín hiệu áo cũ

### B-0038 · Áo mới mất cổ ngay trước VAE

Trong luồng tách ảnh áo của thí nghiệm, SCHP LIP gán một lớp cho mỗi pixel. Mã chỉ giữ lớp 5 và 7, tương ứng áo thân trên và áo khoác, rồi lấy thành phần liên thông lớn nhất. Các pixel khác bị thay bằng nền trắng trước khi crop và pad. Với B-0038, **82,6% vùng giữa thân trên đang xét bị gán lớp Dress**. Lớp này bị loại bởi quy tắc, nên cổ cao và phần vải phía trên biến thành khoảng trắng ngay trong $G$. Đến lúc UNet đọc $g$, đường viền và chất liệu ở vùng cổ đã thiếu. Ảnh dùng áo nguyên bản vẫn ra cổ cao. Cùng người, mask và seed, ảnh dùng bản tách thành cổ khoét và lộ mảng trắng. Ta xác định được sai lệch bắt đầu tại **đường tiền xử lý ảnh áo**. Phép thử thay cả bản cắt đã chuẩn hóa, nên chưa tách được ảnh hưởng riêng của vùng pixel mất và thay đổi tỷ lệ khung khi crop. [Mã tách ảnh](../../../scripts/prepare_catvton_diagnosis.py#L122) · [Kết quả phân đoạn](../pilot_01569ea612_input_guard_replay.json) · [Ảnh B-0038](01_sai_ao.jpg)

### T-074 · Áo cũ còn lọt vào latent người

AutoMasker của CatVTON chạy trên **ảnh người nguồn**, dùng vùng cơ thể từ DensePose và lớp quần áo, tóc, tay, quần từ SCHP để hợp vùng vẽ và vùng cần giữ. Viền vải sát biên các lớp này có thể nằm ngoài mask. Dựng lại $P_m$ của T-074 cho thấy trong **4.157 pixel ren được đánh dấu**, mask gốc chỉ che **1.306**, để **2.851 pixel ren** vẫn nhìn thấy ngay phía trên quần. VAE mã hóa cả phần ren còn lộ vào $p$. Ở kênh mask, các vị trí nằm ngoài vùng đã che được báo là vùng nguồn cần giữ. Khi tạo áo mới, UNet do đó vẫn nhận dẫn chứng cho đường ren cũ. Thêm đúng vùng sót làm **41 ô mask latent** đổi trạng thái và đưa số pixel ren còn nhìn thấy trong vùng đánh dấu về **0**. Hình đầu ra giảm ren rõ ở seed 42 và giảm nhẹ ở seed 137. Đối chứng xác nhận ảnh hưởng của vùng mask. Hai tác động qua $p$ và $m$ cùng xảy ra trong lần thử này. [Vùng bảo vệ của AutoMasker](../../../CatVton/model/cloth_masker.py#L205) · [Ảnh trước VAE](05_dieu_kien_nguoi_truoc_vae.jpg) · [Hai seed trước và sau](../mat_na_tham_chieu_ao_cu/review_1b77664b422c/doi_chieu_truoc_sau.jpg)

T-068 là phản ví dụ với cách quy mọi lỗi sót áo cho mask che thiếu. Baseline đã che **88,59% vùng cổ ren được đánh dấu** mà seed 42 vẫn sinh hình cổ giống mẫu cũ. Cần tách ảnh hưởng của phần biên còn lộ khỏi việc suy ra lại hình cổ từ tư thế, tóc và phần thân lân cận. [Ảnh và số đo T-068](../mat_na_tham_chieu_ao_cu/audit.json)

## 2. Sai màu · Lệch rõ ở phía người trong quá trình khử nhiễu

### B-0081 · Màu trắng còn trên latent áo, đã xám trên nửa người ở lượt 15

| Điểm quan sát | L* vùng áo |
| --- | ---: |
| Áo mẫu đã chuẩn hóa | 93,87 |
| Giải mã đúng latent áo đã truyền vào UNet | 93,57 |
| Nửa người từ dự đoán ảnh sạch ở lượt DDIM thứ 15 | 71,57 |
| Nửa người từ dự đoán ảnh sạch ở lượt thứ 30 | 69,75 |
| Ảnh người cuối | 70,09 |

Notebook bắt đúng lần VAE mã hóa áo thật sự dùng trong pipeline, rồi giải mã latent đó bằng cùng VAE. Lệch sáng ở bước này chỉ khoảng **0,30 L\***. Ảnh nửa người đã xám tại mốc quan sát đầu tiên. Ở đây “lượt 15” là lần gọi scheduler thứ 15 trong 50 lượt. Hình trung gian được giải mã từ $\widehat x_0$, dự đoán latent sạch ở lượt đó, nên dữ liệu xác nhận sai lệch **đã thấy ở mốc 15**, chưa xác định lần cập nhật đầu tiên gây lỗi. Đối chiếu W09 trên 63 áo cho ΔE00 trung vị **0,31** khi chỉ chạy VAE round-trip trên áo mẫu. Các phép đo định vị sự lệch màu lớn sau đường mã hóa áo đầu vào. Chúng vẫn để mở vai trò của VAE khi giải mã latent **người** do UNet và scheduler tạo ra. [Mã chụp dự đoán sạch](../../../step6_catvton_nguyen_nhan.ipynb#L215) · [Số đo theo vùng](mau_theo_vung.csv) · [Ảnh sai màu](02_sai_mau.jpg)

### Bằng chứng về một cơ chế trong CFG

CatVTON chạy UNet hai lần khi guidance $s>1$. Nhánh có điều kiện thấy $p\oplus g$. Nhánh vô điều kiện xóa $g$ khỏi **4 kênh điều kiện**, nhưng **4 kênh nhiễu** vẫn chứa $z^g_t$ ở cả hai nhánh. Tại khởi tạo, $z^g_t$ là nhiễu. Sau các lượt cập nhật dùng dự đoán có điều kiện, nó có thể mang thông tin về áo. Mã tính $\epsilon_{\mathrm{CFG}}=\epsilon_u+s(\epsilon_c-\epsilon_u)$. Nếu hai nhánh đều đáp ứng với một đặc trưng áo, phần chung bị triệt tiêu trong hiệu $\epsilon_c-\epsilon_u$. Guidance tăng trọng số phần **chênh hai dự đoán**, nên không bảo đảm tăng độ trung thành với màu áo mẫu. Đây là cơ chế mà DeCo-VTON phân tích ở kiến trúc ghép theo không gian. [Mã CFG](../../../CatVton/model/pipeline.py#L152) · [Phân tích nhánh vô điều kiện của DeCo-VTON](https://arxiv.org/html/2511.18775v2#S4.SS2)

Đối chứng của nhóm giữ $s=2,5$ và chỉ đặt nửa áo của **4 kênh latent nhiễu** bằng 0 tại đầu vào UNet của nhánh vô điều kiện. Scheduler vẫn cập nhật latent đầy đủ. B-0019 giảm ΔE00 **27,81 → 15,69**, còn B-0081 tăng **16,64 → 27,95**. Đổi đúng nhóm kênh này đã đủ làm sai lệch đổi rõ ở các ca cụ thể. Đặt 0 cũng có thể đưa nhánh vô điều kiện ra ngoài phân bố mà trọng số CatVTON gốc từng thấy. Vì thế, đối chứng cho biết **CFG có ảnh hưởng**, chưa định lượng được sai lệch do tín hiệu áo trong nhánh vô điều kiện so với các phần khác của UNet, điều kiện ánh sáng, scheduler và VAE decoder. [Mã can thiệp bốn kênh](../../../step6_catvton_nguyen_nhan.ipynb#L255) · [Biến thiên từng ca](tong_hop_do.json)

## 3. Mất chi tiết · Tái tạo áo mẫu và chuyển chi tiết lên người là hai thao tác khác nhau

VAE dùng lưới thưa hơn ảnh RGB. Với chi tiết nhỏ, cần kiểm sau resize và sau VAE để biết nét còn tồn tại trước khi quy lỗi cho UNet. Trong các ca đã quan sát, chữ và sọc còn rõ ở nửa áo đã giải mã. UNet vẫn phải suy ra phần áo phẳng tương ứng với vị trí nào trên thân người đang xoay, gập hoặc bị tay che. Self-attention tổng hợp đặc trưng bằng trọng số dạng $\operatorname{softmax}(QK^\top/\sqrt d)V$. Với dải sọc lặp hoặc chữ nhỏ, nhầm tương ứng hoặc trộn đặc trưng từ nhiều vị trí có thể giữ bố cục tổng thể nhưng làm mất nét, sai ký tự hoặc nhạt sọc. Đây là cơ chế có thể giải thích đầu ra. Chưa có đối chứng ở từng lớp attention để chứng minh lớp nào trực tiếp làm mất nét. [Thiết lập attention](../../../CatVton/model/utils.py#L7) · [Cách UNet nhận hai nửa](../../../CatVton/model/pipeline.py#L163)

**B-0029 tách được mất chữ ở phía người.** Chữ GANT và vòng chữ phía trên còn nhìn được trong ảnh giải mã $g$. Cả hai cũng còn trong nửa áo của dự đoán sạch tại lượt 50. Kết quả dùng **nửa người**, nơi chữ lớn còn tương đối rõ nhưng chữ nhỏ biến dạng. Khi đưa guidance 2,5 xuống 1,0, vòng chữ nhạt rõ dù ΔE00 toàn vùng giảm **11,15 → 7,16**. Ở $s=1$, mã bỏ nhánh vô điều kiện. Đối chiếu này xác nhận cách suy luận ảnh hưởng đến chi tiết và cho thấy không thể dùng một mình điểm màu làm thước đo giữ chữ. [Ảnh phóng to chữ](03_mat_chi_tiet.jpg) · [Điều kiện bật CFG](../../../CatVton/model/pipeline.py#L152)

**B-0019 tách được mất tương phản dù sọc vẫn tồn tại.** Chênh L* giữa hai dải sáng/tối là **52,24** trên ảnh áo chuẩn hóa, **52,08** khi giải mã latent áo sạch và **21,51** trên áo sinh. Dải tối bị kéo sáng, dải sáng lại tối hơn mẫu. Thay nhánh CFG làm chênh lệch lên **37,25**. Đây là suy giảm tín hiệu sọc khi sinh ảnh người. Với sọc còn cấu trúc, có cơ sở thử phục hồi tương phản theo dải. Với ký tự đã bị vẽ sai, phải kiểm tương ứng trước khi chuyển chi tiết, vì tăng độ nét có thể chỉ làm nét thêm ký tự sai. [Số đo dải sọc](mau_theo_vung.csv) · [Ảnh mất chi tiết](03_mat_chi_tiet.jpg)

## 4. Sai độ dài · Mask lấy theo áo đang mặc, chiều dài cần lấy theo áo đích

AutoMasker nhận ảnh người và loại mask như `upper`. Nó chưa nhìn ảnh áo đích ở thời điểm tạo mask. Với `upper`, mã chọn thân và tay, đồng thời cố bảo vệ quần, váy và chân. Các lớp bảo vệ được hợp với vùng nhận diện DensePose rồi qua hull, làm trơn, đặt ngưỡng và giãn biên. Ở H-P02, mặt nạ gốc để **cạp và phần trên quần jeans** còn rõ trong $P_m$. Khi áp áo đích dài H-L02, thông tin áo mới từ $g$ cho thấy gấu cần xuống thấp, nhưng ở vùng đó $p$ còn thông tin quần và mask yêu cầu giữ ảnh nguồn. Ảnh sinh dừng gấu gần cạp và đẩy túi sát gấu. [Các lớp cần giữ cho upper](../../../CatVton/model/cloth_masker.py#L52) · [Phép hợp mask](../../../CatVton/model/cloth_masker.py#L219)

Đối chứng cùng người và seed cho thấy nới mặt nạ thêm **20.331 pixel hiệu lực**, gồm **19.901 pixel thuộc vùng quần/váy nguồn đã lưu** và làm đổi **317 ô mask latent**. Cạp quần gốc biến mất trong ảnh trước VAE. Với blazer dài H-L02, vùng vừa mở được dùng để dựng gấu và túi thấp. Với áo ngang eo H-S02, cạp quần gốc vẫn bị xóa, nên UNet vẽ lại cạp khác. Tác dụng của mask đi qua cả kênh $m$ và ảnh $P_m$, và phụ thuộc chiều dài áo cần sinh. Các lượt DDIM của baseline cũng không chép lại RGB gốc ở ngoài mask sau mỗi bước. Mask định hướng mạnh hình dạng và phạm vi vẽ, không phải giới hạn pixel cứng ở đầu ra. [Ảnh hai đường điều kiện trước VAE](05_dieu_kien_nguoi_truoc_vae.jpg) · [Ảnh áo dài và đối chứng](04_sai_do_dai.jpg) · [Cập nhật latent và giải mã](../../../CatVton/model/pipeline.py#L179)

## Những đối chứng cần có nếu muốn chỉ sâu hơn một bước

| Câu hỏi | Phép thử tách biến |
| --- | --- |
| T-074 giảm ren do che mất tín hiệu người hay do đổi kênh mask? | Giữ noise và áo, thay độc lập $P_m$ trước VAE và kênh $m$ của UNet. Ghép bốn điều kiện để đọc tác động của từng đường và tương tác. |
| B-0081 xám do latent người hay do giải mã latent người? | Trên cặp paired có ảnh người thật mặc đúng áo, chạy VAE round-trip ảnh thật với cùng vùng đo. So ảnh thật, ảnh decode round-trip và các mốc $\widehat x_0$. Việc này kiểm được khả năng VAE tái tạo độ sáng trên ảnh mặc thực, chưa tự thiết lập ranh giới nhân quả cho toàn bộ quá trình denoising. |
| Chữ/hoa văn mất ở resize, VAE hay bước chuyển sang người? | Với từng logo nhỏ, lưu cùng vùng trước resize, ngay sau resize, sau VAE áo và ở các mốc mặc. Chỉ thay một tham số khi so chữ và sọc. So độ đọc được của chữ cùng tương phản trong vùng thay vì chỉ chấm màu trung vị. |
| Nới hông có thể bật đúng khi dùng trên hệ thống? | Chọn theo ảnh mặc hoặc thông tin chiều dài của sản phẩm, rồi đối chứng blazer dài và blazer ngang eo. Chấm giữ gấu, quần và tay riêng trước khi dùng tỷ lệ TB/Y tổng. |

Các nguyên nhân trên có phạm vi là các ca và biến thể đã đối chứng. Không suy tỷ lệ nguyên nhân của toàn bộ 41 ca từ những ví dụ chọn để điều tra. [Báo cáo bốn lỗi](BAO_CAO_CHAN_DOAN.md) · [Bảng 41 ca](../doi_chieu_plan/pha1_41_ca_loi.csv)
