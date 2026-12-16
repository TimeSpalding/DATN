# Kiểm chứng nới mask theo phom trên tập con 0b

Run `7a8b0f9ff397` trên hai Tesla T4. Sáu cặp gồm bốn blazer phom dài, một blazer crop và một ca phối lớp chưa rõ phom. Hai seed 42 và 137 cho mỗi cặp. Đã đối chiếu manifest với input gốc, băm pixel RGB của 24 ảnh, kiểm ảnh A/B khớp archive và xác nhận hai nhánh chạy chung mã V3. Một lượt chấm AI trên 12 bảng A/B trước khi mở khóa. Chiều dài thân áo vẫn có thể nhận ra qua ảnh. Đây là tập con chọn theo phom, từng dùng cho nghiên cứu 0b, chưa có kiểm chứng độc lập bằng người chấm thứ hai.

## Kết quả theo tiêu chí đã khóa

| Chỉ số | Kết quả |
| --- | --- |
| Blazer dài có gấu hợp phom hơn ở cả hai seed | **2/4 cặp**, dưới mốc 3/4. Hai cặp đạt là T-001 và T-011. |
| Ưu tiên gấu nới theo lượt của nhóm dài | **5/8**, còn 3 lượt không đủ căn cứ so gấu vì áo sinh sai kiểu. |
| TB/Y nhóm dài | **8/8 → 8/8**. |
| TB/Y của quy tắc chỉ nới nhóm dài, qua toàn bộ sáu cặp | **12/12 → 12/12** lượt. Cứu 0, xấu đi qua ngưỡng TB/Y 0. |
| Tác dụng phụ ở nhóm dài | T-001 seed 137 có gấu trông bị cắt ngang. Điểm TB giữ nguyên. |
| Đối chứng bật nhầm | Với blazer crop T-052, baseline đã quá dài, nới hông kéo vạt xuống đùi ở cả hai seed. T-075 chưa rõ phom nên giữ nguyên theo quy tắc. |

T-001 và T-011 cho thấy mask mở thêm vùng cần thiết để sinh gấu. Vải cũ ở cổ tay hoặc sọc trắng bị mất vẫn khiến ảnh ở mức TB. T-018 sinh áo tròng đầu ở cả hai nhánh và hai seed. T-099 có lượt thân dài hơn nhưng blazer đen vẫn sai màu và sai chi tiết, lượt còn lại sinh áo ngắn tay. Cả hai nhánh của T-099 đều có V3 báo `unchanged`. Phép thử cô lập việc nới mask và chưa phân định được lỗi sai kiểu thuộc đầu vào, cấu hình hay giới hạn mô hình.

**Kết luận.** Lượt này chưa đạt điều kiện đưa quy tắc nới hông vào bản demo mặc định. Giữ kết quả như bằng chứng rằng mở mask có thể cải thiện riêng độ phủ của gấu, kèm các ca cho thấy độ phủ tăng mà điểm thử đồ chung giữ nguyên. Báo số liệu này riêng với pilot phát triển 8 → 1/8 và benchmark màu 35 → 34/100.

[Ảnh đối chiếu](doi_chieu.jpg) · [Phiếu chấm AI A/B](phieu_cham_mu_ai.csv) · [So sánh A/B](so_sanh_mu_ai.csv) · [Bảng mở khóa theo cặp và seed](ket_qua_theo_cap_seed.csv) · [Tổng hợp](tong_hop.json)
