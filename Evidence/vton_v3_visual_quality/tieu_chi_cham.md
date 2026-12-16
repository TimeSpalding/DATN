# Rà soát chất lượng toàn ảnh thử đồ

Rà cả 100 cặp của benchmark VITON-HD unpaired đã lưu. Khi CatVTON thô và V3 giống nhau, chấm một ảnh chung. Khi khác, trình bày theo A/B với thứ tự xáo trước. Mỗi ảnh so với người đầu vào và áo mẫu. Một lượt chấm AI trực quan.

- Đạt: không thấy lỗi rõ ở màu áo, kiểu áo, các chi tiết chủ đạo và vùng người/trang phục ngoài áo ở kích thước xem.
- Lỗi nhẹ: lệch nhẹ hoặc một chi tiết nhỏ kém nét. Ảnh vẫn dùng được để hình dung trang phục.
- Lỗi nặng: lệch tông rõ, sai kiểu cổ/tay/lớp áo, mất hoặc đổi họa tiết chủ đạo, hoặc có vùng da/tóc/quần bị thay đổi rõ. Chỉ một lỗi nặng là đủ để xếp loại này.

Mã lỗi gồm M (màu), F (form/cổ/tay/lớp áo), D (logo/sọc/họa tiết/chi tiết), P (da/tóc/tay/quần hoặc vùng ngoài áo), A (artefact bề mặt hoặc biên gắt). Có thể gán nhiều mã cho một ảnh. Nhãn phản ánh ảnh nhìn thấy, không xác định nguyên nhân kỹ thuật.
