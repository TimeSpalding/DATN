# Benchmark V3 với hai đối chứng Lab

Benchmark dùng 100 cặp VITON-HD unpaired đã khóa. Ảnh CatVTON thô và mask được tái sử dụng từ benchmark DDIM 50 bước, seed 42 và guidance 2,5. Cả ba phương án chỉnh màu dùng chung ảnh đầu vào, vùng chỉnh, quy tắc đổi Lab về sRGB và ngưỡng kích hoạt ΔE00 ≥ 20. Lab trung vị dịch ba kênh Lab theo chênh lệch trung vị. Lab mean/std khớp trung bình và độ lệch chuẩn theo kênh, với hệ số co giãn giới hạn trong khoảng 0,6–1,6. V3 áp công thức hiện có trên cùng các mask đã lưu. Phép đo chạy trên CPU.

## Kết quả trên 11 cặp qua ngưỡng chung

| Phương án | ΔE00 màu trung vị so với áo catalog ↓ | Tỷ lệ pixel L* ≥ 99, trung vị | Biên độ chi tiết L* so với ảnh thô, trung vị |
|---|---:|---:|---:|
| CatVTON thô | 34,68 | 0% | 1,00 |
| Lab trung vị | 3,34 | 6,15% | 0,88 |
| Lab mean/std | 9,13 | 6,19% | 0,68 |
| V3 | 3,25 | 0% | 0,72 |

ΔE00 dùng màu áo catalog làm tham chiếu. Biên độ chi tiết L* đo thay đổi mức biến thiên sáng tối cục bộ so với ảnh CatVTON thô. Giá trị 1,00 thể hiện biên độ tương đương ảnh thô. Chỉ số này cũng phản ánh nhiễu có trong ảnh thô. Cả ba phương án đổi 0 pixel ngoài mask đã cấp.

Mức chênh ΔE00 trung vị theo từng cặp giữa V3 và Lab trung vị là +0,001. Khoảng bootstrap 95% là [−0,09; +0,63]. Trên toàn bộ 100 cặp, ΔE00 trung vị là 3,79 với ảnh CatVTON thô và 3,40 với cả V3 lẫn Lab trung vị. Có 89 cặp dưới ngưỡng và được giữ nguyên ở cả ba phương án chỉnh màu.

## Chấm mù V3 với Lab trung vị

Một lượt chấm AI đánh giá cả 11 cặp đã qua ngưỡng, với vị trí A/B được xáo trước khi chấm. Phiếu được lưu trước khi mở khóa. Về mức sát màu áo mẫu, V3 được chọn 7 lần, Lab trung vị 2 lần và hòa 2 lần. Về nếp vải tự nhiên, V3 được chọn 8 lần và hòa 3 lần.

Ví dụ M-09 cho thấy sự đánh đổi. Lab trung vị cho màu trắng nhìn gần áo mẫu hơn nhưng làm mất gần như toàn bộ chi tiết thân áo do vùng sáng quá mạnh. V3 còn lệch tông nhẹ và giữ được một phần chi tiết. Ở M-05, V3 giữ ren vùng eo nhìn rõ hơn dù ΔE00 màu trung vị cao hơn Lab.

Kết luận phù hợp cho báo cáo là V3 và Lab trung vị cho kết quả gần nhau trên chỉ số ΔE00. V3 giảm tỷ lệ pixel gần trắng tuyệt đối và được ưu tiên hơn về nếp vải trong lượt chấm mù này. So sánh dùng ảnh unpaired từ một benchmark hồi cứu và một lượt chấm AI.

## Tái lập

```powershell
python scripts/benchmark_vton_v3_color.py --archive "results  step6_benchmark.zip" --output Evidence/vton_v3_control_benchmark
```

Kết quả số lưu trong [summary.json](summary.json) và [per_pair.csv](per_pair.csv). Bộ ảnh chấm nằm trong [cham_mu_v3_lab.zip](cham_mu_v3_lab.zip), phiếu trong [phieu_cham_ai.csv](phieu_cham_ai.csv) và kết quả mở khóa trong [ket_qua_cham_ai.json](ket_qua_cham_ai.json).
