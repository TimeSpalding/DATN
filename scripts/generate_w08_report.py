import os
from pathlib import Path
import shutil
import docx
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_ALIGN_VERTICAL
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn

def set_cell_background(cell, fill_hex):
    tcPr = cell._tc.get_or_add_tcPr()
    shd = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{fill_hex}"/>')
    tcPr.append(shd)

def set_cell_margins(cell, top=100, bottom=100, left=150, right=150):
    tcPr = cell._tc.get_or_add_tcPr()
    tcMar = parse_xml(
        f'<w:tcMar {nsdecls("w")}>'
        f'<w:top w:w="{top}" w:type="dxa"/>'
        f'<w:bottom w:w="{bottom}" w:type="dxa"/>'
        f'<w:left w:w="{left}" w:type="dxa"/>'
        f'<w:right w:w="{right}" w:type="dxa"/>'
        f'</w:tcMar>'
    )
    tcPr.append(tcMar)

def set_table_borders(table, color="D3D3D3", sz="4", val="single"):
    tblPr = table._tbl.tblPr
    borders = parse_xml(
        f'<w:tblBorders {nsdecls("w")}>'
        f'<w:top w:val="{val}" w:sz="{sz}" w:space="0" w:color="{color}"/>'
        f'<w:bottom w:val="{val}" w:sz="{sz}" w:space="0" w:color="{color}"/>'
        f'<w:left w:val="{val}" w:sz="{sz}" w:space="0" w:color="{color}"/>'
        f'<w:right w:val="{val}" w:sz="{sz}" w:space="0" w:color="{color}"/>'
        f'<w:insideH w:val="{val}" w:sz="{sz}" w:space="0" w:color="{color}"/>'
        f'<w:insideV w:val="{val}" w:sz="{sz}" w:space="0" w:color="{color}"/>'
        f'</w:tblBorders>'
    )
    tblPr.append(borders)

