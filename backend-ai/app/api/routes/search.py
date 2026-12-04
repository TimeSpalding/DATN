import json
import logging
import os
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, HTTPException, BackgroundTasks
from pydantic import BaseModel, Field

from app.embedding.clip_model import clip_model, NO_SLEEVE_NECK, expand_category_group
from app.detector.garment_detector import garment_detector, GarmentLabel
from app.qdrant.images_v2_client import images_v2_client

MAX_SEARCH_LIMIT = 500
MAX_PAGE_SIZE = 100
MAX_RERANK_WINDOW = 200

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/embeddings", tags=["Embeddings"])

# Các thuộc tính của ảnh query được dùng làm "thuộc tính mục tiêu" khi re-rank.
_IMG_ATTR_KEYS = ["category", "color", "pattern", "style", "sleeve", "neckline", "gender"]


class ImageEmbeddingRequest(BaseModel):
    type: str
    imageUrl: str | None = None
    storagePath: str | None = None
    mimeType: str | None = None
    imageId: int | None = None

class TextEmbeddingRequest(BaseModel):
    type: str
    text: str | None = None


class ComposedEmbeddingRequest(BaseModel):
    """
    Composed Image+Text search request.
    Phải cung cấp đúng 1 trong 2: storagePath (ảnh trên MinIO) hoặc imageEmbedding (vector 512 chiều đã tính sẵn).
    """
    storagePath: str | None = None          # Đường dẫn ảnh trên MinIO
    mimeType: str | None = None
    imageEmbedding: list[float] | None = None  # Vector ảnh sẵn (tối ưu: tránh tính lại)
    modificationText: str                   # Text mô tả điều chỉnh ("áo kẻ, màu xanh rêu")
    imageWeight: float = 0.6                # Trọng số cho ảnh (0–1); text nhận phần còn lại


class EmbeddingResponse(BaseModel):
    embedding: list[float]
    # Hard filter đẩy xuống Qdrant. Với /composed CHỈ chứa nhóm category lớn (top/bottom/...).
    filters: dict[str, list[str]] | None = None
    # Thuộc tính mục tiêu (ảnh + text ghi đè) để Java re-rank mềm. Chỉ /composed trả về.
    attributes: dict[str, list[str]] | None = None
    # Các key do TEXT điều chỉnh so với ảnh gốc -> Java cho trọng số cao hơn khi re-rank.
    textKeys: list[str] | None = None


def _image_attribute_filters(img_attrs: dict) -> dict[str, list[str]]:
    """
    Chuyển kết quả zero-shot của ảnh thành dict {key: [value]}.
    Zero-shot luôn chọn argmax nên quần/giày/mũ/túi vẫn bị gán sleeve/neckline vô nghĩa
    (vd. quần jean -> "ngắn tay"); những key này bị bỏ cho nhóm trang phục không có tay/cổ.
    """
    skip_sleeve_neck = img_attrs.get("category") in NO_SLEEVE_NECK
    result: dict[str, list[str]] = {}
    for key in _IMG_ATTR_KEYS:
        value = img_attrs.get(key)
        if not value:
            continue
        if skip_sleeve_neck and key in ("sleeve", "neckline"):
            continue
        result[key] = [value]
    return result


def _load_rgb_image_from_minio(storage_path: str):
    """Tải và giải mã ảnh an toàn từ MinIO (chặn path traversal & decompression bomb)."""
    import io
    from PIL import Image, ImageOps, UnidentifiedImageError
    from app.clients.minio_client import minio_client_wrapper
    from app.security.file_validator import MAX_IMAGE_HEIGHT, MAX_IMAGE_PIXELS, MAX_IMAGE_WIDTH

    Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
    try:
        image_bytes = minio_client_wrapper.download_image(storage_path)
        with Image.open(io.BytesIO(image_bytes)) as img:
            w, h = img.size
            if w <= 0 or h <= 0 or w > MAX_IMAGE_WIDTH or h > MAX_IMAGE_HEIGHT or (w * h) > MAX_IMAGE_PIXELS:
                raise HTTPException(status_code=400, detail=f"Image dimensions ({w}x{h}) exceed safe limits")
            img.load()
            return ImageOps.exif_transpose(img).convert("RGB")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except (Image.DecompressionBombError, UnidentifiedImageError, OSError) as exc:
        raise HTTPException(status_code=400, detail="Invalid or corrupted image file") from exc


@router.post("/image", response_model=EmbeddingResponse)
async def get_image_embedding(request: ImageEmbeddingRequest, background_tasks: BackgroundTasks):
    """
    Java backend calls this API with type="image" and the storagePath.
    We will download the image, compute the embedding, and trigger OCR in background.
    """
    logger.info(f"Received image embedding request for storagePath={request.storagePath}, imageId={request.imageId}")
    if not request.storagePath:
        raise HTTPException(status_code=400, detail="storagePath is required")

    try:
        pil_image = _load_rgb_image_from_minio(request.storagePath)

        embedding = clip_model.get_image_embedding(pil_image)

        # Zero-shot prediction toàn bộ thuộc tính của ảnh query.
        # Dùng cho Two-stage retrieval: Re-ranking (Soft filter) ở backend-java.
        # Không dùng làm Hard filter vì dễ bị false negative.
        attrs = clip_model.predict_all_attributes(embedding)
        filters = _image_attribute_filters(attrs)

        return {"embedding": embedding, "filters": filters if filters else None}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error computing image embedding: {e}")
        raise HTTPException(status_code=500, detail="Internal server error")

