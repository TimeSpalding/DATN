import os
import logging
import httpx

from fastapi import APIRouter, File, UploadFile, Form, HTTPException
from fastapi.responses import Response

from app.security.file_validator import validate_and_sanitize_upload

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/tryon", tags=["Try-On"])

# URL của Kaggle AI Service (qua ngrok), đọc từ env
CATVTON_SERVICE_URL = os.environ.get(
    "CATVTON_SERVICE_URL",
    "https://aspire-traps-deserving.ngrok-free.dev/api/tryon"
)

# Timeout dài vì CatVTON xử lý ~50-60s trên GPU Tesla T4
CATVTON_TIMEOUT_SECONDS = int(os.environ.get("CATVTON_TIMEOUT_SECONDS", "180"))
TRYON_MAX_UPLOAD_BYTES = int(os.environ.get("TRYON_MAX_IMAGE_SIZE_BYTES", str(10 * 1024 * 1024)))


def _sanitize_log_value(value: str | None) -> str:
    if not value:
        return "unknown"
    return value.replace("\r", "_").replace("\n", "_").replace("\t", "_")


@router.post("")
async def try_on(
    person_image: UploadFile = File(..., description="Ảnh người mẫu"),
    cloth_image: UploadFile = File(..., description="Ảnh trang phục"),
    category: str = Form("overall", description="Loại trang phục: upper | lower | overall"),
    seed: int = Form(42, description="Seed cố định giúp tái lập kết quả (-1 để dùng ngẫu nhiên)"),
    steps: int = Form(12, description="Số bước khử nhiễu UNet (mặc định 12 từ kết quả ablation W08; hỗ trợ 12-50)"),
    guidance_scale: float = Form(2.5, description="Hệ số Classifier-Free Guidance (mặc định 2.5 cân bằng tốc độ và giữ nền)"),
    mask_mode: str = Form("baseline", description="Chế độ mặt nạ: baseline (mặc định giữ phom áo) | refined (bảo vệ quần tối/túi xách)"),
):
    """
    Nhận ảnh người + ảnh trang phục, kiểm duyệt bảo mật và làm sạch EXIF/metadata,
    forward sang Kaggle CatVTON service, trả về ảnh kết quả thử đồ dạng binary PNG.
    """
    valid_categories = {"upper", "lower", "overall"}
    if category not in valid_categories:
        raise HTTPException(status_code=400, detail=f"category phải là một trong: {valid_categories}")
    if mask_mode not in {"refined", "baseline"}:
        raise HTTPException(status_code=400, detail="mask_mode phải là refined hoặc baseline")

    validated_person = await validate_and_sanitize_upload(person_image, max_size_bytes=TRYON_MAX_UPLOAD_BYTES)
    validated_cloth = await validate_and_sanitize_upload(cloth_image, max_size_bytes=TRYON_MAX_UPLOAD_BYTES)

    logger.info(
        "[TryOn] Nhận request đã kiểm duyệt: person=%s (%dx%d), cloth=%s (%dx%d), category=%s, seed=%s, steps=%s, cfg=%s, mask=%s",
        _sanitize_log_value(validated_person.sanitized_filename),
        validated_person.width,
        validated_person.height,
        _sanitize_log_value(validated_cloth.sanitized_filename),
        validated_cloth.width,
        validated_cloth.height,
        category,
        seed,
        steps,
        guidance_scale,
        mask_mode,
    )
    logger.info(f"[TryOn] Đang forward sang CatVTON service: {CATVTON_SERVICE_URL}")

    try:
        async with httpx.AsyncClient(timeout=CATVTON_TIMEOUT_SECONDS) as client:
            response = await client.post(
                CATVTON_SERVICE_URL,
                headers={"ngrok-skip-browser-warning": "69420"},
                files={
                    "person_image": (
                        "person" + validated_person.canonical_extension,
                        validated_person.sanitized_bytes,
                        validated_person.detected_mime_type,
                    ),
                    "cloth_image": (
                        "cloth" + validated_cloth.canonical_extension,
                        validated_cloth.sanitized_bytes,
                        validated_cloth.detected_mime_type,
                    ),
                },
                data={
                    "category": category,
                    "seed": str(seed),
                    "steps": str(steps),
                    "guidance_scale": str(guidance_scale),
                    "mask_mode": mask_mode,
                },
            )

        if response.status_code != 200:
            logger.error(f"[TryOn] CatVTON service trả lỗi: status={response.status_code}")
            raise HTTPException(
                status_code=502,
                detail=f"CatVTON AI service trả lỗi (HTTP {response.status_code}). "
                       "Kiểm tra Kaggle notebook còn đang chạy không."
            )

        content_type = response.headers.get("content-type", "image/png")
        logger.info(f"[TryOn] CatVTON xử lý thành công, content-type={content_type}")

        # Chuyển tiếp các header đo lường hiệu năng GPU (nếu máy chủ Kaggle cung cấp)
        forwarded_headers = {}
        for header_name in (
            "X-Cold-Start-Sec",
            "X-Preprocess-Time-Sec",
            "X-Inference-Time-Sec",
            "X-Postprocess-Time-Sec",
            "X-Internal-Total-Sec",
            "X-Peak-VRAM-GB",
            "X-Weight-Precision",
            "X-Inference-Steps",
            "X-Seed",
            "X-Mask-Mode",
            "X-Guidance-Scale",
        ):
            if header_name in response.headers:
                forwarded_headers[header_name] = response.headers[header_name]

        # Trả về raw image bytes để Java backend upload lên MinIO
        return Response(content=response.content, media_type="image/png", headers=forwarded_headers)

    except httpx.TimeoutException:
        logger.error(f"[TryOn] Timeout sau {CATVTON_TIMEOUT_SECONDS}s khi gọi CatVTON")
        raise HTTPException(
            status_code=504,
            detail=f"CatVTON AI service timeout sau {CATVTON_TIMEOUT_SECONDS}s. "
                   "Model đang bận hoặc Kaggle session đã hết."
        )
    except httpx.RequestError as e:
        logger.error(f"[TryOn] Không kết nối được CatVTON: {e}")
        raise HTTPException(
            status_code=503,
            detail="Không thể kết nối đến CatVTON AI service. Kiểm tra ngrok URL còn hoạt động không."
        )
