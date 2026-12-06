import logging
import os
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import Response

from app.config.setting import is_forbidden_catvton_host
from app.security.file_validator import validate_and_sanitize_upload

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/tryon", tags=["Try-On"])

# Timeout dài vì CatVTON xử lý ~50-60s trên GPU Tesla T4
_INITIAL_CATVTON_SERVICE_URL = os.environ.get("CATVTON_SERVICE_URL", "").strip()
CATVTON_SERVICE_URL = _INITIAL_CATVTON_SERVICE_URL
CATVTON_TIMEOUT_SECONDS = int(os.environ.get("CATVTON_TIMEOUT_SECONDS", "180"))
TRYON_MAX_UPLOAD_BYTES = int(os.environ.get("TRYON_MAX_IMAGE_SIZE_BYTES", str(10 * 1024 * 1024)))


def _sanitize_log_value(value: str | None) -> str:
    if not value:
        return "unknown"
    return value.replace("\r", "_").replace("\n", "_").replace("\t", "_")


def _resolve_catvton_service_url() -> str:
    if CATVTON_SERVICE_URL != _INITIAL_CATVTON_SERVICE_URL:
        raw_url = (CATVTON_SERVICE_URL or "").strip()
    else:
        raw_url = os.environ.get("CATVTON_SERVICE_URL", CATVTON_SERVICE_URL or "").strip()

    if not raw_url:
        raise HTTPException(
            status_code=503,
            detail="CatVTON AI service is not configured (CATVTON_SERVICE_URL is unset).",
        )

    parsed = urlparse(raw_url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise HTTPException(
            status_code=502,
            detail="CatVTON AI service URL has an invalid scheme or host.",
        )

    if is_forbidden_catvton_host(parsed.hostname):
        raise HTTPException(
            status_code=503,
            detail="CatVTON AI service URL uses an unconfigured placeholder or disallowed host.",
        )

    return raw_url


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
    forward sang CatVTON service, trả về ảnh kết quả thử đồ dạng binary PNG.
    """
    valid_categories = {"upper", "lower", "overall"}
    if category not in valid_categories:
        raise HTTPException(status_code=400, detail=f"category phải là một trong: {valid_categories}")
    if mask_mode not in {"refined", "baseline"}:
        raise HTTPException(status_code=400, detail="mask_mode phải là refined hoặc baseline")

    validated_person = await validate_and_sanitize_upload(person_image, max_size_bytes=TRYON_MAX_UPLOAD_BYTES)
    validated_cloth = await validate_and_sanitize_upload(cloth_image, max_size_bytes=TRYON_MAX_UPLOAD_BYTES)

    catvton_url = _resolve_catvton_service_url()
    parsed_url = urlparse(catvton_url)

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
    logger.info("[TryOn] Đang forward sang CatVTON service: %s://%s", parsed_url.scheme, parsed_url.netloc)

    forward_headers = {}
    if parsed_url.hostname and "ngrok" in parsed_url.hostname.lower():
        forward_headers["ngrok-skip-browser-warning"] = "69420"

    try:
        async with httpx.AsyncClient(timeout=CATVTON_TIMEOUT_SECONDS) as client:
            response = await client.post(
                catvton_url,
                headers=forward_headers,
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
            logger.error("[TryOn] CatVTON service trả lỗi: status=%s", response.status_code)
            raise HTTPException(
                status_code=502,
                detail=f"CatVTON AI service trả lỗi (HTTP {response.status_code}).",
            )

        content_type = response.headers.get("content-type", "image/png")
        logger.info("[TryOn] CatVTON xử lý thành công, content-type=%s", content_type)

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
            "X-V3-Status",
        ):
            if header_name in response.headers:
                forwarded_headers[header_name] = response.headers[header_name]

        return Response(content=response.content, media_type="image/png", headers=forwarded_headers)

    except httpx.TimeoutException:
        logger.error("[TryOn] Timeout sau %ss khi gọi CatVTON", CATVTON_TIMEOUT_SECONDS)
        raise HTTPException(
            status_code=504,
            detail=f"CatVTON AI service timeout sau {CATVTON_TIMEOUT_SECONDS}s.",
        )
    except httpx.RequestError as e:
        logger.error("[TryOn] Không kết nối được CatVTON: %s", e)
        raise HTTPException(
            status_code=503,
            detail="Không thể kết nối đến CatVTON AI service.",
        )
