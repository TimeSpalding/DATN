import asyncio
import io
import json
import logging
import os
import time
import uuid
from typing import Any
from urllib.parse import quote, urlparse

import aio_pika
import httpx
from aio_pika.abc import AbstractIncomingMessage

from app.config.setting import is_forbidden_catvton_host

logger = logging.getLogger(__name__)

AI_EXCHANGE = "ai.direct"
AI_DLX_EXCHANGE = "ai.dlx"

TRYON_REQUEST_QUEUE = "ai.tryon.requests"
TRYON_RESULT_QUEUE = "ai.tryon.results"
TRYON_DLQ = "ai.tryon.dlq"
TRYON_REQUEST_ROUTING_KEY = "ai.tryon.request"
TRYON_RESULT_ROUTING_KEY = "ai.tryon.result"
TRYON_DLQ_ROUTING_KEY = "ai.tryon.dlq"

SEARCH_REQUEST_QUEUE = "ai.search.requests"
SEARCH_REQUEST_ROUTING_KEY = "ai.search.request"

INDEXING_REQUEST_QUEUE = "ai.indexing.requests"
INDEXING_DLQ = "ai.indexing.dlq"
INDEXING_REQUEST_ROUTING_KEY = "ai.indexing.request"
INDEXING_DLQ_ROUTING_KEY = "ai.indexing.dlq"

MAX_SEARCH_LIMIT = 500
MAX_PAGE_SIZE = 100
MAX_RERANK_WINDOW = 200
_IMG_ATTR_KEYS = ["category", "color", "pattern", "style", "sleeve", "neckline", "gender"]


def _resolve_rabbitmq_url() -> str:
    explicit_url = os.environ.get("RABBITMQ_URL", "").strip()
    if explicit_url:
        return explicit_url
    host = os.environ.get("RABBITMQ_HOST", "localhost")
    port = os.environ.get("RABBITMQ_PORT", "5672")
    user = quote(os.environ.get("RABBITMQ_USER", "visualsearch"), safe="")
    password = quote(os.environ.get("RABBITMQ_PASSWORD") or os.environ.get("RABBITMQ_PASS", ""), safe="")
    return f"amqp://{user}:{password}@{host}:{port}/"


def _load_rgb_image_sync(storage_path: str):
    from PIL import Image, ImageOps, UnidentifiedImageError
    from app.clients.minio_client import minio_client_wrapper
    from app.security.file_validator import MAX_IMAGE_HEIGHT, MAX_IMAGE_PIXELS, MAX_IMAGE_WIDTH

    Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
    image_bytes = minio_client_wrapper.download_image(storage_path)
    with Image.open(io.BytesIO(image_bytes)) as img:
        w, h = img.size
        if w <= 0 or h <= 0 or w > MAX_IMAGE_WIDTH or h > MAX_IMAGE_HEIGHT or (w * h) > MAX_IMAGE_PIXELS:
            raise ValueError(f"Image dimensions ({w}x{h}) exceed safe limits")
        img.load()
        return ImageOps.exif_transpose(img).convert("RGB")


def _image_attribute_filters(img_attrs: dict) -> dict[str, list[str]]:
    from app.embedding.clip_model import NO_SLEEVE_NECK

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


def _build_target_prompt(attrs: dict) -> str:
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


def _run_indexing_sync() -> None:
    from app.clients.postgres_client import SessionLocal
    from app.services.indexing_service import process_pending_images

    db = SessionLocal()
    try:
        process_pending_images(db)
    finally:
        db.close()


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


def _search_by_text_sync(query: str, embedding: list[float], filters: dict, auto_added_view_angle: bool, offset: int, page_size: int, effective_limit: int) -> tuple[list[dict], int]:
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

    def _count(flt):
        q_filter = _build_qdrant_filter(flt)
        res = qdrant_client_wrapper.client.count(
            collection_name=qdrant_client_wrapper.collection_name,
            count_filter=q_filter,
            exact=False,
        )
        return int(res.count or 0)

    def _query(flt, q_offset: int, q_limit: int):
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
        active_filters.pop("view_angle", None)
        total_count = _count(active_filters)

    if total_count == 0 and active_filters:
        active_filters = {}
        total_count = _count(active_filters)

    bounded_total = min(total_count, effective_limit)
    if offset >= bounded_total:
        return [], bounded_total

    remaining = bounded_total - offset
    hits = _query(active_filters, offset, min(page_size, remaining))
    results = [{"imageId": int(h.id), "score": round(float(h.score), 6)} for h in hits]
    return results, bounded_total


