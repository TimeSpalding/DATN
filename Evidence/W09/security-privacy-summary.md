# Báo cáo Thực nghiệm & Minh chứng Tuần 9 — Mảng 1: Privacy & File Upload Security

- **Giai đoạn:** Tuần 9 (`22/11/2026 – 28/11/2026`)
- **Hạng mục kế hoạch:** `Privacy/file upload security` | `Security tests` | `Malicious file cases`
- **Nhánh kiểm thử & Review:** `feature/w09-privacy-upload-security`
- ** Môi trường đo kiểm thực tế:** Windows 11, CPU AMD Ryzen 7 8840HS, Eclipse Temurin JDK `21.0.13`, Python `3.12` (`FastAPI` + `Pillow`), Node.js `v22.14.0` (`Vite 8.1.4`).

---

## 1. Kiến trúc Bảo mật Tải tệp Đa tầng (Defense-in-Depth File Upload Security)

Hệ thống xử lý ảnh người dùng trên cả 3 luồng nghiệp vụ nhạy cảm (**Virtual Try-On**, **Visual/Composed Image Search**, và **Catalog/Image Upload**). Để loại bỏ bề mặt tấn công khi nhận tệp từ Internet, cơ chế kiểm duyệt được triển khai đồng bộ ở cả **3 tầng**:

| Tầng bảo vệ | Thành phần cốt lõi | Cơ chế kiểm soát chính |
| :--- | :--- | :--- |
| **Tầng 1: Frontend (React)** | `frontend/src/services/tryonService.js`<br>`frontend/src/components/common/ImageUploader.jsx`<br>`frontend/src/components/common/FittingStudio.jsx` | Giới hạn `<input accept="image/jpeg,image/png,image/webp">`; chặn sớm tệp `> 10 MB`, sai đuôi mở rộng, sai MIME hoặc tên tệp bất thường; hiển thị trực tiếp thông báo lỗi bảo mật (`400/403/413/415`) thay vì nuốt lỗi sang chế độ giả lập (simulation fallback). |
| **Tầng 2: Backend Java (Spring Boot — Cổng chính)** | `ImageUploadSecurityValidator.java`<br>`MinIOService.java`<br>`TryOnExceptionHandler.java`<br>`SearchExceptionHandler.java`<br>`GlobalExceptionHandler.java` | Kiểm tra dung lượng tối đa `10 MB` (`413`), tên tệp Path Traversal / Null-byte / Control-char (`400`), chặn Double-extension thực thi (`upload.php.jpg` -> `415`), đối chiếu **Magic Bytes** nhị phân thực tế (`JPEG FF D8 FF`, `PNG 89 50 4E 47...`, `WebP RIFF....WEBP`), quét chữ ký mã độc Polyglot/SVG XSS (`<?php`, `<script`, `<svg`, `javascript:`), kiểm tra kích thước khung hình qua `ImageReader` header **trước khi giải mã pixel** để chống Decompression Bomb (`max 8192×8192`, `25,000,000` pixels), giải mã kiểm tra tính toàn vẹn ảnh (`400 CORRUPTED_IMAGE`), chuẩn hóa tên đối tượng lưu trữ bằng `UUIDv4` và làm sạch CRLF/quote trên header `Content-Disposition`. |
| **Tầng 3: Backend AI (Python FastAPI — Cổng suy luận)** | `backend-ai/app/security/file_validator.py`<br>`backend-ai/app/api/routes/tryon.py`<br>`backend-ai/app/api/routes/search.py`<br>`backend-ai/app/clients/minio_client.py` | Đọc luồng upload theo khối có giới hạn (`bounded chunked read` -> ngắt `413` trước khi tràn RAM), xác thực lại Magic Bytes / Polyglot / Pixel Flood (`Image.MAX_IMAGE_PIXELS = 25_000_000`), kiểm tra `validate_storage_path` chống Path Traversal khi đọc đối tượng từ MinIO nội bộ. |

> **Lưu ý tương thích dữ liệu thực tế:** Hai tệp mẫu có sẵn của dự án trong `frontend/public/samples/` (`cloth-2.webp`, `cloth-white-tee.webp`) mang phần mở rộng `.webp` nhưng nội dung nhị phân thực tế là `JPEG (FF D8 FF)`. Bộ kiểm duyệt ở cả Java và Python lấy **Magic Bytes nhị phân thực tế** làm nguồn chân lý để định danh định dạng chuẩn (`canonical extension/MIME`) với điều kiện cả phần mở rộng khai báo và chữ ký nhị phân đều nằm trong tập hợp hợp lệ `{jpg, jpeg, png, webp}`, đảm bảo tương thích 100% mà không làm suy yếu bảo mật.

---

## 2. Cơ chế Bảo vệ Quyền riêng tư Ảnh cá nhân (Privacy & Data Lifecycle)