@router.post("/text", response_model=EmbeddingResponse)
async def get_text_embedding(request: TextEmbeddingRequest):
    """
    Java backend calls this API to get text embedding for semantic search.
    """
    logger.info(f"Received text embedding request for text='{request.text}'")
    if not request.text:
        raise HTTPException(status_code=400, detail="text is required")

    try:
        embedding = clip_model.get_text_embedding(request.text)
        filters = clip_model.extract_tags_from_text(request.text)
        if filters:
            logger.info(f"[Filter] Bóc tách được filter từ query: {filters}")

        # --- LLM Fallback (Tầng 2) ---
        # Chỉ kích hoạt khi Tầng 1 không bóc được danh mục cụ thể nào.
        # Điều này có nghĩa là người dùng đang tìm theo phong cách trừu tượng
        # (ví dụ: "old money", "đồ đi biển") chứ không phải loại đồ cụ thể.
        if not filters.get("category"):
            try:
                from app.services.llm_intent_parser import parse_fashion_intent
                llm_filters = await parse_fashion_intent(request.text)
                if llm_filters:
                    logger.info(f"[LLM Fallback] Bổ sung filter từ Gemini: {llm_filters}")
                    # Hợp nhất: LLM chỉ điền vào những key mà Tầng 1 chưa bóc được.
                    # Tầng 1 vẫn có quyền ưu tiên tuyệt đối (gender, color, etc).
                    for k, v in llm_filters.items():
                        if k not in filters:
                            filters[k] = v
            except Exception as e:
                # LLM lỗi thì im lặng, không ảnh hưởng đến kết quả Tầng 1
                logger.warning(f"[LLM Fallback] Bỏ qua do lỗi: {e}")

        return {"embedding": embedding, "filters": filters or None}
    except Exception as e:
        logger.error(f"Error computing text embedding: {e}")
        raise HTTPException(status_code=500, detail="Internal server error")