def _search_by_image_sync(
    storage_path: str | None,
    image_embedding: list[float] | None,
    effective_limit: int,
    offset: int,
    page_size: int,
) -> dict[str, Any]:
    from app.detector.garment_detector import garment_detector
    from app.embedding.clip_model import clip_model
    from app.qdrant.client import qdrant_client_wrapper
    from app.qdrant.images_v2_client import images_v2_client

    pil_image = _load_rgb_image_sync(storage_path) if storage_path else None
    enable_v2 = os.environ.get("ENABLE_IMAGES_V2", "true").lower() in ("true", "1", "yes")
    use_v2 = (pil_image is not None) and (not garment_detector.is_stub) and enable_v2
    detected_label: str | None = None

    if use_v2:
        garment = garment_detector.detect_best(pil_image)
        detected_label = garment.label.value
        is_fallback_detect = (detected_label == "full")
        v_query = clip_model.get_image_embedding(garment.crop)
    else:
        v_query = image_embedding if image_embedding else clip_model.get_image_embedding(pil_image)
        is_fallback_detect = True

    img_attrs = clip_model.predict_all_attributes(v_query)
    query_filters = _image_attribute_filters(img_attrs)
    rerank_window = min(effective_limit, MAX_RERANK_WINDOW)

    v2_hits = None
    if use_v2 and not is_fallback_detect:
        v2_hits = images_v2_client.search(query_vector=v_query, limit=rerank_window, label_filter=None)
        min_expected = min(5, rerank_window)
        if not v2_hits or len(v2_hits) < min_expected:
            use_v2 = False

    if use_v2 and not is_fallback_detect and v2_hits:
        best_per_image: dict[int, tuple[float, dict]] = {}
        for orig_id, score, payload in v2_hits:
            prev_score, _ = best_per_image.get(orig_id, (-1.0, {}))
            if score > prev_score:
                best_per_image[orig_id] = (score, payload)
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


def _search_by_image_id_sync(image_id: int, effective_limit: int, offset: int, page_size: int) -> dict[str, Any]:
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


def _composed_prepare_sync(
    storage_path: str | None,
    image_embedding: list[float] | None,
    modification_text: str,
):
    from app.embedding.clip_model import clip_model

    if image_embedding:
        v_img = image_embedding
    else:
        pil_image = _load_rgb_image_sync(storage_path)
        v_img = clip_model.get_image_embedding(pil_image)
    img_attrs = clip_model.predict_all_attributes(v_img)
    text_filters = clip_model.extract_tags_from_text(modification_text)
    return v_img, img_attrs, text_filters


def _composed_rank_sync(
    v_img: list[float],
    img_attrs: dict,
    text_filters: dict,
    image_weight: float,
    excluded_image_id: int | None,
    effective_limit: int,
    offset: int,
    page_size: int,
) -> dict[str, Any]:
    import torch
    import torch.nn.functional as F
    from qdrant_client.http.models import FieldCondition, Filter, MatchAny
    from app.embedding.clip_model import NO_SLEEVE_NECK, clip_model, expand_category_group
    from app.qdrant.client import qdrant_client_wrapper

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

    target_prompt = _build_target_prompt(attributes)
    v_text_target = clip_model.get_text_embedding(target_prompt)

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


def _text_prepare_sync(query: str):
    from app.embedding.clip_model import clip_model

    embedding = clip_model.get_text_embedding(query)
    filters = clip_model.extract_tags_from_text(query)
    return embedding, filters