Ảnh toàn thân/khuôn mặt người dùng trong luồng Virtual Try-On và ảnh truy vấn tìm kiếm là dữ liệu cá nhân nhạy cảm. Các cơ chế bảo vệ quyền riêng tư đã được hiện thực hóa gồm:

1. **Tự động bóc tách siêu dữ liệu nhạy cảm (EXIF/GPS/Device Metadata Stripping) kèm chuẩn hóa chiều xoay:**
   - **Backend Java (`ImageUploadSecurityValidator`):** Loại bỏ không suy hao (lossless segment filtering) các phân đoạn `APP1..APP13`, `APP15`, `COM` và dữ liệu thừa sau marker `EOI` trên JPEG (đồng thời đọc tag EXIF Orientation `2..8` để xoay ảnh đúng chiều trước khi ghi sạch); loại bỏ các chunk `eXIf`, `tEXt`, `zTXt`, `iTXt` trên PNG; loại bỏ các chunk `EXIF`, `XMP ` và cập nhật cờ `VP8X` trên WebP.
   - **Backend AI (`file_validator.py`):** Thực hiện `ImageOps.exif_transpose()` và tái mã hóa luồng ảnh sạch không mang EXIF trước khi đưa vào pipeline CatVTON / Composed Retrieval.
2. **Kiểm soát truy cập chống IDOR (Insecure Direct Object Reference):**
   - `TryOnService` và `SearchHistoryService` đối chiếu chặt chẽ `userId` sở hữu bản ghi. Mọi hành vi xem ảnh kết quả hoặc xóa lịch sử chéo tài khoản đều bị chặn với mã `403 FORBIDDEN` (`ACCESS_DENIED`), tách biệt rõ với `404 NOT_FOUND`.
   - Cung cấp endpoint truyền phát ảnh có kiểm tra quyền sở hữu: `GET /api/v1/tryon/history/{historyId}/image/{person|garment|result}`.
3. **Xóa cứng đối tượng lưu trữ trên MinIO (Hard Purge) & Bảo toàn Catalog dùng chung:**
   - Khi người dùng gọi `DELETE /api/v1/tryon/history/{historyId}` hoặc `DELETE /api/v1/tryon/history`, hệ thống xóa cứng các tệp riêng tư thuộc tiền tố `tryon/*` trên MinIO, đồng thời giữ nguyên ảnh trang phục thuộc danh mục sản phẩm chung (`catalog/*` hoặc ảnh có `indexStatus != null`).
   - Khi xóa lịch sử tìm kiếm ảnh, các ảnh truy vấn tạm thời không còn bản ghi tham chiếu và không thuộc chỉ mục sản phẩm (`indexStatus == null`) được tự động dọn khỏi MinIO.
4. **Chính sách giới hạn thời gian lưu trữ tự động (Automated Retention Policy):**
   - Tác vụ lập lịch `@Scheduled` trong `TryOnService` tự động quét và xóa triệt để cả bản ghi DB lẫn tệp ảnh MinIO đối với lịch sử thử đồ quá hạn **`app.tryon.retention-days: 7`** (cấu hình tại `application.yaml`).

### Đánh giá trung thực giới hạn kiến trúc (Architectural Trade-off)
Trong cấu hình Docker hiện tại (`docker-compose.yml`), bucket MinIO đang bật quyền đọc tĩnh (`mc anonymous set download`) để trình duyệt ở máy trạm (`http://localhost:9000`) hiển thị trực tiếp ảnh sản phẩm tìm kiếm, trong khi Backend Java kết nối nội bộ qua `http://minio:9000` (nếu dùng S3 Presigned URL trực tiếp sẽ phát sinh lệch chữ ký HMAC header `Host` giữa mạng nội bộ Docker và trình duyệt). Do đó, quyền riêng tư của đối tượng `tryon/*` hiện được bảo vệ thông qua: **(i)** khóa đối tượng ngẫu nhiên `UUIDv4` 122-bit chống dò quét tuần tự, **(ii)** loại bỏ hoàn toàn EXIF/GPS trước khi lưu, **(iii)** endpoint proxy có xác thực chủ sở hữu, **(iv)** xóa cứng trên MinIO ngay khi người dùng xóa lịch sử, và **(v)** tự động thu hồi sau 7 ngày. Ở môi trường Production có Reverse Proxy thống nhất tên miền (ví dụ Nginx định tuyến `/storage/`), có thể tách riêng bucket `tryon-private` tắt hoàn toàn `anonymous download`.

---

## 3. Kết quả Kiểm thử Tệp Độc hại & Quyền riêng tư (Security & Malicious File Test Matrix)