@router.post("/composed", response_model=EmbeddingResponse)
async def get_composed_embedding(request: ComposedEmbeddingRequest):
    """
    Composed Image+Text Search (CIR - Composed Image Retrieval), kiến trúc 2 tầng.

    Thuật toán:
      1. Lấy vector ảnh V_img (từ imageEmbedding có sẵn hoặc tải ảnh từ MinIO rồi encode).
      2. Lấy vector text V_text từ modificationText + bóc tách thuộc tính từ text.
      3. Trộn vector: V_composed = Normalize(w * V_img + (1-w) * V_text)
      4. Attribute Delta: key text có -> GHI ĐÈ lên ảnh; key ảnh mà text không nhắc -> GIỮ NGUYÊN.
         - Category: nếu text chỉ nói chung ("áo") mà category cụ thể của ảnh nằm trong nhóm đó
           thì giữ category cụ thể của ảnh.
         - sleeve/neckline bị bỏ với quần/chân váy/giày/mũ/túi (zero-shot gán nhãn vô nghĩa).
      5. Trả về:
         - embedding  : vector đã trộn
         - filters    : HARD filter cho Qdrant, CHỈ gồm nhóm category lớn (áo / quần / váy-đầm / ...)
         - attributes : thuộc tính mục tiêu đầy đủ để Java re-rank mềm
         - textKeys   : các key do text điều chỉnh (Java cho trọng số cao hơn)
    """
    import io, torch
    import torch.nn.functional as F
    from PIL import Image

    logger.info(
        "[Composed] storagePath=%s, has_precomputed=%s, text='%s', weight=%s",
        request.storagePath,
        request.imageEmbedding is not None,
        request.modificationText,
        request.imageWeight,
    )

    if not request.storagePath and not request.imageEmbedding:
        raise HTTPException(status_code=400, detail="Either storagePath or imageEmbedding must be provided")
    if not request.modificationText or not request.modificationText.strip():
        raise HTTPException(status_code=400, detail="modificationText is required")

    # Clamp weight vao [0, 1]
    w = max(0.0, min(1.0, request.imageWeight))

    try:
        # ── BƯỚC 1: Lấy vector ảnh ─────────────────────────────────────────────
        if request.imageEmbedding:
            # Java đã gửi kèm vector sẵn (ảnh đã indexed trong catalog)
            v_img = request.imageEmbedding
            img_attrs = clip_model.predict_all_attributes(v_img)
        else:
            # Tải ảnh từ MinIO rồi encode qua FashionCLIP
            pil_image = _load_rgb_image_from_minio(request.storagePath)
            v_img = clip_model.get_image_embedding(pil_image)
            img_attrs = clip_model.predict_all_attributes(v_img)

        # ── BƯỚC 2: Vector text + bóc tách filter rule-based ───────────────────
        v_text = clip_model.get_text_embedding(request.modificationText)
        text_filters = clip_model.extract_tags_from_text(request.modificationText)

        # LLM Fallback: chỉ bổ sung thuộc tính PHỤ. KHÔNG được đụng category —
        # text là phần chỉnh sửa, loại đồ phải lấy từ ảnh gốc (hoặc từ từ khoá rule-based).
        if not text_filters.get("category"):
            try:
                from app.services.llm_intent_parser import parse_fashion_intent
                llm_filters = await parse_fashion_intent(request.modificationText)
                if llm_filters:
                    logger.info("[Composed-LLM] Bổ sung filter từ Gemini: %s", llm_filters)
                    for k, v in llm_filters.items():
                        if k == "category":
                            continue
                        if k not in text_filters:
                            text_filters[k] = v
            except Exception as llm_err:
                logger.warning("[Composed-LLM] Bỏ qua do lỗi: %s", llm_err)

        # ── BƯỚC 3: Attribute Delta -> thuộc tính mục tiêu (soft) ───────────────
        attributes = _image_attribute_filters(img_attrs)   # nền: kiểu dáng gốc của ảnh
        text_keys: list[str] = []

        for key, vals in text_filters.items():
            if not vals:
                continue
            if key == "category":
                current = (attributes.get("category") or [None])[0]
                if current in vals:
                    # Text chỉ nói chung ("áo", "quần"...) và nhãn cụ thể của ảnh
                    # nằm trong nhóm đó -> giữ nhãn cụ thể của ảnh.
                    continue
            attributes[key] = vals
            text_keys.append(key)
            logger.debug("[Composed] Delta override: %s=%s", key, vals)

        # Text có thể đổi category sang loại không có tay/cổ (vd. áo -> quần):
        # bỏ sleeve/neckline thừa hưởng từ ảnh, trừ khi chính text nhắc tới.
        final_category = attributes.get("category") or []
        if final_category and all(c in NO_SLEEVE_NECK for c in final_category):
            for key in ("sleeve", "neckline"):
                if key not in text_keys:
                    attributes.pop(key, None)

        # ── BƯỚC 4: Xây Target Prompt từ thuộc tính đã merge ────────────────────
        def _build_target_prompt(attrs: dict) -> str:
            gender   = (attrs.get("gender")   or [None])[0] or ""
            style    = (attrs.get("style")    or [None])[0] or ""
            color    = (attrs.get("color")    or [None])[0] or ""
            pattern  = (attrs.get("pattern")  or [None])[0] or ""
            category = (attrs.get("category") or [None])[0] or "clothing"
            sleeve   = (attrs.get("sleeve")   or [None])[0] or ""
            neckline = (attrs.get("neckline") or [None])[0] or ""
            parts  = [p for p in [gender, style, color, pattern, category] if p]
            suffix = [p for p in [sleeve, neckline] if p]
            prompt = "a photo of a " + " ".join(parts)
            if suffix:
                prompt += " with " + " and ".join(suffix)
            return prompt

        target_prompt = _build_target_prompt(attributes)
        logger.info("[Composed] Target Prompt: '%s'", target_prompt)
        v_text_target = clip_model.get_text_embedding(target_prompt)

        # ── BƯỚC 5: Trộn vector với L2 normalize trước khi blend ────────────────
        t_img  = F.normalize(torch.tensor(v_img,         dtype=torch.float32).unsqueeze(0), dim=-1)
        t_text = F.normalize(torch.tensor(v_text_target, dtype=torch.float32).unsqueeze(0), dim=-1)
        v_composed_raw = w * t_img + (1.0 - w) * t_text
        v_composed = F.normalize(v_composed_raw, dim=-1).squeeze(0).tolist()

        logger.info("[Composed] Vector blended: w_img=%.2f, w_text=%.2f", w, 1.0 - w)

        # ── BƯỚC 6: Hard filter = nhóm category lớn; target_* cho Java re-rank ──
        hard_filters: dict[str, list[str]] = {}
        if attributes.get("category"):
            hard_filters["category"] = expand_category_group(attributes["category"])

        # Merge target attributes into filters with prefix so Java reads them without DTO change
        combined_filters: dict = dict(hard_filters)
        for k, v in attributes.items():
            combined_filters[f"target_{k}"] = v
        if text_keys:
            combined_filters["textKeys"] = text_keys

        logger.info(
            "[Composed] hard_filters=%s, attributes=%s, text_keys=%s",
            hard_filters, attributes, text_keys,
        )

        return {
            "embedding": v_composed,
            "filters": combined_filters or None,
            "attributes": attributes or None,
            "textKeys": text_keys or None,
        }

    except HTTPException:
        raise
    except Exception as err:
        logger.error("[Composed] Unexpected error: %s", err, exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error")

# ─── Router mới: /api/v1/search ──────────────────────────────────────────────
search_router = APIRouter(prefix="/api/v1/search", tags=["Search"])


def normalize_pagination(
    limit: int | None,
    offset: int | None,
    page_size: int | None,
    default_limit: int = 20,
) -> tuple[int, int, int]:
    raw_limit = default_limit if limit is None else int(limit)
    effective_limit = min(max(raw_limit, 1), MAX_SEARCH_LIMIT)
    safe_offset = max(0 if offset is None else int(offset), 0)
    if page_size is None:
        resolved_page_size = min(effective_limit, MAX_PAGE_SIZE)
    else:
        resolved_page_size = min(max(int(page_size), 1), MAX_PAGE_SIZE)
    return effective_limit, safe_offset, resolved_page_size


def _build_target_prompt_for_search(attrs: dict) -> str:
    gender = (attrs.get("gender") or [None])[0] or ""
    style = (attrs.get("style") or [None])[0] or ""
    color = (attrs.get("color") or [None])[0] or ""
    pattern = (attrs.get("pattern") or [None])[0] or ""
    category = (attrs.get("category") or [None])[0] or "clothing"
    sleeve = (attrs.get("sleeve") or [None])[0] or ""
    neckline = (attrs.get("neckline") or [None])[0] or ""
    parts = [p for p in [gender, style, color, pattern, category] if p]
    suffix = [p for p in [sleeve, neckline] if p]
    prompt = "a photo of a " + " ".join(parts)
    if suffix:
        prompt += " with " + " and ".join(suffix)
    return prompt


def _fetch_metadata_by_id_sync(candidate_ids: list[int]) -> dict[int, dict]:
    if not candidate_ids:
        return {}
    from sqlalchemy import select
    from app.clients.postgres_client import SessionLocal, ImageEntity as PgImageEntity

    db = SessionLocal()
    try:
        rows = db.execute(
            select(PgImageEntity.id, PgImageEntity.metadata_ai)
            .where(PgImageEntity.id.in_(candidate_ids))
            .where(PgImageEntity.is_deleted == False)
        ).fetchall()
    finally:
        db.close()
    return {int(r[0]): (r[1] if isinstance(r[1], dict) else {}) for r in rows if r[1]}


def composed_prepare_sync(
    storage_path: str | None,
    image_embedding: list[float] | None,
    modification_text: str,
    clip_model_obj=None,
    load_rgb_image_fn=None,
):
    active_clip = clip_model_obj or clip_model
    loader = load_rgb_image_fn or _load_rgb_image_from_minio

    if image_embedding:
        v_img = image_embedding
    else:
        pil_image = loader(storage_path)
        v_img = active_clip.get_image_embedding(pil_image)
    img_attrs = active_clip.predict_all_attributes(v_img)
    text_filters = active_clip.extract_tags_from_text(modification_text)
    return v_img, img_attrs, text_filters


def composed_rank_sync(
    v_img: list[float],
    img_attrs: dict,
    text_filters: dict,
    image_weight: float,
    excluded_image_id: int | None,
    effective_limit: int,
    offset: int,
    page_size: int,
    clip_model_obj=None,
) -> dict[str, Any]:
    import torch
    import torch.nn.functional as F
    from qdrant_client.http.models import FieldCondition, Filter, MatchAny
    from app.qdrant.client import qdrant_client_wrapper

    active_clip = clip_model_obj or clip_model
    w = max(0.0, min(1.0, float(image_weight)))
    attributes = _image_attribute_filters(img_attrs)
    text_keys: list[str] = []

    for key, vals in text_filters.items():
        if not vals:
            continue
        if key == "category":
            current = (attributes.get("category") or [None])[0]
            if current in vals:
                continue
        attributes[key] = vals
        text_keys.append(key)

    final_category = attributes.get("category") or []
    if final_category and all(c in NO_SLEEVE_NECK for c in final_category):
        for key in ("sleeve", "neckline"):
            if key not in text_keys:
                attributes.pop(key, None)

    target_prompt = _build_target_prompt_for_search(attributes)
    v_text_target = active_clip.get_text_embedding(target_prompt)

    t_img = F.normalize(torch.tensor(v_img, dtype=torch.float32).unsqueeze(0), dim=-1)
    t_text = F.normalize(torch.tensor(v_text_target, dtype=torch.float32).unsqueeze(0), dim=-1)
    v_composed = F.normalize(w * t_img + (1.0 - w) * t_text, dim=-1).squeeze(0).tolist()

    hard_category: list[str] = []
    if attributes.get("category"):
        hard_category = expand_category_group(attributes["category"])

    qdrant_filter = None
    if hard_category:
        qdrant_filter = Filter(must=[FieldCondition(key="category", match=MatchAny(any=hard_category))])

    rerank_window = min(effective_limit, MAX_RERANK_WINDOW)
    qdrant_hits = qdrant_client_wrapper.client.search(
        collection_name=qdrant_client_wrapper.collection_name,
        query_vector=v_composed,
        limit=rerank_window,
        query_filter=qdrant_filter,
        with_payload=False,
        with_vectors=False,
    )

    def _dedup(hits):
        seen: set[int] = set()
        ids: list[int] = []
        scores: dict[int, float] = {}
        for h in hits:
            hid = int(h.id)
            if (excluded_image_id is None or hid != excluded_image_id) and hid not in seen:
                seen.add(hid)
                ids.append(hid)
                scores[hid] = float(h.score)
        return ids, scores

    candidate_ids, cosine_scores = _dedup(qdrant_hits)
    if not candidate_ids and hard_category:
        qdrant_hits = qdrant_client_wrapper.client.search(
            collection_name=qdrant_client_wrapper.collection_name,
            query_vector=v_composed,
            limit=rerank_window,
            with_payload=False,
            with_vectors=False,
        )
        candidate_ids, cosine_scores = _dedup(qdrant_hits)

    if not candidate_ids:
        return {
            "results": [],
            "totalElements": 0,
            "offset": offset,
            "targetAttributes": attributes,
            "textKeys": text_keys,
        }

    metadata_by_id = _fetch_metadata_by_id_sync(candidate_ids)

    keys_to_match = ["category", "color", "pattern", "sleeve", "neckline", "style", "gender"]
    text_key_set = set(text_keys)
    weight_map = {}
    for k in keys_to_match:
        w_val = 3.0 if k in text_key_set else 1.0
        if k == "category":
            w_val = max(w_val, 2.0)
        weight_map[k] = w_val

    all_scores = list(cosine_scores.values())
    min_cos = min(all_scores) if all_scores else 0.0
    max_cos = max(all_scores) if all_scores else 1.0
    cos_range = (max_cos - min_cos) or 1e-6

    ranked: list[tuple[int, float]] = []
    for img_id in candidate_ids:
        cos = cosine_scores.get(img_id, 0.0)
        norm_cos = (cos - min_cos) / cos_range
        candidate_meta = metadata_by_id.get(img_id, {})
        total_w, matched_w, penalized = 0.0, 0.0, False

        for key in keys_to_match:
            q_vals = attributes.get(key)
            if not q_vals:
                continue
            kw = weight_map.get(key, 1.0)
            total_w += kw
            q_str = q_vals[0] if q_vals else None
            c_str = candidate_meta.get(key)
            if c_str is not None:
                if q_str and q_str.lower() == str(c_str).lower():
                    matched_w += kw
                elif key in text_key_set:
                    penalized = True

        weighted_overlap = matched_w / total_w if total_w > 0 else 0.0
        hybrid = 0.35 * norm_cos + 0.65 * weighted_overlap
        if penalized:
            hybrid *= 0.35
        ranked.append((img_id, hybrid))

    ranked.sort(key=lambda x: (-x[1], x[0]))
    total_elements = len(ranked)
    sliced = ranked[offset : offset + page_size] if offset < total_elements else []
    results = [{"imageId": i, "score": round(s, 6)} for i, s in sliced]
    return {
        "results": results,
        "totalElements": total_elements,
        "offset": offset,
        "targetAttributes": attributes,
        "textKeys": text_keys,
    }


def search_by_image_sync(
    storage_path: str | None,
    image_embedding: list[float] | None,
    effective_limit: int,
    offset: int,
    page_size: int,
    target_category: str | None = None,
    clip_model_obj=None,
    garment_detector_obj=None,
    images_v2_client_obj=None,
    load_rgb_image_fn=None,
) -> dict[str, Any]:
    from app.qdrant.client import qdrant_client_wrapper

    active_clip = clip_model_obj or clip_model
    active_detector = garment_detector_obj or garment_detector
    active_v2 = images_v2_client_obj or images_v2_client
    loader = load_rgb_image_fn or _load_rgb_image_from_minio

    pil_image = loader(storage_path) if storage_path else None
    enable_v2 = os.environ.get("ENABLE_IMAGES_V2", "true").lower() in ("true", "1", "yes")
    use_v2 = (pil_image is not None) and (not active_detector.is_stub) and enable_v2
    detected_label: str | None = None

    if use_v2:
        if target_category:
            garment = active_detector.detect_target(pil_image, target_category)
        else:
            garment = active_detector.detect_best(pil_image)
        detected_label = garment.label.value
        is_fallback_detect = (detected_label == "full")
        v_query = active_clip.get_image_embedding(garment.crop)
    else:
        v_query = image_embedding if image_embedding else active_clip.get_image_embedding(pil_image)
        is_fallback_detect = True

    img_attrs = active_clip.predict_all_attributes(v_query)
    query_filters = _image_attribute_filters(img_attrs)
    rerank_window = min(effective_limit, MAX_RERANK_WINDOW)

    v2_hits = None
    if use_v2 and not is_fallback_detect:
        v2_hits = active_v2.search(query_vector=v_query, limit=rerank_window, label_filter=None)
        min_expected = min(5, rerank_window)
        if not v2_hits or len(v2_hits) < min_expected:
            use_v2 = False

    if use_v2 and not is_fallback_detect and v2_hits:
        best_per_image: dict[int, tuple[float, dict]] = {}
        for raw_orig_id, score, payload in v2_hits:
            orig_id = int(raw_orig_id)
            prev_score, _ = best_per_image.get(orig_id, (-1.0, {}))
            if float(score) > prev_score:
                best_per_image[orig_id] = (float(score), payload)
        candidate_ids = list(best_per_image.keys())
        cosine_scores = {img_id: score for img_id, (score, _) in best_per_image.items()}
        payload_by_id = {img_id: pl for img_id, (_, pl) in best_per_image.items()}
        search_mode = "images_v2"
    else:
        full_hits = qdrant_client_wrapper.client.search(
            collection_name=qdrant_client_wrapper.collection_name,
            query_vector=v_query,
            limit=rerank_window,
            with_payload=False,
            with_vectors=False,
        )
        seen: set[int] = set()
        candidate_ids = []
        cosine_scores = {}
        for h in full_hits:
            hid = int(h.id)
            if hid not in seen:
                seen.add(hid)
                candidate_ids.append(hid)
                cosine_scores[hid] = float(h.score)
        payload_by_id = {}
        search_mode = "images_full"

    if not candidate_ids:
        return {"results": [], "totalElements": 0, "offset": offset, "queryAttributes": query_filters}

    metadata_by_id = _fetch_metadata_by_id_sync(candidate_ids)

    keys = ["category", "color", "pattern", "sleeve", "neckline", "style", "gender"]
    weights = {"category": 2.0}
    label_bonus_val = 0.05
    all_scores = list(cosine_scores.values())
    min_cos = min(all_scores) if all_scores else 0.0
    max_cos = max(all_scores) if all_scores else 1.0
    cos_range = (max_cos - min_cos) or 1e-6

    ranked: list[tuple[int, float]] = []
    for img_id in candidate_ids:
        cos = cosine_scores.get(img_id, 0.0)
        norm_cos = (cos - min_cos) / cos_range
        meta = metadata_by_id.get(img_id, {})

        total_w, matched_w = 0.0, 0.0
        for key in keys:
            q_vals = query_filters.get(key)
            if not q_vals:
                continue
            w = weights.get(key, 1.0)
            total_w += w
            c_str = meta.get(key)
            if c_str and q_vals[0].lower() == str(c_str).lower():
                matched_w += w

        overlap = matched_w / total_w if total_w > 0 else 0.0
        label_bonus = 0.0
        if search_mode == "images_v2" and detected_label:
            if payload_by_id.get(img_id, {}).get("label", "") == detected_label:
                label_bonus = label_bonus_val
        hybrid = 0.50 * norm_cos + 0.40 * overlap + (label_bonus * 2.0)
        ranked.append((img_id, hybrid))

    ranked.sort(key=lambda x: (-x[1], x[0]))
    total_elements = len(ranked)
    sliced = ranked[offset : offset + page_size] if offset < total_elements else []
    results = [{"imageId": i, "score": round(s, 6)} for i, s in sliced]
    return {
        "results": results,
        "totalElements": total_elements,
        "offset": offset,
        "queryAttributes": query_filters,
    }


def search_by_image_id_sync(
    image_id: int,
    effective_limit: int,
    offset: int,
    page_size: int,
) -> dict[str, Any]:
    from sqlalchemy import select
    from app.clients.postgres_client import SessionLocal, ImageEntity as PgImageEntity
    from app.qdrant.client import qdrant_client_wrapper

    points = qdrant_client_wrapper.client.retrieve(
        collection_name=qdrant_client_wrapper.collection_name,
        ids=[image_id],
        with_vectors=True,
    )
    if not points or not points[0].vector:
        return {
            "results": [],
            "totalElements": 0,
            "offset": offset,
            "errorCode": "IMAGE_NOT_FOUND",
            "errorMessage": f"Image {image_id} not found in Qdrant",
        }

    v_img = points[0].vector
    db = SessionLocal()
    try:
        row = db.execute(
            select(PgImageEntity.metadata_ai)
            .where(PgImageEntity.id == image_id)
            .where(PgImageEntity.is_deleted == False)
        ).fetchone()
    finally:
        db.close()

    query_meta = (row[0] if row and row[0] else {})
    query_filters = {k: [v] for k, v in query_meta.items() if v and k != "view_angle"}
    rerank_window = min(effective_limit, MAX_RERANK_WINDOW)

    qdrant_hits = qdrant_client_wrapper.client.search(
        collection_name=qdrant_client_wrapper.collection_name,
        query_vector=v_img,
        limit=rerank_window + 1,
        with_payload=False,
        with_vectors=False,
    )

    seen: set[int] = set()
    candidate_ids: list[int] = []
    cosine_scores: dict[int, float] = {}
    for h in qdrant_hits:
        hid = int(h.id)
        if hid != image_id and hid not in seen:
            seen.add(hid)
            candidate_ids.append(hid)
            cosine_scores[hid] = float(h.score)
            if len(candidate_ids) >= rerank_window:
                break

    if not candidate_ids:
        return {"results": [], "totalElements": 0, "offset": offset, "queryAttributes": query_filters}

    metadata_by_id = _fetch_metadata_by_id_sync(candidate_ids)

    keys = ["category", "color", "pattern", "sleeve", "neckline", "style", "gender"]
    weights = {"category": 2.0}
    all_scores = list(cosine_scores.values())
    min_cos = min(all_scores) if all_scores else 0.0
    max_cos = max(all_scores) if all_scores else 1.0
    cos_range = (max_cos - min_cos) or 1e-6

    ranked: list[tuple[int, float]] = []
    for img_id in candidate_ids:
        cos = cosine_scores.get(img_id, 0.0)
        norm_cos = (cos - min_cos) / cos_range
        meta = metadata_by_id.get(img_id, {})

        total_w, matched_w = 0.0, 0.0
        for key in keys:
            q_vals = query_filters.get(key)
            if not q_vals:
                continue
            w = weights.get(key, 1.0)
            total_w += w
            c_str = meta.get(key)
            if c_str and q_vals[0].lower() == str(c_str).lower():
                matched_w += w

        overlap = matched_w / total_w if total_w > 0 else 0.0
        hybrid = 0.35 * norm_cos + 0.65 * overlap
        ranked.append((img_id, hybrid))

    ranked.sort(key=lambda x: (-x[1], x[0]))
    total_elements = len(ranked)
    sliced = ranked[offset : offset + page_size] if offset < total_elements else []
    results = [{"imageId": i, "score": round(s, 6)} for i, s in sliced]
    return {
        "results": results,
        "totalElements": total_elements,
        "offset": offset,
        "queryAttributes": query_filters,
    }


def search_by_text_sync(
    query: str,
    embedding: list[float],
    filters: dict,
    auto_added_view_angle: bool,
    offset: int,
    page_size: int,
    effective_limit: int,
) -> tuple[list[dict], int]:
    from qdrant_client.http.models import FieldCondition, Filter, MatchAny, MatchValue
    from app.qdrant.client import qdrant_client_wrapper

    def _build_qdrant_filter(f: dict):
        if not f:
            return None
        conditions = []
        for key, vals in f.items():
            if not vals:
                continue
            if len(vals) == 1:
                conditions.append(FieldCondition(key=key, match=MatchValue(value=vals[0])))
            else:
                conditions.append(FieldCondition(key=key, match=MatchAny(any=vals)))
        return Filter(must=conditions) if conditions else None

    def _count(flt: dict) -> int:
        res = qdrant_client_wrapper.client.count(
            collection_name=qdrant_client_wrapper.collection_name,
            count_filter=_build_qdrant_filter(flt),
            exact=False,
        )
        return int(getattr(res, "count", 0) or 0)

    def _query(flt: dict, q_offset: int, q_limit: int):
        if q_limit <= 0:
            return []
        return qdrant_client_wrapper.client.search(
            collection_name=qdrant_client_wrapper.collection_name,
            query_vector=embedding,
            offset=q_offset,
            limit=q_limit,
            query_filter=_build_qdrant_filter(flt),
            with_payload=False,
            with_vectors=False,
        )

    active_filters = dict(filters)
    total_count = _count(active_filters)

    if total_count == 0 and auto_added_view_angle:
        logger.warning("[SearchByText] total_count=0 with view_angle — retrying without")
        active_filters.pop("view_angle", None)
        total_count = _count(active_filters)

    if total_count == 0 and active_filters:
        logger.warning("[SearchByText] Still total_count=0 — fallback to pure semantic")
        active_filters = {}
        total_count = _count(active_filters)

    bounded_total = min(total_count, effective_limit)
    if offset >= bounded_total:
        return [], bounded_total

    remaining = bounded_total - offset
    hits = _query(active_filters, offset, min(page_size, remaining))
    results = [{"imageId": int(h.id), "score": round(float(h.score), 6)} for h in hits]
    return results, bounded_total


class ComposedSearchRequest(BaseModel):
    """
    Request cho endpoint search/composed — Python tự gọi Qdrant, đọc metadata_ai,
    re-rank rồi trả về danh sách imageId đã xếp hạng. Java chỉ cần proxy kết quả.
    """
    storagePath: str | None = None
    imageEmbedding: list[float] | None = None
    modificationText: str
    imageWeight: float = 0.6
    limit: int = 200
    offset: int = Field(default=0, ge=0)
    pageSize: int | None = None
    excludedImageId: int | None = None   # Loại trừ chính ảnh gốc khỏi kết quả


class RankedItem(BaseModel):
    imageId: int
    score: float


class ComposedSearchResponse(BaseModel):
    results: list[RankedItem]
    totalElements: int = 0
    offset: int = 0
    targetAttributes: dict | None = None
    textKeys: list[str] | None = None


@search_router.post("/composed", response_model=ComposedSearchResponse)
async def composed_search(request: ComposedSearchRequest):
    """
    Composed Image+Text Search — pipeline hoàn chỉnh chạy trong Python:
      1. Tính composed embedding (giống /embeddings/composed)
      2. Gọi Qdrant lấy top candidates (bounded by MAX_RERANK_WINDOW)
      3. Đọc metadata_ai từ PostgreSQL (is_deleted == False)
      4. Re-rank với weighted overlap + penalty
      5. Trả về trang [offset : offset + pageSize] và totalElements
    """
    logger.info(
        "[ComposedSearch] storagePath=%s, has_precomputed=%s, text='%s'",
        request.storagePath, request.imageEmbedding is not None, request.modificationText,
    )

    if not request.storagePath and not request.imageEmbedding:
        raise HTTPException(status_code=400, detail="Either storagePath or imageEmbedding must be provided")

    effective_limit, offset, page_size = normalize_pagination(
        request.limit, request.offset, request.pageSize, default_limit=200
    )

    try:
        v_img, img_attrs, text_filters = composed_prepare_sync(
            request.storagePath,
            request.imageEmbedding,
            request.modificationText,
            clip_model_obj=clip_model,
            load_rgb_image_fn=_load_rgb_image_from_minio,
        )

        # LLM Fallback (chỉ cho thuộc tính phụ, không đụng category)
        if not text_filters.get("category"):
            try:
                from app.services.llm_intent_parser import parse_fashion_intent
                llm_filters = await parse_fashion_intent(request.modificationText)
                if llm_filters:
                    for k, v in llm_filters.items():
                        if k == "category":
                            continue
                        if k not in text_filters:
                            text_filters[k] = v
            except Exception as llm_err:
                logger.warning("[ComposedSearch-LLM] Bỏ qua do lỗi: %s", llm_err)

        payload = composed_rank_sync(
            v_img=v_img,
            img_attrs=img_attrs,
            text_filters=text_filters,
            image_weight=request.imageWeight,
            excluded_image_id=request.excludedImageId,
            effective_limit=effective_limit,
            offset=offset,
            page_size=page_size,
            clip_model_obj=clip_model,
        )
        results = [RankedItem(**item) for item in payload["results"]]
        logger.info(
            "[ComposedSearch] Re-ranked %d candidates (offset=%d, pageSize=%d), returning %d",
            payload["totalElements"], offset, page_size, len(results),
        )

        return ComposedSearchResponse(
            results=results,
            totalElements=payload["totalElements"],
            offset=payload["offset"],
            targetAttributes=payload["targetAttributes"],
            textKeys=payload["textKeys"],
        )

    except HTTPException:
        raise
    except Exception as err:
        logger.error("[ComposedSearch] Unexpected error: %s", err, exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error")


# ─── /api/v1/search/by-image ─────────────────────────────────────────────────

class ImageSearchRequest(BaseModel):
    """Tìm kiếm bằng ảnh: upload mới (storagePath) hoặc từ vector sẵn (imageEmbedding)."""
    storagePath: str | None = None
    imageEmbedding: list[float] | None = None
    targetCategory: str | None = None  # Chủ đích người dùng: upper_clothes, lower_clothes, dress, pants, v.v.
    limit: int = 200
    offset: int = Field(default=0, ge=0)
    pageSize: int | None = None


class ImageSearchByIdRequest(BaseModel):
    """Tìm ảnh tương tự từ imageId đã được index trong Qdrant."""
    imageId: int
    limit: int = 200
    offset: int = Field(default=0, ge=0)
    pageSize: int | None = None


class SearchResultRanked(BaseModel):
    imageId: int
    score: float


class ImageSearchResult(BaseModel):
    results: list[SearchResultRanked]
    totalElements: int = 0
    offset: int = 0
    queryAttributes: dict | None = None


@search_router.post("/by-image", response_model=ImageSearchResult)
async def search_by_image(request: ImageSearchRequest):
    """
    Tìm kiếm ảnh tương tự bằng upload ảnh mới hoặc vector có sẵn.
    """
    if not request.storagePath and not request.imageEmbedding:
        raise HTTPException(status_code=400, detail="storagePath or imageEmbedding required")

    effective_limit, offset, page_size = normalize_pagination(
        request.limit, request.offset, request.pageSize, default_limit=200
    )

    try:
        payload = search_by_image_sync(
            storage_path=request.storagePath,
            image_embedding=request.imageEmbedding,
            effective_limit=effective_limit,
            offset=offset,
            page_size=page_size,
            target_category=request.targetCategory,
            clip_model_obj=clip_model,
            garment_detector_obj=garment_detector,
            images_v2_client_obj=images_v2_client,
            load_rgb_image_fn=_load_rgb_image_from_minio,
        )
        results = [SearchResultRanked(**item) for item in payload["results"]]
        return ImageSearchResult(
            results=results,
            totalElements=payload["totalElements"],
            offset=payload["offset"],
            queryAttributes=payload.get("queryAttributes"),
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error("[SearchByImage] Error: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error")


@search_router.post("/by-image-id", response_model=ImageSearchResult)
async def search_by_image_id(request: ImageSearchByIdRequest):
    """
    Tìm ảnh tương tự từ imageId đã index. Python tự lấy vector từ Qdrant,
    đọc metadata_ai, re-rank và trả về danh sách đã xếp hạng theo trang.
    """
    effective_limit, offset, page_size = normalize_pagination(
        request.limit, request.offset, request.pageSize, default_limit=200
    )

    try:
        payload = search_by_image_id_sync(
            image_id=request.imageId,
            effective_limit=effective_limit,
            offset=offset,
            page_size=page_size,
        )
        if payload.get("errorCode") == "IMAGE_NOT_FOUND":
            raise HTTPException(
                status_code=404,
                detail=payload.get("errorMessage") or f"Image {request.imageId} not found in Qdrant",
            )

        results = [SearchResultRanked(**item) for item in payload["results"]]
        return ImageSearchResult(
            results=results,
            totalElements=payload["totalElements"],
            offset=payload["offset"],
            queryAttributes=payload.get("queryAttributes"),
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error("[SearchByImageId] Error: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error")


# ─── /api/v1/search/by-text ──────────────────────────────────────────────────

class TextSearchRequest(BaseModel):
    """Text semantic search qua Qdrant với hard filter + fallback."""
    query: str
    limit: int = 20
    offset: int = Field(default=0, ge=0)
    pageSize: int | None = None


class TextSearchResult(BaseModel):
    results: list[SearchResultRanked]
    totalElements: int = 0
    offset: int = 0


@search_router.post("/by-text", response_model=TextSearchResult)
async def search_by_text(request: TextSearchRequest):
    """
    Text semantic search: Python tính embedding, gọi Qdrant với hard filter + offset/limit/count(exact=True),
    fallback 2 lớp chỉ khi total_count == 0, trả về danh sách imageId+score theo trang.
    """
    effective_limit, offset, page_size = normalize_pagination(
        request.limit, request.offset, request.pageSize, default_limit=20
    )

    try:
        embedding = clip_model.get_text_embedding(request.query)
        filters = clip_model.extract_tags_from_text(request.query)

        # LLM fallback nếu không bóc được category
        if not filters.get("category"):
            try:
                from app.services.llm_intent_parser import parse_fashion_intent
                llm_filters = await parse_fashion_intent(request.query)
                if llm_filters:
                    for k, v in llm_filters.items():
                        if k not in filters:
                            filters[k] = v
            except Exception as llm_err:
                logger.warning("[SearchByText-LLM] Bỏ qua: %s", llm_err)

        # Thêm view_angle mặc định nếu chưa có
        auto_added_view_angle = False
        if "view_angle" not in filters:
            filters["view_angle"] = ["mặt trước"]
            auto_added_view_angle = True

        raw_results, total_elements = search_by_text_sync(
            query=request.query,
            embedding=embedding,
            filters=filters,
            auto_added_view_angle=auto_added_view_angle,
            offset=offset,
            page_size=page_size,
            effective_limit=effective_limit,
        )
        results = [SearchResultRanked(**item) for item in raw_results]
        return TextSearchResult(
            results=results,
            totalElements=total_elements,
            offset=offset,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error("[SearchByText] Error: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error")

