# Hướng dẫn cấu hình GitHub Secrets và triển khai tự động lên AWS

Tài liệu này tóm tắt các bước cấu hình thủ công trên GitHub và AWS để kích hoạt quy trình CI/CD trong tệp `.github/workflows/docker-build.yml` (tham khảo chi tiết kỹ thuật tại `.github/CICD_SETUP.md`).

## 1. Nguyên tắc an toàn hạ tầng hiện tại

- Máy chủ EC2 `i-0e32edd033a8e4f4c` tại vùng `ap-southeast-1` (IP `54.254.216.166`, loại `t3.large`, ổ đĩa `vol-08fea3e826e4bf342` 40 GB) đang ở trạng thái dừng (`stopped`) từ ngày 02/12/2026 để tiết kiệm chi phí.
- Trong tệp `.github/workflows/docker-build.yml`, job `deploy-aws-ec2` được khóa sau điều kiện `if: vars.AWS_DEPLOY_ENABLED == 'true'`. Khi biến này chưa được bật, các lượt đẩy mã nguồn hoặc mở pull request chỉ chạy kiểm thử (`ci-verify`) và không tác động đến máy chủ EC2.

## 2. Danh sách GitHub Variables cần khai báo

Khai báo trong mục `Settings` -> `Secrets and variables` -> `Actions` -> `Variables`:

| Tên biến | Bắt buộc | Giá trị đề xuất | Ý nghĩa |
|---|---|---|---|
| `AWS_REGION` | Khuyến nghị | `ap-southeast-1` | Vùng AWS chứa Amazon ECR và EC2 |
| `ECR_REGISTRY` | Khuyến nghị | `<ACCOUNT_ID>.dkr.ecr.ap-southeast-1.amazonaws.com` | Địa chỉ registry Amazon ECR |
| `AWS_DEPLOY_ENABLED` | Bắt buộc khi deploy | `false` (giữ `false` khi EC2 đang dừng, chỉ bật `true` khi cần deploy) | Công tắc cho phép chạy job `deploy-aws-ec2` |
| `EC2_APP_DIR` | Tùy chọn | `/opt/visual-search` | Thư mục chứa `docker-compose.yml` và `.env` trên EC2 |

## 3. Danh sách GitHub Secrets cần khai báo

Khai báo trong mục `Settings` -> `Secrets and variables` -> `Actions` -> `Secrets`:

| Tên secret | Bắt buộc | Nội dung |
|---|---|---|
| `AWS_ACCESS_KEY_ID` | Có (để đẩy ECR / chạy SSM) | Access key của IAM user dùng cho GitHub Actions |
| `AWS_SECRET_ACCESS_KEY` | Có (để đẩy ECR / chạy SSM) | Secret key của IAM user dùng cho GitHub Actions |
| `AWS_REGION` | Tùy chọn | Dùng thay thế nếu chưa khai báo biến `AWS_REGION` |
| `AWS_EC2_INSTANCE_ID` | Có (nếu dùng AWS SSM) | Mã instance EC2 mục tiêu (`i-0e32edd033a8e4f4c`) |
| `EC2_HOST` | Có (nếu dùng SSH fallback) | Địa chỉ IP hoặc tên miền của máy chủ EC2 |
| `EC2_USER` | Tùy chọn (SSH fallback) | Tên người dùng SSH (mặc định `ubuntu`) |
| `EC2_SSH_KEY` | Có (nếu dùng SSH fallback) | Nội dung private key PEM dùng để đăng nhập SSH |

## 4. Trình tự kích hoạt khi sẵn sàng triển khai thực tế

1. Khởi động lại máy chủ EC2 khi cần demo trên đám mây bằng lệnh:
   ```bash
   aws ec2 start-instances --instance-ids i-0e32edd033a8e4f4c --region ap-southeast-1
   ```
2. Tạo 3 repository trên Amazon ECR (`visual-search/backend-ai`, `visual-search/backend-java`, `visual-search/frontend`) và gán IAM policy tối thiểu theo hướng dẫn trong `.github/CICD_SETUP.md`.
3. Trên EC2, chuẩn bị thư mục `/opt/visual-search` cùng tệp `docker-compose.yml` và `.env` với các giá trị bí mật mạnh (không dùng giá trị mẫu `change-this-*` hay `your-*` để vượt qua `SecurityConfigValidator`).
4. Khai báo đầy đủ GitHub Secrets/Variables ở mục 2 và 3, chuyển `AWS_DEPLOY_ENABLED` sang `true`, sau đó chạy lại workflow trên nhánh `main` hoặc kích hoạt thủ công bằng `workflow_dispatch`.