Toàn bộ các ca kiểm thử độc hại (`Malicious file cases`) và quyền riêng tư đã được tự động hóa và thực thi xanh 100%:
- **Backend Java (`mvnw.cmd -B test` — JUnit 5 & Spring MockMvc):** **39/39 tests PASS** trên 7 test suites (trong đó **24/24 tests** thuộc 3 bộ kiểm thử bảo mật & quyền riêng tư mới của W09: `ImageUploadSecurityValidatorTest` [14], `TryOnPrivacyAndSecurityTest` [7], `SearchUploadAndHistoryPrivacyTest` [3]).
- **Backend AI (`pytest backend-ai/tests/test_upload_security.py` & `scripts/run_w9_security_suite.py`):** **11/11 pytest unit/API tests PASS** và **13/13 FastAPI security matrix cases PASS (100%)**.
- **Frontend Production Build (`npm run build`):** Biên dịch thành công **2,092 modules** (`0 errors`).

### Bảng tổng hợp Ma trận Ca kiểm thử Độc hại & Quyền riêng tư

| Mã ca | Kịch bản tấn công / Kiểm thử | Payload / Đầu vào thực nghiệm | Mã HTTP kỳ vọng | Kết quả Backend Java | Kết quả Backend AI | Trạng thái |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: |
| **TC-01a** | Tải lên mã kịch bản Webshell | `test_script.php` (`application/x-php`) | `415` | `415 UNSUPPORTED_MEDIA_TYPE` | `415 Unsupported Media Type` | **PASS** |
| **TC-01b** | Tải lên tệp thực thi nhị phân | `test_binary.exe` (`application/octet-stream`) | `415` | `415 UNSUPPORTED_MEDIA_TYPE` | `415 Unsupported Media Type` | **PASS** |
| **TC-02** | Giả mạo MIME (MIME Spoofing) | Nội dung văn bản/mã giả danh `malicious.jpg` + `Content-Type: image/jpeg` | `415` | `415 UNSUPPORTED_MEDIA_TYPE` | `415 Unsupported Media Type` | **PASS** |
| **TC-03** | Ảnh lai mã độc (Polyglot JPEG/PHP) | Header+pixel JPEG hợp lệ kèm payload `<?php ... ?>` ở phần đuôi/comment | `415` | `415 UNSUPPORTED_MEDIA_TYPE` | `415 Unsupported Media Type` | **PASS** |
| **TC-04a** | Path Traversal qua tên tệp upload | `../../etc/passwd.jpg`, `..\windows\win.ini.png` | `400` | `400 BAD_REQUEST` | `400 Bad Request` | **PASS** |
| **TC-04b** | Path Traversal qua `storagePath` MinIO | `tryon/../../secret/config.json` | `400` | Khóa lưu trữ ép kiểu `UUIDv4` | `400 Bad Request` | **PASS** |
| **TC-05** | Tấn công làm cạn tài nguyên dung lượng (DoS) | Payload kích thước `10 MB + 1 byte` (`10,485,761` bytes) | `413` | `413 PAYLOAD_TOO_LARGE` | `413 Request Entity Too Large` | **PASS** |
| **TC-06** | Bom giải nén / Pixel Flood (OOM DoS) | PNG khai báo header IHDR `50,000 × 50,000` (`2.5 tỷ` pixels, vượt ngưỡng `25M`) | `400` | `400 BAD_REQUEST` (chặn trước giải mã) | `400 Bad Request` (chặn trước giải mã) | **PASS** |
| **TC-07** | Tấn công Stored XSS qua ảnh vector SVG | `xss.svg` (`image/svg+xml`) chứa `<svg onload=...><script>` | `415` | `415 UNSUPPORTED_MEDIA_TYPE` | `415 Unsupported Media Type` | **PASS** |
| **TC-08** | Tệp ảnh hỏng / cắt cụt luồng byte | Header `FF D8 FF` hợp lệ nhưng luồng dữ liệu giải mã bị cắt cụt | `400` | `400 BAD_REQUEST` (`CORRUPTED_IMAGE`) | `400 Bad Request` | **PASS** |
| **TC-09** | Tấn công IDOR truy cập/xóa chéo tài khoản | User B (`userId=2`) truy cập hoặc xóa `historyId` của User A (`userId=1`) | `403` | `403 FORBIDDEN` (`ACCESS_DENIED`) | Phân quyền tại cổng Backend Java | **PASS** |
| **TC-10a** | Tiêm ký tự Null-byte & CRLF Header | `shell.php\x00.jpg` và tên tải xuống chứa `\r\nSet-Cookie:...` | `400` / Làm sạch | `400 BAD_REQUEST` & lọc sạch CRLF | `400 Bad Request` | **PASS** |
| **TC-10b** | Đuôi kép thực thi (Double-extension) | `upload.php.jpg`, `payload.jsp.png` | `415` | `415 UNSUPPORTED_MEDIA_TYPE` | `415 Unsupported Media Type` | **PASS** |
| **PRIV-01** | Bóc tách EXIF GPS/Thiết bị trên ảnh thật | Ảnh JPEG gắn thẻ GPS tọa độ & thông tin camera + cờ xoay EXIF | `200` | `200 OK` (`APP1` EXIF bị gỡ sạch) | `200 OK` (`exif_bytes == None`) | **PASS** |
| **PRIV-02** | Xóa cứng MinIO & Tự động dọn sau 7 ngày | Xóa lịch sử Try-On/Search & chạy cron thu hồi bản ghi `> 7 ngày` | `200` | `200 OK` (Xóa `tryon/*`, giữ `catalog/*`) | Đồng bộ qua MinIO object lifecycle | **PASS** |

