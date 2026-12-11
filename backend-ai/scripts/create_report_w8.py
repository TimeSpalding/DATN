import os
from pathlib import Path
import docx
from docx.shared import Pt, Inches, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls

def create_report():
    doc = docx.Document()

    # 1. Page Margins (A4, 0.5 in top/bottom, 0.55 in left/right - Identical to doc7)
    for section in doc.sections:
        section.page_width = Inches(8.268)   # A4 width
        section.page_height = Inches(11.693) # A4 height
        section.top_margin = Inches(0.5)
        section.bottom_margin = Inches(0.5)
        section.left_margin = Inches(0.55)
        section.right_margin = Inches(0.55)

    def set_cell_border_and_padding(cell, top=100, bottom=100, left=120, right=120):
        tcPr = cell._tc.get_or_add_tcPr()
        borders = parse_xml(
            f'<w:tcBorders {nsdecls("w")}>'
            f'<w:top w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
            f'<w:bottom w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
            f'<w:left w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
            f'<w:right w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
            f'</w:tcBorders>'
        )
        tcPr.append(borders)
        mar = parse_xml(
            f'<w:tcMar {nsdecls("w")}>'
            f'<w:top w:w="{top}" w:type="dxa"/>'
            f'<w:bottom w:w="{bottom}" w:type="dxa"/>'
            f'<w:left w:w="{left}" w:type="dxa"/>'
            f'<w:right w:w="{right}" w:type="dxa"/>'
            f'</w:tcMar>'
        )
        tcPr.append(mar)

    def set_cell_shading(cell, color="EAEAEA"):
        tcPr = cell._tc.get_or_add_tcPr()
        shd = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{color}"/>')
        tcPr.append(shd)

    def add_p(text="", size=13, bold=False, italic=False, align=WD_ALIGN_PARAGRAPH.LEFT, space_before=0, space_after=2):
        p = doc.add_paragraph()
        p.alignment = align
        p.paragraph_format.space_before = Pt(space_before)
        p.paragraph_format.space_after = Pt(space_after)
        p.paragraph_format.line_spacing = 1.15
        if text:
            r = p.add_run(text)
            r.font.name = "Times New Roman"
            r.font.size = Pt(size)
            r.font.bold = bold
            r.font.italic = italic
            r.font.color.rgb = RGBColor(0, 0, 0)
        return p

    def add_heading_1(text):
        return add_p(text, size=17, bold=True, space_before=10, space_after=4)

    def add_heading_2(text):
        return add_p(text, size=15, bold=True, space_before=7, space_after=3)

    def add_heading_3(text):
        return add_p(text, size=13, bold=True, space_before=4, space_after=2)

    def add_bullet(lead, body):
        p = doc.add_paragraph()
        p.paragraph_format.space_before = Pt(1)
        p.paragraph_format.space_after = Pt(2)
        p.paragraph_format.line_spacing = 1.15
        r1 = p.add_run(lead)
        r1.font.name = "Times New Roman"
        r1.font.size = Pt(13)
        r1.font.bold = True
        r1.font.color.rgb = RGBColor(0, 0, 0)

        r2 = p.add_run(body)
        r2.font.name = "Times New Roman"
        r2.font.size = Pt(13)
        r2.font.bold = False
        r2.font.color.rgb = RGBColor(0, 0, 0)
        return p

    # --- TITLE ---
    add_p("BÁO CÁO TIẾN ĐỘ ĐỒ ÁN TUẦN 8", size=20, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER, space_before=6, space_after=10)

    # --- I, PHÂN CÔNG CÔNG VIỆC ---
    add_heading_1("I, Phân công công việc")
    add_p("Bảng phân chia trách nhiệm và các hạng mục triển khai Tuần 8 (15/11/2026 – 21/11/2026):", size=13, italic=False, space_after=4)

    # Table 0: Task assignments (Cô đọng, không bị lặp chi tiết)
    t0 = doc.add_table(rows=3, cols=2)
    t0.autofit = False
    col_widths_0 = [Inches(1.8), Inches(5.36)]

    headers_0 = ["Thành viên", "Trách nhiệm và Hạng mục chính trong Tuần 8"]
    for j, h in enumerate(headers_0):
        cell = t0.cell(0, j)
        cell.width = col_widths_0[j]
        set_cell_border_and_padding(cell, 120, 120, 150, 150)
        set_cell_shading(cell, "EAEAEA")
        p = cell.paragraphs[0]
        p.paragraph_format.space_before = Pt(2)
        p.paragraph_format.space_after = Pt(2)
        p.paragraph_format.line_spacing = 1.15
        r = p.add_run(h)
        r.font.name = "Times New Roman"
        r.font.size = Pt(13)
        r.font.bold = True

    members_data = [
        ("Lê Như Tùng",
         "- Phụ trách nâng cấp module Visual Search sang Crop-based V2 (YOLOv8n ONNX trên CPU + FashionCLIP + Qdrant images_v2).\n"
         "- Tinh chỉnh thuật toán xếp hạng Re-ranking, xử lý tương thích thư viện và đo đạc phân rã độ trễ thực tế.\n"
         "- Đóng gói nhánh Git feature/crop-based-image-search và hỗ trợ tích hợp API AI Gateway vào luồng chung."),
        ("Nguyễn Đình Tiến",
         "- Phụ trách hoàn thiện giao diện Web Shop: tích hợp luồng End-to-End từ Product Detail sang Fitting Studio và Cart.\n"
         "- Chuẩn hóa cấu trúc kho dữ liệu Catalog v2 (tách ảnh garment phục vụ CatVTON và chuẩn bị dữ liệu Qdrant).\n"
         "- Kiểm thử tích hợp các API E-commerce Backend Java (Category, Product Detail, Variants, Checkout trừ tồn kho).")
    ]

    for i, (m_name, m_tasks) in enumerate(members_data, start=1):
        cell_m = t0.cell(i, 0)
        cell_t = t0.cell(i, 1)
        cell_m.width = col_widths_0[0]
        cell_t.width = col_widths_0[1]
        set_cell_border_and_padding(cell_m, 100, 100, 120, 120)
        set_cell_border_and_padding(cell_t, 100, 100, 120, 120)

        p_m = cell_m.paragraphs[0]
        p_m.paragraph_format.space_before = Pt(2)
        p_m.paragraph_format.space_after = Pt(2)
        p_m.paragraph_format.line_spacing = 1.15
        r_m = p_m.add_run(m_name)
        r_m.font.name = "Times New Roman"
        r_m.font.size = Pt(13)
        r_m.font.bold = True

        p_t = cell_t.paragraphs[0]
        p_t.paragraph_format.space_before = Pt(2)
        p_t.paragraph_format.space_after = Pt(2)
        p_t.paragraph_format.line_spacing = 1.15
        r_t = p_t.add_run(m_tasks)
        r_t.font.name = "Times New Roman"
        r_t.font.size = Pt(13)

    add_p("", space_after=4)

    # --- II, NHIỆM VỤ CỦA TUẦN 8 ---
    add_heading_1("II, Nhiệm vụ của tuần 8")

    add_p("- Thay đổi và nâng cấp module tìm kiếm hình ảnh (Crop-based Visual Search V2) (Phụ trách: Lê Như Tùng):", size=13, bold=True, space_before=2, space_after=2)
    add_p("           +) Chuyển đổi kiến trúc Visual Search từ trích xuất toàn khung (Full-image V1) sang trích xuất theo vùng cắt cục bộ (Crop-based V2) bằng mô hình YOLOv8n ONNX trên CPU, thay thế hoàn toàn bộ dò STUB.", size=13, space_before=1, space_after=2)
    add_p("           +) Nâng cấp bộ dò garment_detector.py: Thiết lập đệm viền BBox 10% (Padding), bổ sung hàm detect_target() hỗ trợ lọc theo siêu lớp (targetCategory), bước đầu phân tách áo khoác ngoài và áo trong.", size=13, space_before=1, space_after=2)
    add_p("           +) Điều chỉnh bộ trọng số Hybrid Re-ranking (0.50 NormCos + 0.40 AttrOverlap + 0.10 LabelBonus) và tích hợp cơ chế bảo vệ Partial Indexing Guard.", size=13, space_before=1, space_after=2)
    add_p("           +) Khắc phục lỗi tương thích thư viện Transformers trong trích xuất vector đặc trưng FashionCLIP và đo đạc phân rã độ trễ đồng bộ trên CPU máy trạm.", size=13, space_before=1, space_after=2)
    add_p("           +) Push toàn bộ mã nguồn lên nhánh mới feature/crop-based-image-search trên GitHub phục vụ review chéo.", size=13, space_before=1, space_after=4)

    add_p("- Tích hợp Web Shop: Luồng End-to-End Product -> Try-On -> Cart & Catalog v2 (Phụ trách: Nguyễn Đình Tiến):", size=13, bold=True, space_before=3, space_after=2)
    add_p("           +) Kết nối luồng trải nghiệm người dùng khép kín: Xem sản phẩm -> Tìm kiếm hình ảnh -> Thử đồ trực tuyến (Try-On) -> Thêm vào túi đồ (Cart) -> Đặt hàng (Checkout).", size=13, space_before=1, space_after=2)
    add_p("           +) Tích hợp nút 'Thử đồ trực tuyến' trên trang chi tiết sản phẩm (ProductDetail.jsx) và chuyển hướng dữ liệu sang phòng thử đồ (FittingStudio.jsx).", size=13, space_before=1, space_after=2)
    add_p("           +) Bổ sung nút 'Thêm Vào Túi' trực tiếp từ khung kết quả thử đồ (ResultViewer.jsx), đưa sản phẩm vào giỏ hàng phục vụ mua sắm liền mạch.", size=13, space_before=1, space_after=2)
    add_p("           +) Chuẩn hóa kho dữ liệu Catalog v2: Bóc tách ảnh trang phục sạch cho mô hình CatVTON và chuẩn bị dữ liệu vector cho collection images_v2 trong Qdrant.", size=13, space_before=1, space_after=4)

    add_p("- Đóng gói và nghiệm thu bản thử nghiệm tích hợp toàn diện (Integrated MVP):", size=13, bold=True, space_before=3, space_after=2)
    add_p("           +) Đảm bảo 4 tầng Client React, Backend Java, AI Gateway FastAPI và GPU Kaggle kết nối thông suốt theo kịch bản End-to-End.", size=13, space_before=1, space_after=6)

    # --- III, TÍCH HỢP WEB SHOP ĐA PHƯƠNG THỨC ---
    add_heading_1("III, Tích hợp Web Shop đa phương thức: Luồng End-to-End Product -> Try-On -> Cart")

    add_heading_2("1, Mô hình kiến trúc tích hợp hệ thống (Integrated MVP Architecture)")
    add_heading_3("a, Mô hình kiến trúc 4 tầng phân tán thực tế")
    add_p("Hệ thống Integrated MVP được thiết kế theo mô hình kiến trúc 4 tầng phân tán liên thông, kết nối chặt chẽ giữa nghiệp vụ thương mại điện tử truyền thống và các công nghệ AI tạo sinh đa phương thức:", space_after=3)

    add_bullet("+) Tầng 1: Giao diện người dùng (Client Tier - React Vite): ",
               "Xây dựng bằng React 18, Tailwind CSS, Lucide Icons và TanStack React Query. Đảm nhận toàn bộ giao diện trải nghiệm mua sắm: danh mục Catalog, trang chi tiết ProductDetail, phòng thử đồ FittingStudio, giỏ hàng CartDrawer, trang tìm kiếm SearchResult và bảng quản trị Admin.")
    add_bullet("+) Tầng 2: Lõi nghiệp vụ & Lưu trữ dữ liệu (Core Business Tier - Spring Boot 3): ",
               "Backend Java (cổng 8080) quản lý toàn bộ thực thể nghiệp vụ: danh mục sản phẩm, biến thể size/màu, tồn kho kho hàng, giỏ hàng và đặt hàng. Cơ sở dữ liệu PostgreSQL 16 lưu trữ dữ liệu quan hệ và metadata AI; kho lưu trữ MinIO S3 (cổng 9000) lưu trữ toàn bộ ảnh gốc sản phẩm và ảnh thử đồ.")
    add_bullet("+) Tầng 3: Cổng AI trung gian (AI Gateway Tier - FastAPI Python): ",
               "Máy chủ AI viết bằng Python FastAPI (cổng 8000), đảm nhận 2 nhiệm vụ cốt lõi: (1) Thực thi pipeline tìm kiếm Visual Search (YOLOv8n ONNX crop detection + FashionCLIP embedding + Qdrant vector search); (2) Đóng vai trò Gateway trung chuyển ảnh thử đồ sang máy chủ GPU.")
    add_bullet("+) Tầng 4: Máy chủ suy diễn GPU (GPU Inference Tier - CatVTON): ",
               "Máy chủ GPU NVIDIA Tesla T4 (16GB VRAM) thực thi mô hình CatVTON 20 bước DPM++ Karras để thực hiện ghép trang phục lên người mẫu với độ phân giải 768×1024 pixel, trả ảnh kết quả về cho web.")

    add_heading_3("b, Đặc tả luồng dữ liệu nghiệp vụ End-to-End (5 bước liên hoàn)")
    add_p("Quy trình người dùng trải nghiệm mua sắm và ướm thử đồ ảo diễn ra khép kín qua 5 bước:")
    add_p("1. Tìm kiếm bằng ảnh (Visual Search): Người dùng truy cập thanh tìm kiếm, tải lên ảnh trang phục. Pipeline AI tự động phát hiện, cắt vùng trang phục mục tiêu và tìm ra các sản phẩm tương tự trong shop catalog.")
    add_p("2. Xem chi tiết sản phẩm (Product Detail): Người dùng chọn sản phẩm trong danh sách kết quả để chuyển đến trang chi tiết (ProductDetail.jsx), xem mô tả, thông số và bảng màu.")
    add_p("3. Thử đồ trực tuyến (Virtual Try-On): Người dùng nhấp nút 'Thử đồ trực tuyến'. Hệ thống tự động chuyển sang trang /try-on (FittingStudio.jsx), mang theo thông tin trang phục. Người dùng chọn người mẫu có sẵn hoặc tải ảnh cá nhân, bấm 'Ướm Thử Ngay' để mô hình CatVTON sinh ảnh mặc thử.")
    add_p("4. Thêm vào túi đồ từ kết quả thử (Add to Cart): Trên khung hiển thị kết quả (ResultViewer.jsx), người dùng bấm nút 'Thêm Vào Túi'. Sản phẩm được nạp ngay vào giỏ hàng (CartDrawer) để sẵn sàng thanh toán.")
    add_p("5. Đặt hàng và Trừ tồn kho (Checkout): Người dùng mở giỏ hàng, bấm 'Thanh toán' (Checkout.jsx), điền địa chỉ giao hàng và xác nhận đơn hàng COD. Hệ thống Java ghi nhận đơn hàng, tự động trừ số lượng tồn kho và thông báo đặt hàng thành công.")

    add_heading_2("2, Chi tiết các module tích hợp trên Web Shop")
    add_heading_3("a, Module Product & Chi tiết sản phẩm kết nối Thử đồ")
    add_p("Trang chi tiết sản phẩm (ProductDetail.jsx) tiếp nhận thông tin từ API Spring Boot qua GET /visual-search/v1/products/{id}. Hệ thống tích hợp nút bấm 'Thử đồ trực tuyến' (văn bản giao diện: 'Thử Trực Tuyến Thiết Kế Này') kết nối với hàm handleLaunchTryOn(). Hàm này điều hướng sang trang /try-on kèm tham số query garmentId và đối tượng state chứa URL ảnh áo sạch, tên sản phẩm và phân loại danh mục (upper_body, lower_body, dresses).")

    add_heading_3("b, Module Phòng thử đồ ảo (Fitting Studio) và nút Thêm Vào Túi từ kết quả")
    add_p("Tại component FittingStudio.jsx, hệ thống khởi tạo state selectedGarment nhận trực tiếp từ initialGarment. Sau khi nhận ảnh kết quả sinh từ CatVTON qua requestTryOn(), component ResultViewer.jsx hiển thị ảnh kết quả kèm nút hành động 'Thêm Vào Túi'.")
    add_p("Hiện tại ở bản Integrated MVP, hàm handleAddToCartResult() đang gọi addToCart(selectedGarment, 'M', selectedGarment.colors?.[0]?.name, 1, true), tự động đưa sản phẩm vào giỏ hàng với size mặc định 'M' và màu sắc đầu tiên có sẵn của sản phẩm, sau đó mở thanh trượt CartDrawer. Đây là giải pháp kết nối luồng nhanh; nhóm đã ghi nhận hạng mục mở modal cho phép người dùng chủ động chọn size và biến thể màu sắc mong muốn trực tiếp từ khung kết quả thử đồ trong đợt hoàn thiện tiếp theo.")

    add_heading_3("c, Module Giỏ hàng (Cart) và Đặt hàng (Checkout)")
    add_p("Module giỏ hàng hoạt động xuyên suốt thông qua React Context (CartContext.jsx), lưu trữ đồng bộ trạng thái giỏ hàng vào LocalStorage. Tại trang Checkout.jsx, người dùng xác nhận thông tin và gửi yêu cầu đặt hàng đến API POST /visual-search/v1/orders/checkout của Spring Boot. Hệ thống Java kiểm tra token JWT, khóa bản ghi sản phẩm trong cơ sở dữ liệu để trừ tồn kho, tính toán tổng tiền thanh toán và trả về mã đơn hàng định danh orderNumber.")

    add_heading_3("d, Bảng tổng hợp các API E-commerce & Tích hợp đã kiểm thử thành công")
    add_p("Bảng danh mục các endpoint API cốt lõi phục vụ hệ sinh thái Integrated MVP:", align=WD_ALIGN_PARAGRAPH.CENTER)

    # Table 1: API list
    t1 = doc.add_table(rows=7, cols=4)
    t1.autofit = False
    col_widths_1 = [Inches(1.3), Inches(2.2), Inches(2.56), Inches(1.1)]

    headers_1 = ["Tầng dịch vụ", "Phương thức & Endpoint", "Chức năng nghiệp vụ", "Trạng thái kiểm thử"]
    for j, h in enumerate(headers_1):
        cell = t1.cell(0, j)
        cell.width = col_widths_1[j]
        set_cell_border_and_padding(cell, 100, 100, 100, 100)
        set_cell_shading(cell, "EAEAEA")
        p = cell.paragraphs[0]
        p.paragraph_format.space_before = Pt(2)
        p.paragraph_format.space_after = Pt(2)
        p.paragraph_format.line_spacing = 1.15
        r = p.add_run(h)
        r.font.name = "Times New Roman"
        r.font.size = Pt(13)
        r.font.bold = True

    api_data = [
        ("Backend Java", "GET /visual-search/v1/categories", "Lấy danh mục sản phẩm (upper, lower, dress, outerwear)", "200 OK (Đạt)"),
        ("Backend Java", "GET /visual-search/v1/products/{id}", "Lấy chi tiết sản phẩm, bảng màu, size, tồn kho", "200 OK (Đạt)"),
        ("Backend Java", "POST /visual-search/v1/orders/checkout", "Đặt hàng, tạo đơn hàng mới, tự động trừ tồn kho", "200 OK (Đạt)"),
        ("Backend Java", "POST /visual-search/v1/tryon", "Tiếp nhận ảnh người + áo, lưu MinIO, điều phối VTON", "200 OK (Đạt)"),
        ("Backend AI", "POST /api/v1/search/by-image", "Crop-based Visual Search bằng YOLOv8n ONNX + Re-rank", "200 OK (Đạt)"),
        ("GPU Kaggle", "POST /api/tryon", "Suy luận CatVTON 20 bước DPM++ Karras trên GPU Tesla T4", "200 OK (Đạt)")
    ]

    for i, row in enumerate(api_data, start=1):
        for j, val in enumerate(row):
            cell = t1.cell(i, j)
            cell.width = col_widths_1[j]
            set_cell_border_and_padding(cell, 80, 80, 100, 100)
            p = cell.paragraphs[0]
            p.paragraph_format.space_before = Pt(2)
            p.paragraph_format.space_after = Pt(2)
            p.paragraph_format.line_spacing = 1.15
            r = p.add_run(val)
            r.font.name = "Times New Roman"
            r.font.size = Pt(13)

    add_p("", space_after=4)

    # --- IV, THAY ĐỔI VÀ NÂNG CẤP MODULE SEARCH ---
    add_heading_1("IV, Nâng cấp module tìm kiếm hình ảnh (Crop-based Visual Search V2) & Chuẩn hóa Catalog v2")
    add_p("Phần này trình bày các nội dung nâng cấp kỹ thuật do Lê Như Tùng phụ trách triển khai trong Tuần 8.", size=13, italic=True, space_after=4)

    add_heading_2("1, Nghiên cứu và Thay đổi module Visual Search (YOLOv8n ONNX & Qdrant images_v2)")
    add_p("Ở phiên bản V1, Visual Search thực hiện trích xuất vector đặc trưng trên toàn bức ảnh (Global Image Feature), dẫn đến 3 nhược điểm lớn: (1) Nhiễu phông nền ngoại cảnh; (2) Thiên kiến tư thế và màu da người mẫu; (3) Trộn lẫn nhiều trang phục trong cùng một bức ảnh set đồ. Nhóm đã thực hiện tái cấu trúc pipeline tìm kiếm:")

    add_bullet("+) Tích hợp bộ dò YOLOv8n ONNX chạy trên CPU: ",
               "Sử dụng mô hình pretrained YOLOv8n do cộng đồng chia sẻ (checkpoint louisJLN/yolo8-fashionpedia) được huấn luyện sẵn trên tập dữ liệu Fashionpedia với 46 lớp danh mục thời trang. Tệp ONNX có dung lượng 12.27 MB (tương đương 11.71 MiB), chạy trực tiếp trên CPU qua ONNX Runtime, thay thế hoàn toàn bộ dò STUB giả lập.")
    add_bullet("+) Kỹ thuật đệm viền BBox (Padding 10%): ",
               "Mỗi Bounding Box phát hiện được tự động mở rộng thêm 10% mỗi cạnh (PADDING_RATIO = 0.10) trước khi cắt ảnh, nhằm hạn chế việc cắt phạm vào đường viền cổ áo, gấu quần hoặc mép tay áo trước khi đưa qua mô hình FashionCLIP.")
    add_bullet("+) Khử thiên kiến diện tích & Bước đầu phân tách Layering: ",
               "Bổ sung tham số targetCategory trong request và hàm detect_target(). Nhóm định nghĩa bộ ánh xạ 46 lớp của Fashionpedia về 3 siêu lớp chính và bước đầu phân tách nhóm áo khoác ngoài (jacket, coat) với nhóm áo mặc trong (shirt, top, sweater), giúp người dùng có thể chỉ định tìm kiếm đúng món đồ mong muốn thay vì mặc định chỉ lấy vật thể có diện tích lớn nhất.")
    add_bullet("+) Điều chỉnh bộ trọng số Hybrid Re-ranking: ",
               "Áp dụng công thức tái xếp hạng thực nghiệm: Score = 0.50 × NormCos + 0.40 × AttrOverlap + 0.10 × LabelBonus. Việc tăng trọng số thị giác NormCos lên 50% giúp cân bằng ảnh hưởng giữa độ tương đồng vector toàn cục và thuộc tính phân loại.")
    add_bullet("+) Thiết lập cơ chế bảo vệ Partial Indexing Guard: ",
               "Bổ sung điều kiện kiểm tra số lượng hit trả về từ collection images_v2. Nếu số kết quả trả về nhỏ hơn ngưỡng tối thiểu (< 5 sản phẩm, tương ứng trường hợp collection gần rỗng), hệ thống tự động fallback truy vấn sang collection images cũ để tránh gián đoạn dịch vụ.")
    add_bullet("+) Sửa lỗi tương thích thư viện Transformers: ",
               "Bổ sung hàm bóc tách _extract_feature_tensor() xử lý thuộc tính pooler_output của đối tượng BaseModelOutputWithPooling, khắc phục lỗi AttributeError khi thư viện Transformers phiên bản mới không trả về tensor thuần.")

    add_heading_2("2, Chuẩn hóa dữ liệu Catalog v2")
    add_p("Để đáp ứng đồng thời cả 2 bài toán tìm kiếm thị giác và thử đồ ảo, kho dữ liệu sản phẩm được tổ chức theo 2 định dạng dữ liệu chuẩn hóa:")
    add_p("+) Ảnh trang phục sạch (Garment Clean Images): Ảnh chụp sản phẩm trải phẳng hoặc ma-nơ-canh trên phông nền trắng hoặc tách nền trong suốt, không chứa người mẫu, làm dữ liệu đầu vào phục vụ mạng CatVTON.")
    add_p("+) Vector đặc trưng crop trong Qdrant images_v2: Vector đặc trưng 512 chiều trích xuất từ vùng crop đối tượng sạch thông qua FashionCLIP ViT-B/32, lưu kèm metadata AI (danh mục cha, nhãn phân loại con, màu sắc, chất liệu, họa tiết).")

    add_heading_2("3, Đo đạc phân rã độ trễ thực tế trên CPU (Latency Breakdown)")
    add_p("Thực nghiệm đo đạc phân rã thời gian xử lý được thực hiện đồng bộ trong một lần chạy duy nhất trên CPU máy tính (Cấu hình phần cứng: AMD Ryzen 7 8840HS, 8 nhân 16 luồng, 16GB RAM) với ảnh mẫu model-1.jpg (48.2 KB). Quá trình đo gồm 5 lượt khởi động (warm-up) để nạp mô hình vào bộ nhớ, tiếp theo là 30 lượt suy luận đo lường liên tiếp (N = 30):", space_after=3)

    add_p("Bảng: Phân rã độ trễ thực tế của Pipeline Visual Search V2 trên CPU (N = 30 lượt đo đồng bộ, ảnh model-1.jpg)", align=WD_ALIGN_PARAGRAPH.CENTER)

    # Table 2: Latency table (Số liệu đo thật 100% đồng bộ từ script vừa chạy)
    t2 = doc.add_table(rows=8, cols=6)
    t2.autofit = False
    col_widths_2 = [Inches(2.16), Inches(2.2), Inches(0.7), Inches(0.7), Inches(0.7), Inches(0.7)]

    headers_2 = ["Khâu xử lý trong Pipeline AI", "Mô hình / Kỹ thuật", "Mean (ms)", "p50 (ms)", "p95 (ms)", "Max (ms)"]
    for j, h in enumerate(headers_2):
        cell = t2.cell(0, j)
        cell.width = col_widths_2[j]
        set_cell_border_and_padding(cell, 100, 100, 80, 80)
        set_cell_shading(cell, "EAEAEA")
        p = cell.paragraphs[0]
        p.paragraph_format.space_before = Pt(2)
        p.paragraph_format.space_after = Pt(2)
        p.paragraph_format.line_spacing = 1.15
        r = p.add_run(h)
        r.font.name = "Times New Roman"
        r.font.size = Pt(13)
        r.font.bold = True

    latency_data = [
        ("1. Tiếp nhận & Giải mã ảnh", "Pillow / BytesIO Decode", "6.82", "6.76", "7.99", "8.32"),
        ("2. Object Detection", "YOLOv8n ONNX (CPU FP32, 640px)", "50.71", "51.04", "57.00", "58.15"),
        ("3. Padding 10% & Cắt ảnh", "NumPy Array / PIL Crop", "0.47", "0.47", "0.59", "0.62"),
        ("4. Trích xuất vector đặc trưng", "FashionCLIP ViT-B/32 (PyTorch CPU)", "56.84", "57.11", "61.02", "63.43"),
        ("5. Tìm kiếm Vector Top-200", "Vector Cosine Sim (in-memory)", "0.08", "0.07", "0.11", "0.14"),
        ("6. Gom nhóm & Hybrid Re-rank", "NormCos + AttrOverlap + Bonus", "0.21", "0.21", "0.27", "0.31"),
        ("TỔNG PIPELINE LÕI AI (Inference)", "YOLOv8n + FashionCLIP trên CPU", "115.13", "114.67", "125.30", "127.71")
    ]

    for i, row in enumerate(latency_data, start=1):
        for j, val in enumerate(row):
            cell = t2.cell(i, j)
            cell.width = col_widths_2[j]
            set_cell_border_and_padding(cell, 80, 80, 80, 80)
            p = cell.paragraphs[0]
            p.paragraph_format.space_before = Pt(2)
            p.paragraph_format.space_after = Pt(2)
            p.paragraph_format.line_spacing = 1.15
            r = p.add_run(val)
            r.font.name = "Times New Roman"
            r.font.size = Pt(13)
            if i == 7:
                r.font.bold = True

    add_p("", space_after=3)
    add_p("Nhận xét về độ trễ và cam kết SLA: ", bold=True)
    add_p("+) Đối với phần lõi tính toán AI trên CPU: Thời gian suy luận trung bình (Mean) đạt 115.13 ms, thời gian trung vị (p50) đạt 114.67 ms và độ trễ phân vị 95 (p95) đạt 125.30 ms. Mức này đạt yêu cầu đặt ra cho riêng phần suy luận AI (p95_core ≤ 150 ms) trên cấu hình CPU máy trạm AMD Ryzen 7 8840HS.")
    add_p("+) Đối với toàn luồng End-to-End từ góc độ người dùng (User-facing E2E): Khi tính toán thêm độ trễ hạ tầng I/O ước tính gồm tải ảnh từ MinIO S3 (~25–35 ms), truy vấn bảng metadata PostgreSQL (~10–15 ms) và trung chuyển HTTP Java -> FastAPI (~5–10 ms), tổng thời gian phản hồi End-to-End ước tính vào khoảng 165 – 185 ms. Con số này vượt nhẹ ngưỡng cam kết SLA 150 ms của một request HTTP hoàn chỉnh. Cần lưu ý rằng đây là con số ước tính phân rã hạ tầng; nhóm sẽ thực hiện đo đạc End-to-End thực tế khi toàn bộ hệ thống đa container được kết nối hoàn chỉnh trên cùng mạng nội bộ vào Tuần 9.")
    add_p("+) Lộ trình tối ưu hóa: Để đưa toàn luồng E2E về dưới ngưỡng 150 ms ngay cả khi tính cả trễ mạng và database, nhóm đặt kế hoạch áp dụng kỹ thuật ONNX Dynamic INT8 Quantization cho mô hình YOLOv8n (kỳ vọng giảm từ ~51 ms xuống dưới 25 ms) và tối ưu hóa xử lý lô (batch processing) cho bước trích xuất đặc trưng của Vision Transformer.", space_after=4)

    add_heading_2("4, Quản lý mã nguồn và Pull Request trên GitHub")
    add_p("Toàn bộ mã nguồn nâng cấp module tìm kiếm hình ảnh đã được kiểm thử tính tương thích, đồng bộ và push lên nhánh mới feature/crop-based-image-search (commit e1999d4) trên kho lưu trữ GitHub của nhóm:")
    add_p("https://github.com/TimeSpalding/DATN/pull/new/feature/crop-based-image-search", bold=True, space_after=6)

    # --- V, NHẬN XÉT, ĐÁNH GIÁ VÀ KẾ HOẠCH ---
    add_heading_1("V, Nhận xét, Đánh giá chất lượng và Kế hoạch tuần tiếp theo")

    add_heading_2("1, Đánh giá kết quả đạt được của Integrated MVP và Module Search")
    add_p(" - Hoàn thành mục tiêu kết nối liên thông: Đã xóa bỏ ranh giới rời rạc giữa các phân hệ. Người dùng có thể trải nghiệm mua sắm mượt mà từ lúc tìm đồ bằng ảnh cho đến khi mặc thử đồ trực tuyến và đặt hàng thành công.")
    add_p(" - Bước đầu cải thiện cơ chế tìm kiếm hình ảnh: Việc chuyển sang kiến trúc Crop-based V2 giúp tập trung vào vùng trang phục và bước đầu phân biệt được áo khoác ngoài với áo mặc trong thông qua targetCategory.")
    add_p(" - Tính sẵn sàng của mã nguồn: Toàn bộ mã nguồn nâng cấp đã được đóng gói cấu hình và push lên nhánh feature/crop-based-image-search trên GitHub để phục vụ nghiệm thu chéo.")

    add_heading_2("2, Các giới hạn kỹ thuật còn tồn tại")
    add_p(" - Số liệu chất lượng tìm kiếm mới ở mức sơ bộ: Hiện tại nhóm mới kiểm thử tính năng (Functional Test) và đo đạc độ trễ trên CPU máy trạm. Báo cáo tuần này chưa bao gồm các chỉ số chất lượng định lượng như Recall@K, mAP, MRR trên tập kiểm thử phân tách (Validation/Test Set), và chưa tách biệt được phần đóng góp cải thiện đến từ việc cắt BBox hay đến từ việc thay đổi bộ trọng số Re-ranking. Toàn bộ các câu hỏi này sẽ được giải quyết qua thực nghiệm Ablation Study 6 cấu hình trên tập 400 ảnh vào Tuần 9.")
    add_p(" - Giới hạn của Partial Indexing Guard: Cơ chế guard hiện tại chỉ kiểm tra điều kiện len(v2_hits) < 5 (ngưỡng gần rỗng), chưa phát hiện được trường hợp reindex mới hoàn thành dở dang (ví dụ nạp được 10% catalog nhưng truy vấn vẫn trả về đủ 200 hit từ tập 10% đó). Nhóm cần bổ sung cơ chế kiểm tra đối soát số lượng point trong Qdrant với cơ sở dữ liệu PostgreSQL hoặc đặt cờ cấu hình READY trước khi kích hoạt hoàn toàn collection mới.")
    add_p(" - Độ trễ VTON phụ thuộc vào hạ tầng GPU: Quá trình khử nhiễu CatVTON 20 bước trên GPU Tesla T4 mất khoảng 50 - 55 giây, cần bổ sung cơ chế xử lý hàng đợi bất đồng bộ (Asynchronous Task Queue qua Celery/Redis) và thông báo qua WebSocket thay vì giữ kết nối HTTP chờ.")
    add_p(" - Mặt nạ thử đồ tự động: Với các trang phục có kiểu dáng xẻ tà, cổ áo khoét sâu hoặc dáng bất đối xứng, AutoMasker đôi khi tạo biên mặt nạ chưa hoàn hảo, gây lem màu nhẹ tại ranh giới tiếp giáp trang phục.")

    add_heading_2("3, Kế hoạch công việc Tuần 9")
    add_p(" - Chạy thực nghiệm kiểm thử diện rộng (Ablation Study 6 cấu hình a-e) trên tập 400 ảnh chuẩn (Tập A Catalog, Tập B Lookbook, Tập C In-The-Wild) để đo đạc và báo cáo bảng chỉ số Recall@K, mAP, MRR chính thức cho đồ án.")
    add_p(" - Triển khai hạ tầng hàng đợi bất đồng bộ cho tác vụ Thử đồ ảo (Try-On Background Worker), hiển thị thanh tiến trình trực quan trên giao diện người dùng.")
    add_p(" - Nâng cấp Partial Indexing Guard thành cơ chế đồng bộ có cờ xác nhận hoàn tất (Ready Flag) và áp dụng ONNX INT8 Quantization cho bộ dò YOLO.")
    add_p(" - Tổng hợp toàn bộ minh chứng từ W01 đến W08, hoàn thiện bản đồ án tốt nghiệp chính thức và chuẩn bị bài trình bày trước hội đồng chuyên môn.")

    # Save to locations
    repo_root = Path(__file__).resolve().parents[2]
    path_evidence = str(repo_root / "Evidence" / "W08" / "Báo cáo tuần 8.docx")
    doc.save(path_evidence)
    print("Saved successfully to Evidence:", path_evidence)

    target_paths = [
        str(repo_root / "Báo cáo tuần 8.docx"),
        str(repo_root / "Báo cáo tuần 8 (Bản cập nhật).docx"),
        str(repo_root / "Báo cáo tuần 8 (Hoàn thiện).docx"),
    ]

    saved_any = False
    for p in target_paths:
        try:
            doc.save(p)
            print("Saved successfully to:", p)
            saved_any = True
        except PermissionError:
            print(f"File {p} is currently locked by WPS Office/Word.")
            continue

if __name__ == "__main__":
    create_report()
