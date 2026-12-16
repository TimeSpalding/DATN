# Kiểm tra tổ hợp thuộc tính trên FashionIQ

Nguồn ảnh là [FashionIQ](https://github.com/XiaoxiaoGuo/fashion-iq), qua [bản sao validation](https://huggingface.co/datasets/royokong/fashioniq_val). Lấy ảnh tham chiếu và ảnh đích từ 40 dòng đầu mỗi nhóm Shirt và Toptee. Giữ 57 ảnh nhìn rõ màu chính và độ dài tay. Hai bảng ảnh kèm theo cho phép rà lại nhãn. Các truy vấn do nhóm thử nghiệm đặt bằng tiếng Việt, dùng các mẫu câu lặp trên 24 ảnh tham chiếu riêng.

Cả hai phương án nhận chung tập ứng viên, nhãn rà bằng mắt và điểm tương đồng từ ảnh thu nhỏ xám. Phần so sánh gọi trực tiếp bộ phân tích và hàm xếp hạng trong mã nguồn. Phương án đối chứng trộn riêng các giá trị màu và tay áo. Phương án còn lại giữ cặp thuộc tính của từng vế.

```powershell
$env:PYTHONPATH = "backend-ai"
python benchmarks/composed_search/fashioniq_constraints.py --labels Evidence/fashioniq_constraints/labels.csv --photos Evidence/fashioniq_constraints/images --queries Evidence/fashioniq_constraints/queries.json --output Evidence/fashioniq_constraints/results.json
```

Phép đo kiểm tra tầng xử lý điều kiện với nhãn có sẵn. Các chỉ số chưa bao gồm lỗi gán nhãn tự động, chất lượng truy xuất FashionCLIP hoặc độ trễ API. Số lượt ảnh trả về trong top 5 được lưu để đối chiếu tỷ lệ ghép sai.