async def execute_search_rpc(payload: dict[str, Any]) -> dict[str, Any]:
    action = (payload.get("action") or "").strip().lower()
    raw_limit = int(payload.get("limit") or 100)
    effective_limit = min(max(raw_limit, 1), MAX_SEARCH_LIMIT)
    offset = max(int(payload.get("offset") or 0), 0)
    raw_page_size = payload.get("pageSize")
    page_size = min(max(int(raw_page_size), 1), MAX_PAGE_SIZE) if raw_page_size is not None else effective_limit

    if action == "by_text":
        query = (payload.get("query") or "").strip()
        if not query:
            return {"results": [], "totalElements": 0, "offset": offset, "errorCode": "BAD_REQUEST", "errorMessage": "query is required"}
        embedding, filters = await asyncio.to_thread(_text_prepare_sync, query)
        if not filters.get("category"):
            try:
                from app.services.llm_intent_parser import parse_fashion_intent
                llm_filters = await parse_fashion_intent(query)
                if llm_filters:
                    for k, v in llm_filters.items():
                        if k not in filters:
                            filters[k] = v
            except Exception as llm_err:
                logger.warning("[SearchRPC-LLM] Ignored error: %s", llm_err)

        auto_added_view_angle = False
        if "view_angle" not in filters:
            filters["view_angle"] = ["mặt trước"]
            auto_added_view_angle = True

        results, total_elements = await asyncio.to_thread(
            _search_by_text_sync,
            query,
            embedding,
            filters,
            auto_added_view_angle,
            offset,
            page_size,
            effective_limit,
        )
        return {"results": results, "totalElements": total_elements, "offset": offset}

    if action == "by_image":
        storage_path = payload.get("storagePath")
        image_embedding = payload.get("imageEmbedding")
        if not storage_path and not image_embedding:
            return {"results": [], "totalElements": 0, "offset": offset, "errorCode": "BAD_REQUEST", "errorMessage": "storagePath or imageEmbedding required"}
        return await asyncio.to_thread(_search_by_image_sync, storage_path, image_embedding, effective_limit, offset, page_size)

    if action == "by_image_id":
        image_id = payload.get("imageId")
        if image_id is None:
            return {"results": [], "totalElements": 0, "offset": offset, "errorCode": "BAD_REQUEST", "errorMessage": "imageId is required"}
        return await asyncio.to_thread(_search_by_image_id_sync, int(image_id), effective_limit, offset, page_size)

    if action == "composed":
        storage_path = payload.get("storagePath")
        image_embedding = payload.get("imageEmbedding")
        modification_text = (payload.get("modificationText") or "").strip()
        if not storage_path and not image_embedding:
            return {"results": [], "totalElements": 0, "offset": offset, "errorCode": "BAD_REQUEST", "errorMessage": "Either storagePath or imageEmbedding must be provided"}
        if not modification_text:
            return {"results": [], "totalElements": 0, "offset": offset, "errorCode": "BAD_REQUEST", "errorMessage": "modificationText is required"}

        v_img, img_attrs, text_filters = await asyncio.to_thread(
            _composed_prepare_sync, storage_path, image_embedding, modification_text
        )
        if not text_filters.get("category"):
            try:
                from app.services.llm_intent_parser import parse_fashion_intent
                llm_filters = await parse_fashion_intent(modification_text)
                if llm_filters:
                    for k, v in llm_filters.items():
                        if k != "category" and k not in text_filters:
                            text_filters[k] = v
            except Exception as llm_err:
                logger.warning("[SearchRPC-Composed-LLM] Ignored error: %s", llm_err)

        image_weight = payload.get("imageWeight")
        excluded_image_id = payload.get("excludedImageId")
        return await asyncio.to_thread(
            _composed_rank_sync,
            v_img,
            img_attrs,
            text_filters,
            0.6 if image_weight is None else float(image_weight),
            int(excluded_image_id) if excluded_image_id is not None else None,
            effective_limit,
            offset,
            page_size,
        )

    return {
        "results": [],
        "totalElements": 0,
        "offset": offset,
        "errorCode": "BAD_REQUEST",
        "errorMessage": f"Unsupported search action: {action}",
    }