---

## 4. Đánh giá Chi phí Độ trễ của Tầng Kiểm duyệt & Khử EXIF (Validator Latency Overhead)

Phép đo thực hiện qua kịch bản `scripts/run_w9_security_suite.py` trên CPU **AMD Ryzen 7 8840HS** với **5 lượt khởi động (warm-up)** và **50 lượt đo lặp lại độc lập (`N = 50`)** cho từng mẫu ảnh thực tế của dự án và mẫu tấn công:

| Mẫu thực nghiệm (`sample`) | Định dạng khai báo | Độ phân giải | Kích thước gốc | Kích thước sau khử EXIF | Mean (ms) | p50 (ms) | p95 (ms) | Max (ms) |
| :--- | :---: | :---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `model-1.jpg` | `image/jpeg` | `962 × 1500` | 48,231 B | 95,147 B | **11.84** | **11.49** | **14.44** | 21.99 |
| `cloth-1.jpg` | `image/jpeg` | `1200 × 1500` | 91,339 B | 166,480 B | **16.15** | **16.35** | **20.16** | 21.74 |
| `cloth-2.webp` *(JPEG-in-WebP)* | `image/webp` | `1735 × 1735` | 536,250 B | 272,126 B | **24.74** | **24.81** | **26.89** | 27.78 |
| `malicious_mime_spoof.jpg` | `image/jpeg` | *Chặn trước giải mã* | 30 B | 0 B | **0.004** | **0.003** | **0.005** | 0.061 |
| `pixel_flood_bomb_50kx50k.png` | `image/png` | *Chặn ở IHDR (`50k×50k`)* | 69 B | 0 B | **0.021** | **0.016** | **0.033** | 0.182 |

**Nhận xét định lượng:**
- Với ảnh người mẫu và trang phục hợp lệ độ phân giải cao (`962×1500` đến `1735×1735`), toàn bộ quy trình kiểm tra chữ ký nhị phân, quét polyglot, giải mã kiểm tra toàn vẹn, chuẩn hóa chiều xoay và tái tạo ảnh sạch EXIF chỉ tốn trung bình **11.84 ms – 24.74 ms** (`p95 < 27 ms`). So với tổng thời gian suy luận khuếch tán của Virtual Try-On (vài giây trên GPU), độ trễ bảo mật tăng thêm chiếm **< 0.5%** và hoàn toàn không ảnh hưởng trải nghiệm người dùng.
- Các tệp giả mạo MIME và bom giải nén `50,000 × 50,000` bị từ chối ngay ở bước đọc header nhị phân với chi phí chỉ **0.004 ms – 0.021 ms**, triệt tiêu nguy cơ tấn công làm tràn bộ nhớ (OOM) trước khi bộ giải mã cấp phát vùng đệm điểm ảnh.

---

## 5. Danh mục Tệp Minh chứng & Mã nguồn Liên quan

- **Dữ liệu kiểm thử & Benchmark định lượng:**
  - `Evidence/W09/security-test-results.json`: Kết quả chi tiết 13 ca FastAPI security matrix, 39 ca JUnit Surefire (24 ca bảo mật/quyền riêng tư W09) và thống kê benchmark độ trễ.
  - `Evidence/W09/validator-latency-metrics.csv`: Bảng số liệu thô (`Mean`, `p50`, `p95`, `Max`) phục vụ vẽ biểu đồ hoặc chèn bảng báo cáo.
  - `scripts/run_w9_security_suite.py`: Kịch bản chạy tái lập toàn bộ phép kiểm thử và đo độ trễ.
- **Mã nguồn kiểm thử tự động:**
  - `backend-java/src/test/java/com/imagesearch/backend_java/security/ImageUploadSecurityValidatorTest.java`
  - `backend-java/src/test/java/com/imagesearch/backend_java/security/TryOnPrivacyAndSecurityTest.java`
  - `backend-java/src/test/java/com/imagesearch/backend_java/security/SearchUploadAndHistoryPrivacyTest.java`
  - `backend-ai/tests/test_upload_security.py`
