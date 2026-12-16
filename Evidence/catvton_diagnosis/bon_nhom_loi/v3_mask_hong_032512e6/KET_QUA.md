# V3 và nới mask hông trên 8 cặp từ pilot

Đối chiếu đủ 32 ảnh trong gói chấm mù với gói kết quả và đối chiếu hash ảnh CatVTON gốc với audit đã lưu. Một lượt chấm AI ghi điểm từng ảnh và lựa chọn theo cặp trước khi mở khóa. Có 8 cặp người–áo, mỗi cặp hai seed. Cùng mã V3 chạy trên cả hai nhánh mask. Chính sách theo phom dùng nhãn có sẵn và chọn một trong hai ảnh cho từng cặp–seed.

| Nhóm | V3 + mask mặc định | V3 + nới mọi mask | V3 + nới theo nhãn phom |
| --- | ---: | ---: | ---: |
| 4 blazer dài, 8 lượt TB/Y | 8 | 1 | 1 |
| 4 áo ngang eo, 8 lượt TB/Y | 3 | 6 | 3 |
| Tổng 16 lượt TB/Y | 11 | 7 | 4 |

So với mask mặc định, nới theo nhãn phom cứu 7 lượt và không làm xấu thêm lượt nào tại ngưỡng TB/Y. Nới đồng loạt cũng cứu 7 lượt nhưng làm xấu thêm 3 lượt áo ngắn. Trên blazer dài, gấu của nhánh nới tốt hơn ở cả hai seed của cả 4 cặp. H-L01 seed 42 vẫn TB vì tay áo bị rút lên, dù gấu và túi tốt hơn. Trên 8 lượt ngắn, nới mask làm 5 lượt có gấu quá dài. Có 2 lượt chưa đủ căn cứ xác định gấu mong muốn từ ảnh phẳng và 1 lượt gấu vẫn hợp phom nhưng cạp và túi quần bị vẽ lại. [Điểm sau mở khóa](ket_qua_theo_cap.csv) · [H-L02 lấy lại gấu](H-L02_doi_chieu.jpg) · [H-S02 lỗi quần](H-S02_anh_huong_quan.jpg)

**Lỗi màu riêng ở H-S03.** Cả hai nhánh mask dùng V3 đều biến áo cam thành nâu xám. Ảnh CatVTON gốc vẫn giữ thân áo cam. Tái dựng mask lấy màu áo mẫu cho thấy vùng được chọn bao phủ khoảng 82,4% toàn ảnh, với pixel cam chiếm khoảng 40,2% mask theo một ngưỡng RGB mô tả. Màu Lab trung vị của mask gần trung tính, với a* = 0 và b* ≈ 5,1. So với vùng cam trong ảnh mẫu, a* ≈ 51,5 và b* ≈ 45,5. Cổng ΔE00 của V3 nhận các giá trị 26,9–27,9 ở bốn ảnh, vượt ngưỡng 20, nên màu tham chiếu lẫn nền kích hoạt chỉnh sai. Đây là lỗi phía mask lấy màu **ảnh áo mẫu** trong hậu xử lý, tách biệt với mask nới trên ảnh người. [Ảnh trước/sau V3](H-S03_mau_truoc_sau_v3.jpg) · [Thống kê mask màu](H-S03_mask_ao_mau.json)

V3 thực sự đổi ảnh ở 5/32 đầu ra. Cả 32 lượt lấy được vùng áo từ SCHP. Hậu xử lý trung vị 1,104 giây/ảnh trên Tesla T4. Đây là pilot phát triển, dùng nhãn phom ước lượng từ ảnh áo chụp riêng và do một lượt chấm AI thực hiện. Bốn áo ngắn thuộc các kiểu đối chứng khác blazer. Kết quả quan sát được gắn với các cặp này. [Audit và provenance](tong_hop.json)