async def process_tryon_job_payload(payload: dict[str, Any]) -> dict[str, Any]:
    from app.clients.minio_client import minio_client_wrapper

    job_id = payload.get("jobId")
    history_id = payload.get("historyId")
    person_path = payload.get("personImagePath")
    cloth_path = payload.get("clothImagePath")
    category = payload.get("category", "overall")
    seed = int(payload.get("seed") if payload.get("seed") is not None else 42)
    steps = int(payload.get("steps") if payload.get("steps") is not None else 12)
    guidance_scale = float(payload.get("guidanceScale") if payload.get("guidanceScale") is not None else 2.5)
    mask_mode = payload.get("maskMode") or "baseline"

    started = time.monotonic()
    catvton_url = os.environ.get("CATVTON_SERVICE_URL", "").strip()
    timeout_sec = int(os.environ.get("CATVTON_TIMEOUT_SECONDS", "180"))

    if not catvton_url:
        return {
            "jobId": job_id,
            "historyId": history_id,
            "status": "FAILED",
            "processingTimeMs": int((time.monotonic() - started) * 1000),
            "errorCode": "CATVTON_UNCONFIGURED",
            "errorMessage": "CATVTON_SERVICE_URL is not configured",
        }

    parsed_catvton = urlparse(catvton_url)
    if parsed_catvton.scheme not in {"http", "https"} or not parsed_catvton.netloc:
        raise ValueError("CATVTON_SERVICE_URL must be a valid http/https URL.")
    if is_forbidden_catvton_host(parsed_catvton.hostname):
        raise ValueError(
            "CATVTON_SERVICE_URL uses an unconfigured placeholder or disallowed host."
        )

    try:
        person_bytes = await asyncio.to_thread(minio_client_wrapper.download_image, person_path)
        cloth_bytes = await asyncio.to_thread(minio_client_wrapper.download_image, cloth_path)

        person_ext = os.path.splitext(person_path)[1].lower() or ".jpg"
        cloth_ext = os.path.splitext(cloth_path)[1].lower() or ".jpg"
        person_mime = "image/png" if person_ext == ".png" else ("image/webp" if person_ext == ".webp" else "image/jpeg")
        cloth_mime = "image/png" if cloth_ext == ".png" else ("image/webp" if cloth_ext == ".webp" else "image/jpeg")

        forward_headers = {}
        if parsed_catvton.hostname and "ngrok" in parsed_catvton.hostname.lower():
            forward_headers["ngrok-skip-browser-warning"] = "69420"

        async with httpx.AsyncClient(timeout=timeout_sec) as client:
            response = await client.post(
                catvton_url,
                headers=forward_headers,
                files={
                    "person_image": ("person" + person_ext, person_bytes, person_mime),
                    "cloth_image": ("cloth" + cloth_ext, cloth_bytes, cloth_mime),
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
            return {
                "jobId": job_id,
                "historyId": history_id,
                "status": "FAILED",
                "processingTimeMs": int((time.monotonic() - started) * 1000),
                "errorCode": "CATVTON_HTTP_ERROR",
                "errorMessage": f"CatVTON service returned HTTP {response.status_code}",
            }

        result_path = f"tryon/result/{uuid.uuid4()}.png"
        await asyncio.to_thread(
            minio_client_wrapper.upload_bytes,
            response.content,
            result_path,
            "image/png",
        )
        elapsed_ms = int((time.monotonic() - started) * 1000)

        return {
            "jobId": job_id,
            "historyId": history_id,
            "status": "COMPLETED",
            "resultImagePath": result_path,
            "processingTimeMs": elapsed_ms,
        }

    except httpx.TimeoutException:
        return {
            "jobId": job_id,
            "historyId": history_id,
            "status": "FAILED",
            "processingTimeMs": int((time.monotonic() - started) * 1000),
            "errorCode": "CATVTON_TIMEOUT",
            "errorMessage": f"CatVTON service timed out after {timeout_sec}s",
        }
    except httpx.RequestError as exc:
        return {
            "jobId": job_id,
            "historyId": history_id,
            "status": "FAILED",
            "processingTimeMs": int((time.monotonic() - started) * 1000),
            "errorCode": "CATVTON_UNAVAILABLE",
            "errorMessage": f"Could not connect to CatVTON service: {exc}",
        }
    except Exception as exc:
        logger.error("[TryOnWorker] Unexpected failure for jobId=%s: %s", job_id, exc, exc_info=True)
        return {
            "jobId": job_id,
            "historyId": history_id,
            "status": "FAILED",
            "processingTimeMs": int((time.monotonic() - started) * 1000),
            "errorCode": "TRYON_PROCESSING_ERROR",
            "errorMessage": str(exc)[:500],
        }


class RabbitMQConsumerManager:
    def __init__(self) -> None:
        self._connection: aio_pika.abc.AbstractRobustConnection | None = None
        self._channels: list[aio_pika.abc.AbstractChannel] = []
        self._publish_channel: aio_pika.abc.AbstractChannel | None = None
        self._ai_exchange: aio_pika.abc.AbstractExchange | None = None
        self._startup_task: asyncio.Task | None = None
        self._stopping = False

    async def start(self) -> None:
        self._stopping = False
        enabled = os.environ.get("RABBITMQ_ENABLED", "true").strip().lower()
        if enabled in ("false", "0", "no", "off"):
            logger.info("[MQ] RabbitMQ consumer disabled via RABBITMQ_ENABLED=%s", enabled)
            return
        url = _resolve_rabbitmq_url()
        self._startup_task = asyncio.create_task(self._connect_and_consume_loop(url))

    async def _connect_and_consume_loop(self, url: str) -> None:
        delay = 1.0
        while not self._stopping:
            try:
                await self._connect_and_setup(url)
                return
            except asyncio.CancelledError:
                return
            except Exception as exc:
                logger.warning("[MQ] RabbitMQ unavailable (%s). Retrying in %.1fs...", exc, delay)
                await asyncio.sleep(delay)
                delay = min(delay * 2.0, 15.0)

    async def _connect_and_setup(self, url: str) -> None:
        self._connection = await aio_pika.connect_robust(url)

        setup_ch = await self._connection.channel()
        self._channels.append(setup_ch)
        ai_exchange = await setup_ch.declare_exchange(AI_EXCHANGE, aio_pika.ExchangeType.DIRECT, durable=True)
        dlx_exchange = await setup_ch.declare_exchange(AI_DLX_EXCHANGE, aio_pika.ExchangeType.DIRECT, durable=True)
        self._publish_channel = setup_ch
        self._ai_exchange = ai_exchange

        tryon_dlq = await setup_ch.declare_queue(TRYON_DLQ, durable=True)
        await tryon_dlq.bind(dlx_exchange, routing_key=TRYON_DLQ_ROUTING_KEY)

        indexing_dlq = await setup_ch.declare_queue(INDEXING_DLQ, durable=True)
        await indexing_dlq.bind(dlx_exchange, routing_key=INDEXING_DLQ_ROUTING_KEY)

        tryon_result_q = await setup_ch.declare_queue(
            TRYON_RESULT_QUEUE,
            durable=True,
            arguments={
                "x-dead-letter-exchange": AI_DLX_EXCHANGE,
                "x-dead-letter-routing-key": TRYON_DLQ_ROUTING_KEY,
            },
        )
        await tryon_result_q.bind(ai_exchange, routing_key=TRYON_RESULT_ROUTING_KEY)

        # Try-on worker channel (prefetch=1)
        tryon_ch = await self._connection.channel()
        await tryon_ch.set_qos(prefetch_count=1)
        self._channels.append(tryon_ch)
        tryon_req_q = await tryon_ch.declare_queue(
            TRYON_REQUEST_QUEUE,
            durable=True,
            arguments={
                "x-dead-letter-exchange": AI_DLX_EXCHANGE,
                "x-dead-letter-routing-key": TRYON_DLQ_ROUTING_KEY,
            },
        )
        await tryon_req_q.bind(ai_exchange, routing_key=TRYON_REQUEST_ROUTING_KEY)
        await tryon_req_q.consume(self.handle_tryon_message)

        # Search RPC worker channel (prefetch=4)
        search_ch = await self._connection.channel()
        await search_ch.set_qos(prefetch_count=4)
        self._channels.append(search_ch)
        search_req_q = await search_ch.declare_queue(
            SEARCH_REQUEST_QUEUE,
            durable=False,
            arguments={
                "x-max-length": 200,
                "x-overflow": "reject-publish",
                "x-message-ttl": 15000,
            },
        )
        await search_req_q.bind(ai_exchange, routing_key=SEARCH_REQUEST_ROUTING_KEY)
        await search_req_q.consume(self.handle_search_rpc_message)

        # Indexing worker channel (prefetch=1)
        indexing_ch = await self._connection.channel()
        await indexing_ch.set_qos(prefetch_count=1)
        self._channels.append(indexing_ch)
        indexing_req_q = await indexing_ch.declare_queue(
            INDEXING_REQUEST_QUEUE,
            durable=True,
            arguments={
                "x-dead-letter-exchange": AI_DLX_EXCHANGE,
                "x-dead-letter-routing-key": INDEXING_DLQ_ROUTING_KEY,
            },
        )
        await indexing_req_q.bind(ai_exchange, routing_key=INDEXING_REQUEST_ROUTING_KEY)
        await indexing_req_q.consume(self.handle_indexing_message)

        logger.info("[MQ] Connected to RabbitMQ and consuming tryon, search RPC, and indexing queues")

    async def publish_tryon_result(self, result_payload: dict[str, Any]) -> None:
        if self._ai_exchange is None:
            raise RuntimeError("RabbitMQ exchange is not initialized")
        msg = aio_pika.Message(
            body=json.dumps(result_payload).encode("utf-8"),
            content_type="application/json",
            delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
        )
        await self._ai_exchange.publish(msg, routing_key=TRYON_RESULT_ROUTING_KEY)

    async def handle_tryon_message(self, message: AbstractIncomingMessage) -> None:
        try:
            payload = json.loads(message.body.decode("utf-8"))
            if not isinstance(payload, dict) or not payload.get("jobId") or not payload.get("personImagePath") or not payload.get("clothImagePath"):
                raise ValueError("Missing required fields in TryOnJobMessage")
        except Exception as exc:
            logger.error("[TryOnWorker] Poison/malformed message sent to DLQ: %s", exc)
            await message.nack(requeue=False)
            return

        try:
            result = await process_tryon_job_payload(payload)
        except ValueError as exc:
            logger.error("[TryOnWorker] Non-retryable validation/config error for jobId=%s: %s", payload.get("jobId"), exc)
            failed_result = {
                "jobId": payload.get("jobId"),
                "historyId": payload.get("historyId"),
                "status": "FAILED",
                "processingTimeMs": 0,
                "errorCode": "CATVTON_UNCONFIGURED",
                "errorMessage": str(exc)[:500],
            }
            try:
                await self.publish_tryon_result(failed_result)
                await message.ack()
            except Exception as pub_exc:
                logger.error("[TryOnWorker] Failed publishing non-retryable error for jobId=%s: %s", payload.get("jobId"), pub_exc)
                await message.nack(requeue=False)
            return

        try:
            await self.publish_tryon_result(result)
            await message.ack()
        except Exception as exc:
            logger.error("[TryOnWorker] Failed publishing result for jobId=%s: %s", payload.get("jobId"), exc)
            await message.nack(requeue=True)

    async def handle_search_rpc_message(self, message: AbstractIncomingMessage) -> None:
        try:
            payload = json.loads(message.body.decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("Search RPC payload must be a JSON object")
        except Exception as exc:
            logger.error("[SearchRPC] Malformed search RPC payload: %s", exc)
            if message.reply_to and self._publish_channel is not None:
                err_resp = {
                    "results": [],
                    "totalElements": 0,
                    "offset": 0,
                    "errorCode": "BAD_REQUEST",
                    "errorMessage": f"Malformed JSON payload: {exc}",
                }
                await self._publish_channel.default_exchange.publish(
                    aio_pika.Message(
                        body=json.dumps(err_resp).encode("utf-8"),
                        content_type="application/json",
                        correlation_id=message.correlation_id,
                    ),
                    routing_key=message.reply_to,
                )
            await message.nack(requeue=False)
            return

        try:
            response_payload = await execute_search_rpc(payload)
        except Exception as exc:
            logger.error("[SearchRPC] Execution error: %s", exc, exc_info=True)
            response_payload = {
                "results": [],
                "totalElements": 0,
                "offset": int(payload.get("offset") or 0),
                "errorCode": "AI_ERROR",
                "errorMessage": str(exc)[:500],
            }

        if message.reply_to and self._publish_channel is not None:
            reply_msg = aio_pika.Message(
                body=json.dumps(response_payload).encode("utf-8"),
                content_type="application/json",
                correlation_id=message.correlation_id,
            )
            await self._publish_channel.default_exchange.publish(reply_msg, routing_key=message.reply_to)
        await message.ack()

    async def handle_indexing_message(self, message: AbstractIncomingMessage) -> None:
        try:
            payload = json.loads(message.body.decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("IndexingTaskMessage must be a JSON object")
        except Exception as exc:
            logger.error("[IndexingWorker] Malformed indexing payload sent to DLQ: %s", exc)
            await message.nack(requeue=False)
            return

        try:
            await asyncio.to_thread(_run_indexing_sync)
            await message.ack()
        except Exception as exc:
            logger.error("[IndexingWorker] Indexing batch failed: %s", exc, exc_info=True)
            await message.nack(requeue=False)

    async def stop(self) -> None:
        self._stopping = True
        if self._startup_task is not None and not self._startup_task.done():
            self._startup_task.cancel()
            try:
                await self._startup_task
            except asyncio.CancelledError:
                pass

        for ch in self._channels:
            try:
                if not ch.is_closed:
                    await ch.close()
            except Exception:
                pass
        self._channels.clear()
        self._publish_channel = None
        self._ai_exchange = None

        if self._connection is not None and not self._connection.is_closed:
            try:
                await self._connection.close()
            except Exception:
                pass
        self._connection = None


mq_consumer = RabbitMQConsumerManager()