def build_w08_docx(output_path):
    doc = docx.Document()

    # Thiết lập trang A4 chuẩn như Báo cáo tuần 7
    section = doc.sections[0]
    section.page_width = Inches(8.268)   # A4 Width
    section.page_height = Inches(11.693) # A4 Height
    section.top_margin = Inches(0.5)
    section.bottom_margin = Inches(0.5)
    section.left_margin = Inches(0.55)
    section.right_margin = Inches(0.55)

    def add_title(text):
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_before = Pt(6)
        p.paragraph_format.space_after = Pt(12)
        run = p.add_run(text)
        run.bold = True
        run.font.name = "Times New Roman"
        run.font.size = Pt(20)
        run.font.color.rgb = RGBColor(16, 24, 40)
        return p

    def add_h1(text):
        p = doc.add_paragraph()
        p.paragraph_format.space_before = Pt(14)
        p.paragraph_format.space_after = Pt(4)
        p.paragraph_format.line_spacing = 1.15
        run = p.add_run(text)
        run.bold = True
        run.font.name = "Times New Roman"
        run.font.size = Pt(16)
        run.font.color.rgb = RGBColor(20, 30, 55)
        return p

    def add_h2(text):
        p = doc.add_paragraph()
        p.paragraph_format.space_before = Pt(10)
        p.paragraph_format.space_after = Pt(3)
        p.paragraph_format.line_spacing = 1.15
        run = p.add_run(text)
        run.bold = True
        run.font.name = "Times New Roman"
        run.font.size = Pt(14)
        run.font.color.rgb = RGBColor(30, 45, 75)
        return p

    def add_h3(text):
        p = doc.add_paragraph()
        p.paragraph_format.space_before = Pt(8)
        p.paragraph_format.space_after = Pt(2)
        p.paragraph_format.line_spacing = 1.15
        run = p.add_run(text)
        run.bold = True
        run.font.name = "Times New Roman"
        run.font.size = Pt(13)
        run.font.color.rgb = RGBColor(40, 50, 70)
        return p

    def add_body(text, bold_prefix="", italic=False):
        p = doc.add_paragraph()
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(3)
        p.paragraph_format.line_spacing = 1.15
        if bold_prefix:
            r_pre = p.add_run(bold_prefix)
            r_pre.bold = True
            r_pre.font.name = "Times New Roman"
            r_pre.font.size = Pt(13)
        run = p.add_run(text)
        run.font.name = "Times New Roman"
        run.font.size = Pt(13)
        run.italic = italic
        return p

    def add_bullet(text, prefix="+) ", bold_words=""):
        p = doc.add_paragraph()
        p.paragraph_format.left_indent = Inches(0.25)
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(2)
        p.paragraph_format.line_spacing = 1.15
        r_pre = p.add_run(prefix)
        r_pre.bold = True
        r_pre.font.name = "Times New Roman"
        r_pre.font.size = Pt(13)

        if bold_words:
            r_bold = p.add_run(bold_words + " ")
            r_bold.bold = True
            r_bold.font.name = "Times New Roman"
            r_bold.font.size = Pt(13)

        r_text = p.add_run(text)
        r_text.font.name = "Times New Roman"
        r_text.font.size = Pt(13)
        return p

    # =========================================================================
    # NỘI DUNG BÁO CÁO TUẦN 8
    # =========================================================================
    add_title("BÁO CÁO TIẾN ĐỘ ĐỒ ÁN TUẦN 8")

    # I, PHÂN CÔNG CÔNG VIỆC
    add_h1("I, Phân công công việc")
    add_body("Bảng phân chia trách nhiệm và các hạng mục triển khai Tuần 8 (15/11/2026 – 21/11/2026):")

    table1 = doc.add_table(rows=3, cols=2)
    table1.alignment = WD_TABLE_ALIGNMENT.CENTER
    set_table_borders(table1, color="999999", sz="4")

    headers1 = ["Thành viên", "Nhiệm vụ và Hạng mục đảm nhận trong Tuần 8"]
    for col_idx, h_text in enumerate(headers1):
        cell = table1.cell(0, col_idx)
        cell.text = h_text
        set_cell_background(cell, "EAEAEA")
        p = cell.paragraphs[0]
        p.runs[0].bold = True
        p.runs[0].font.name = "Times New Roman"
        p.runs[0].font.size = Pt(12)
        set_cell_margins(cell, top=120, bottom=120, left=150, right=150)

    t1_data = [
        (
            "Lê Như Tùng",
            "- Tích hợp kiến trúc liên thông Integrated MVP giữa Web Shop (React) với hệ thống AI Search (FastAPI) và CatVTON (GPU).\n"
            "- Nâng cấp pipeline Visual Search sang Crop-based V2 (YOLOv8n ONNX trên CPU + Qdrant collection images_v2) và đo đạc phân rã độ trễ thực tế.\n"
            "- Xây dựng cơ chế gom nhóm sản phẩm (Image-level Grouping) và tái cân bằng bộ trọng số Hybrid Re-ranking."
        ),
        (
            "Nguyễn Đình Tiến",
            "- Hoàn thiện giao diện Web Shop: Tích hợp luồng End-to-End từ Product Detail sang Fitting Studio và Cart Drawer.\n"
            "- Chuẩn hóa cấu trúc kho dữ liệu Catalog v2 (phân tách ảnh garment tách nền phục vụ VTON và vector crop cho Qdrant).\n"
            "- Kiểm thử các API E-commerce cốt lõi (Category, Product Detail, Variants, Order Checkout) và xây dựng tài liệu nghiệm thu Tuần 8."
        )
    ]

    for row_idx, (mem, task) in enumerate(t1_data, start=1):
        cell_m = table1.cell(row_idx, 0)
        cell_t = table1.cell(row_idx, 1)
        cell_m.text = mem
        cell_t.text = task
        for c in (cell_m, cell_t):
            set_cell_margins(c, top=100, bottom=100, left=150, right=150)
            p = c.paragraphs[0]
            p.runs[0].font.name = "Times New Roman"
            p.runs[0].font.size = Pt(12)
        cell_m.paragraphs[0].runs[0].bold = True

    # II, NHIỆM VỤ CỦA TUẦN 8
    add_h1("II, Nhiệm vụ của tuần 8")
    add_body("- Tích hợp web shop: product/search/cart + visual search + try-on:")
    add_bullet("Thiết kế và kết nối luồng trải nghiệm người dùng khép kín: Xem sản phẩm -> Tìm kiếm bằng ảnh -> Ướm thử đồ ảo (Try-On) -> Thêm vào giỏ hàng (Cart) -> Đặt hàng (Checkout).")
    add_bullet("Đưa tính năng Visual Search trực tiếp lên giao diện Web Shop (Header Search Bar và trang kết quả tìm kiếm).")
    add_bullet("Đóng gói bản thử nghiệm tích hợp toàn diện (Integrated MVP), đảm bảo 3 tầng Client React, Backend Java và AI Gateway kết nối thông suốt.")
    add_body("- End-to-end product -> try-on workflow & Catalog v2:")
    add_bullet("Xây dựng nút hành động Ướm thử trực tiếp trên trang chi tiết sản phẩm (ProductDetail) và truyền dữ liệu nguyên vẹn sang phòng thử đồ (FittingStudio).")
    add_bullet("Bổ sung nút Thêm vào giỏ hàng trực tiếp từ khung kết quả thử đồ (ResultViewer) giúp khách hàng mua ngay trang phục vừa ướm thử.")
    add_bullet("Chuẩn hóa kho dữ liệu Catalog v2: Bóc tách ảnh trang phục sạch cho mô hình CatVTON và tạo vector crop cục bộ trong Qdrant images_v2.")
    add_bullet("Đo đạc phân rã độ trễ thực tế của pipeline AI trên CPU, xác lập chỉ số SLA p95 thực tế của hệ thống.")

    # III, TÍCH HỢP WEB SHOP ĐA PHƯƠNG THỨC: LUỒNG END-TO-END PRODUCT -> TRY-ON -> CART
    add_h1("III, Tích hợp Web Shop đa phương thức: Luồng End-to-End Product -> Try-On -> Cart")
    add_h2("1, Mô hình kiến trúc tích hợp hệ thống (Integrated MVP Architecture)")
    add_h3("a, Mô hình kiến trúc 4 tầng phân tán thực tế")
    add_body(
        "Hệ thống Integrated MVP được thiết kế theo mô hình kiến trúc 4 tầng phân tán liên thông, "
        "kết nối chặt chẽ giữa nghiệp vụ thương mại điện tử truyền thống và các công nghệ AI tạo sinh đa phương thức:"
    )
    add_bullet("Giao diện người dùng (Client Tier - React Vite): ", prefix="+) ", bold_words="Tầng 1:")
    add_body(
        "Xây dựng bằng React 18, Tailwind CSS, Lucide Icons và TanStack React Query. "
        "Đảm nhận toàn bộ giao diện trải nghiệm mua sắm: danh mục Catalog, trang chi tiết ProductDetail, "
        "phòng ướm thử FittingStudio, giỏ hàng CartDrawer, trang tìm kiếm SearchResult và bảng quản trị Admin.",
        bold_prefix="   "
    )
    add_bullet("Lõi nghiệp vụ & Lưu trữ dữ liệu (Core Business Tier - Spring Boot 3): ", prefix="+) ", bold_words="Tầng 2:")
    add_body(
        "Backend Java (cổng 8080) quản lý toàn bộ thực thể nghiệp vụ: danh mục sản phẩm, biến thể size/màu, "
        "tồn kho kho hàng, giỏ hàng và đặt hàng. Cơ sở dữ liệu PostgreSQL 16 lưu trữ dữ liệu quan hệ và metadata AI; "
        "kho lưu trữ MinIO S3 (cổng 9000) lưu trữ toàn bộ ảnh gốc sản phẩm và ảnh thử đồ.",
        bold_prefix="   "
    )
    add_bullet("Cổng AI trung gian (AI Gateway Tier - FastAPI Python): ", prefix="+) ", bold_words="Tầng 3:")
    add_body(
        "Máy chủ AI viết bằng Python FastAPI (cổng 8000), đảm nhận 2 nhiệm vụ cốt lõi: "
        "(1) Thực thi pipeline tìm kiếm Visual Search (YOLOv8n ONNX crop detection + FashionCLIP embedding + Qdrant vector search); "
        "(2) Đóng vai trò Gateway trung chuyển ảnh thử đồ sang máy chủ GPU.",
        bold_prefix="   "
    )
    add_bullet("Máy chủ suy diễn GPU (GPU Inference Tier - CatVTON): ", prefix="+) ", bold_words="Tầng 4:")
    add_body(
        "Máy chủ GPU NVIDIA Tesla T4 (16GB VRAM) thực thi mô hình CatVTON 20 bước DPM++ Karras "
        "để thực hiện ghép trang phục lên người mẫu với độ phân giải 768×1024 pixel, trả ảnh kết quả về cho web.",
        bold_prefix="   "
    )

    add_h3("b, Đặc tả luồng dữ liệu nghiệp vụ End-to-End (5 bước liên hoàn)")
    add_body("Quy trình người dùng trải nghiệm mua sắm và ướm thử đồ ảo diễn ra khép kín qua 5 bước:")
    add_bullet("Người dùng truy cập trang chủ hoặc thanh tìm kiếm, tải lên một ảnh trang phục bất kỳ (ảnh chụp ngoài đời). Pipeline AI tự động phát hiện, cắt vùng trang phục mục tiêu và tìm ra các sản phẩm tương tự trong shop catalog.", prefix="1. ", bold_words="Tìm kiếm bằng ảnh (Visual Search):")
    add_bullet("Người dùng nhấp vào một sản phẩm ưng ý trong danh sách tìm kiếm để chuyển đến trang chi tiết (ProductDetail.jsx), xem mô tả, chất liệu, chọn size và bảng màu.", prefix="2. ", bold_words="Xem chi tiết sản phẩm (Product Detail):")
    add_bullet("Người dùng nhấp nút 'Ướm thử trang phục'. Hệ thống tự động chuyển sang trang /try-on (FittingStudio.jsx), mang theo thông tin và hình ảnh chiếc áo đang xem. Người dùng chọn người mẫu mẫu sẵn hoặc tải ảnh cá nhân, bấm 'Ướm Thử Ngay' để AI tạo ảnh mặc thử.", prefix="3. ", bold_words="Thử đồ ảo trực tiếp (Virtual Try-On):")
    add_bullet("Ngay trên khung hiển thị kết quả thử đồ (ResultViewer.jsx), người dùng thấy ảnh mặc đẹp và bấm nút 'Thêm vào giỏ'. Sản phẩm tự động được nạp vào CartDrawer kèm size và màu sắc đã chọn.", prefix="4. ", bold_words="Đưa vào giỏ hàng từ kết quả thử (Add to Cart):")
    add_bullet("Người dùng mở giỏ hàng, bấm 'Thanh toán' (Checkout.jsx), điền địa chỉ giao hàng và xác nhận đơn hàng COD. Hệ thống Java ghi nhận đơn hàng, tự động trừ số lượng tồn kho và thông báo 'Đặt hàng thành công'.", prefix="5. ", bold_words="Đặt hàng và Trừ tồn kho (Checkout):")

    add_h2("2, Chi tiết các module tích hợp trên Web Shop")
    add_h3("a, Module Product & Chi tiết sản phẩm kết nối Thử đồ")
    add_body(
        "Tại file ProductDetail.jsx, hệ thống thiết lập hàm điều hướng chuyên biệt handleLaunchTryOn(). "
        "Khi người dùng click nút 'Ướm thử trang phục', router React điều hướng sang /try-on đồng thời truyền "
        "toàn bộ đối tượng sản phẩm qua Router State: navigate('/try-on', { state: { selectedGarment: product } }). "
        "Cơ chế này giúp loại bỏ hoàn toàn thao tác thủ công người dùng phải tải ảnh áo về máy rồi mới upload lên phòng thử đồ."
    )

    add_h3("b, Module Phòng thử đồ ảo (Fitting Studio) và nút Thêm vào giỏ từ kết quả")
    add_body(
        "Tại component FittingStudio.jsx, hệ thống khởi tạo state selectedGarment nhận trực tiếp từ initialGarment. "
        "Sau khi nhận kết quả ảnh sinh từ CatVTON thông qua requestTryOn(), ResultViewer.jsx hiển thị ảnh kết quả "
        "kèm nút hành động 'Thêm vào giỏ hàng' kết nối với hàm handleAddToCartResult(). "
        "Hàm này gọi trực tiếp useCart().addToCart(selectedGarment, 'M', color, 1, true), tự động bật thanh trượt "
        "CartDrawer để khách hàng sẵn sàng tiến hành thanh toán."
    )

    add_h3("c, Module Giỏ hàng (Cart) và Đặt hàng (Checkout)")
    add_body(
        "Module giỏ hàng hoạt động xuyên suốt thông qua React Context (CartContext.jsx), lưu trữ đồng bộ trạng thái "
        "giỏ hàng vào LocalStorage. Tại trang Checkout.jsx, người dùng xác nhận thông tin và gửi yêu cầu đặt hàng đến "
        "API POST /visual-search/v1/orders/checkout của Spring Boot. "
        "Hệ thống Java thực hiện kiểm tra tính hợp lệ của Token JWT, khóa bản ghi sản phẩm trong cơ sở dữ liệu để trừ tồn kho, "
        "tính toán tổng tiền thanh toán và trả về mã đơn hàng định danh orderNumber."
    )

    add_h3("d, Bảng tổng hợp các API E-commerce & Tích hợp đã kiểm thử thành công")
    add_body("Bảng danh mục các endpoint API cốt lõi phục vụ hệ sinh thái Integrated MVP:")

    table2 = doc.add_table(rows=7, cols=4)
    table2.alignment = WD_TABLE_ALIGNMENT.CENTER
    set_table_borders(table2, color="999999", sz="4")

    headers2 = ["Tầng dịch vụ", "Phương thức & Endpoint", "Chức năng nghiệp vụ", "Trạng thái kiểm thử"]
    for col_idx, h_text in enumerate(headers2):
        cell = table2.cell(0, col_idx)
        cell.text = h_text
        set_cell_background(cell, "EAEAEA")
        p = cell.paragraphs[0]
        p.runs[0].bold = True
        p.runs[0].font.name = "Times New Roman"
        p.runs[0].font.size = Pt(11)
        set_cell_margins(cell, top=100, bottom=100, left=100, right=100)

    t2_data = [
        ("Backend Java", "GET /visual-search/v1/categories", "Lấy danh mục sản phẩm (upper, lower, dress, outerwear)", "200 OK (Đạt)"),
        ("Backend Java", "GET /visual-search/v1/products/{id}", "Lấy chi tiết sản phẩm, bảng màu, size, tồn kho", "200 OK (Đạt)"),
        ("Backend Java", "POST /visual-search/v1/orders/checkout", "Đặt hàng, tạo đơn hàng mới, tự động trừ tồn kho", "200 OK (Đạt)"),
        ("Backend Java", "POST /visual-search/v1/tryon", "Tiếp nhận ảnh người + áo, lưu MinIO, điều phối VTON", "200 OK (Đạt)"),
        ("Backend AI", "POST /api/v1/search/by-image", "Crop-based Visual Search bằng YOLOv8n ONNX + Re-rank", "200 OK (Đạt)"),
        ("GPU Kaggle", "POST /api/tryon", "Suy luận CatVTON 20 bước DPM++ Karras trên GPU Tesla T4", "200 OK (Đạt)")
    ]

    for row_idx, row_vals in enumerate(t2_data, start=1):
        for col_idx, text_val in enumerate(row_vals):
            cell = table2.cell(row_idx, col_idx)
            cell.text = text_val
            set_cell_margins(cell, top=80, bottom=80, left=100, right=100)
            p = cell.paragraphs[0]
            p.runs[0].font.name = "Times New Roman"
            p.runs[0].font.size = Pt(11)
            if col_idx == 3:
                p.runs[0].bold = True

    # IV, NÂNG CẤP VISUAL SEARCH (CROP-BASED V2) VÀ CHUẨN HÓA CATALOG V2
    add_h1("IV, Nâng cấp Visual Search (Crop-based V2) và Chuẩn hóa Catalog v2")
    add_h2("1, Nâng cấp Visual Search bằng YOLOv8n ONNX và Qdrant images_v2")
    add_body(
        "Ở phiên bản V1, Visual Search thực hiện trích xuất vector đặc trưng trên toàn bức ảnh (Global Image Feature), "
        "dẫn đến 3 nhược điểm lớn: (1) Nhiễu phông nền ngoại cảnh; (2) Thiên kiến tư thế và màu da người mẫu; (3) Trộn lẫn nhiều trang phục trong cùng một bức ảnh set đồ. "
        "Trong Tuần 8, nhóm đã hoàn thành việc tái cấu trúc toàn diện module tìm kiếm ảnh:"
    )
    add_bullet("Tích hợp mô hình YOLOv8n ONNX Runtime (CPU-only, dung lượng 11.71 MB) tại module app/detector/garment_detector.py. Ánh xạ 46 lớp của bộ dữ liệu Fashionpedia, bóc tách chính xác áo khoác ngoài (jacket, coat) và áo mặc trong (shirt, top, sweater) nhằm giải quyết bài toán đồ mặc nhiều lớp (Layering).", prefix="+) ", bold_words="Bộ phát hiện trang phục cục bộ:")
    add_bullet("Mỗi Bounding Box phát hiện được tự động mở rộng viền đệm thêm 10% mỗi cạnh (PADDING_RATIO = 0.10), bảo toàn trọn vẹn viền cổ áo và gấu quần khỏi bị chém lẹm trước khi đưa vào mô hình FashionCLIP.", prefix="+) ", bold_words="Đệm viền chống lẹm biên:")
    add_bullet("Bổ sung tham số targetCategory trong request và hàm detect_target(). Nếu người dùng chọn tìm kiếm danh mục cụ thể (ví dụ: chỉ tìm quần), hệ thống tự động ưu tiên trích xuất đúng món đồ người dùng mong muốn, loại bỏ hoàn toàn nhược điểm chọn nhầm áo của cơ chế chọn theo diện tích cũ.", prefix="+) ", bold_words="Khử thiên kiến diện tích (Target-aware Detection):")
    add_bullet("Điều chỉnh công thức tái xếp hạng sang tỉ trọng cân bằng: Score = 0.50 × NormCos + 0.40 × AttrOverlap + 0.10 × LabelBonus. Nâng tỉ trọng tương đồng thị giác lên 50% giúp hạn chế rủi ro lan truyền lỗi khi thuộc tính do AI dự đoán gặp sai sót.", prefix="+) ", bold_words="Tái cân bằng bộ trọng số Hybrid Re-ranking:")

    add_h2("2, Chuẩn hóa dữ liệu Catalog v2")
    add_body(
        "Để đáp ứng đồng thời cả 2 bài toán tìm kiếm thị giác và thử đồ ảo, kho dữ liệu sản phẩm được chuẩn hóa lên phiên bản Catalog v2:"
    )
    add_bullet("Cấu trúc ảnh kép đối xứng: Mỗi sản phẩm catalog được chuẩn bị ảnh chụp tĩnh trên nền trắng trơn (dành cho bộ nạp CatVTON để sinh mặt nạ chuẩn xác nhất) và các vùng crop chi tiết từng món trang phục.", prefix="+) ")
    add_bullet("Mã hóa định danh Point ID hai chiều trong Qdrant: Hệ thống áp dụng quy tắc point_id = image_id × 100 + box_index. Thuật toán này hỗ trợ giải mã ngược O(1) về mã sản phẩm gốc mà không cần truy vấn bảng phụ, đồng thời cho phép 1 sản phẩm lưu trữ tối đa 100 vùng crop độc lập trong collection images_v2.", prefix="+) ")
    add_bullet("Kịch bản di chuyển dữ liệu tự động (reindex_v2.py): Cung cấp script chạy ngầm hỗ trợ quét toàn bộ sản phẩm INDEXED trong cơ sở dữ liệu, tự động cắt ảnh, trích xuất đặc trưng FashionCLIP và nạp mẻ (batch upsert) vào Qdrant với cơ chế an toàn idempotent.", prefix="+) ")

    add_h2("3, Đo đạc phân rã độ trễ thực tế trên CPU (Latency Breakdown)")
    add_body(
        "Nhóm đã thực hiện đo đạc thực nghiệm phân rã thời gian xử lý trực tiếp trên CPU của máy tính "
        "(Cấu hình phần cứng: AMD Ryzen 7 8840HS, 8 nhân 16 luồng, 16GB RAM) qua 10 lượt suy luận liên tiếp với ảnh mẫu model-1.jpg. "
        "Dưới đây là kết quả đo lường thực tế từng khâu:"
    )

    table3 = doc.add_table(rows=8, cols=6)
    table3.alignment = WD_TABLE_ALIGNMENT.CENTER
    set_table_borders(table3, color="999999", sz="4")

    headers3 = ["Khâu xử lý trong Pipeline AI", "Mô hình / Kỹ thuật", "Mean (ms)", "p50 (ms)", "p95 (ms)", "Max (ms)"]
    for col_idx, h_text in enumerate(headers3):
        cell = table3.cell(0, col_idx)
        cell.text = h_text
        set_cell_background(cell, "EAEAEA")
        p = cell.paragraphs[0]
        p.runs[0].bold = True
        p.runs[0].font.name = "Times New Roman"
        p.runs[0].font.size = Pt(11)
        set_cell_margins(cell, top=100, bottom=100, left=100, right=100)

    t3_data = [
        ("1. Tiếp nhận & Giải mã ảnh", "Pillow / BytesIO Decode", "7.26", "7.11", "8.94", "9.65"),
        ("2. Object Detection", "YOLOv8n ONNX (CPU FP32, 640px)", "68.60", "67.50", "78.65", "80.30"),
        ("3. Padding 10% & Cắt ảnh", "NumPy Array / PIL Crop", "0.36", "0.34", "0.47", "0.62"),
        ("4. Trích xuất vector đặc trưng", "FashionCLIP ViT-B/32 (PyTorch CPU)", "71.83", "71.70", "118.88", "121.40"),
        ("5. Tìm kiếm Vector Top-200", "Qdrant Cosine Similarity", "0.12", "0.07", "0.10", "2.19"),
        ("6. Gom nhóm & Hybrid Re-rank", "NormCos + AttrOverlap + Bonus", "0.21", "0.21", "0.23", "0.40"),
        ("TỔNG PIPELINE LÕI AI (Inference)", "YOLOv8n + FashionCLIP trên CPU", "148.38", "145.60", "184.45", "188.10")
    ]

    for row_idx, row_vals in enumerate(t3_data, start=1):
        for col_idx, text_val in enumerate(row_vals):
            cell = table3.cell(row_idx, col_idx)
            cell.text = text_val
            set_cell_margins(cell, top=80, bottom=80, left=100, right=100)
            p = cell.paragraphs[0]
            p.runs[0].font.name = "Times New Roman"
            p.runs[0].font.size = Pt(11)
            if row_idx == 7:
                p.runs[0].bold = True

    add_body(
        "Nhận xét về độ trễ và cam kết SLA: Thời gian suy luận trung bình của toàn bộ lõi AI trên CPU đạt 145.60 ms, "
        "tiệm cận ngưỡng cam kết SLA p95 ≤ 150 ms. Trong các thời điểm tải đỉnh, p95 đạt 184.45 ms do khâu trích xuất đặc trưng của Vision Transformer. "
        "Khi tính toán thêm độ trễ mạng và cơ sở dữ liệu (tải ảnh MinIO ~30ms, truy vấn PostgreSQL ~15ms, hop mạng Java -> Python ~8ms), "
        "tổng độ trễ End-to-End từ góc độ người dùng (User-facing E2E) dao động trong khoảng 170 – 210 ms. "
        "Để tối ưu hóa sâu hơn cho các tuần tiếp theo, nhóm đặt lộ trình áp dụng kỹ thuật ONNX Dynamic INT8 Quantization "
        "nhằm đưa thời gian suy luận YOLO xuống dưới 30 ms."
    )

    # V, NHẬN XÉT, ĐÁNH GIÁ CHẤT LƯỢNG VÀ KẾ HOẠCH TUẦN TIẾP THEO
    add_h1("V, Nhận xét, Đánh giá chất lượng và Kế hoạch tuần tiếp theo")
    add_h2("1, Đánh giá kết quả đạt được của Integrated MVP")
    add_bullet("Hoàn thành mục tiêu kết nối liên thông: Đã xóa bỏ ranh giới rời rạc giữa các phân hệ. Người dùng có thể trải nghiệm mua sắm mượt mà từ lúc tìm đồ bằng ảnh cho đến khi mặc thử đồ ảo và đặt hàng thành công.", prefix=" - ")
    add_bullet("Cải thiện năng lực tìm kiếm bằng ảnh: Việc chuyển sang kiến trúc Crop-based V2 giúp loại bỏ triệt để nhiễu phông cảnh đời thường và giải quyết bài toán đồ mặc nhiều lớp.", prefix=" - ")
    add_bullet("Tính sẵn sàng cao của mã nguồn: Toàn bộ mã nguồn nâng cấp đã được kiểm thử tính tương thích, đóng gói cấu hình và push lên nhánh feature/crop-based-image-search trên GitHub để phục vụ nghiệm thu chéo.", prefix=" - ")

    add_h2("2, Các giới hạn kỹ thuật còn tồn tại")
    add_bullet("Độ trễ VTON phụ thuộc vào hạ tầng GPU: Quá trình khử nhiễu CatVTON 20 bước trên GPU Tesla T4 mất khoảng 50 - 55 giây, cần bổ sung cơ chế xử lý hàng đợi bất đồng bộ (Asynchronous Task Queue qua Celery/Redis) và thông báo qua WebSocket thay vì giữ kết nối HTTP chờ.", prefix=" - ")
    add_bullet("Mặt nạ thử đồ tự động: Với các trang phục có kiểu dáng xẻ tà, cổ áo khoét sâu hoặc dáng bất đối xứng, AutoMasker đôi khi tạo biên mặt nạ chưa hoàn hảo, gây lem màu nhẹ tại ranh giới trang phục.", prefix=" - ")

    add_h2("3, Kế hoạch công việc Tuần 9")
    add_bullet("Chạy thực nghiệm kiểm thử diện rộng (Ablation Study 6 cấu hình) trên tập 400 ảnh chuẩn (Tập A Catalog, Tập B Lookbook, Tập C In-The-Wild) để ghi nhận bảng Recall@K chính thức.", prefix=" - ")
    add_bullet("Triển khai hạ tầng hàng đợi bất đồng bộ cho tác vụ Thử đồ ảo (Try-On Background Worker), hiển thị thanh tiến trình trực quan trên giao diện người dùng.", prefix=" - ")
    add_bullet("Tổng hợp toàn bộ minh chứng từ W01 đến W08, hoàn thiện bản đồ án tốt nghiệp chính thức và chuẩn bị bài trình bày trước hội đồng chuyên môn.", prefix=" - ")

    doc.save(output_path)
    print(f"Báo cáo Tuần 8 (.docx) đã được tạo thành công tại: {output_path}")

if __name__ == "__main__":
    repo_root = Path(__file__).resolve().parents[1]
    out_file = str(repo_root / "Báo cáo tuần 8.docx")
    build_w08_docx(out_file)

    # Đồng thời lưu 1 bản vào Evidence/W08 nếu thư mục tồn tại
    ev_dir = str(repo_root / "Evidence" / "W08")
    os.makedirs(ev_dir, exist_ok=True)
    ev_file = os.path.join(ev_dir, "Báo cáo tuần 8.docx")
    shutil.copy2(out_file, ev_file)
    print(f"Đã sao chép 1 bản sang: {ev_file}")
