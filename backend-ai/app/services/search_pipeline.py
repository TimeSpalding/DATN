import io
import logging
import os
from typing import Any, Callable

logger = logging.getLogger(__name__)

MAX_SEARCH_LIMIT = 500
MAX_PAGE_SIZE = 100
MAX_RERANK_WINDOW = 200
IMG_ATTR_KEYS = ["category", "color", "pattern", "style", "sleeve", "neckline", "gender"]
RERANK_KEYS = ["category", "color", "pattern", "sleeve", "neckline", "style", "gender"]
STRUCTURE_WEIGHTS = {"sleeve": 2, "neckline": 1, "pattern": 2}
STRUCTURE_RERANK_WINDOW = 5


def normalize_pagination(
    limit: int | None,
    offset: int | None,
    page_size: int | None,
    default_limit: int = 100,
) -> tuple[int, int, int]:
    """Clamp pagination parameters consistently across HTTP and MQ search paths."""
    raw_limit = default_limit if limit is None else int(limit)
    effective_limit = min(max(raw_limit, 1), MAX_SEARCH_LIMIT)
    resolved_offset = max(0 if offset is None else int(offset), 0)
    resolved_page_size = (
        min(max(int(page_size), 1), MAX_PAGE_SIZE)
        if page_size is not None
        else min(effective_limit, MAX_PAGE_SIZE)
    )
    return effective_limit, resolved_offset, resolved_page_size


def load_rgb_image_sync(storage_path: str):
    """Download and safely decode an image from MinIO with dimension and pixel bounds."""
    from PIL import Image, ImageOps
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


def image_attribute_filters(img_attrs: dict) -> dict[str, list[str]]:
    """Convert zero-shot image attributes into {key: [value]}, omitting sleeve/neckline when inapplicable."""
    from app.embedding.clip_model import NO_SLEEVE_NECK

    skip_sleeve_neck = img_attrs.get("category") in NO_SLEEVE_NECK
    result: dict[str, list[str]] = {}
    for key in IMG_ATTR_KEYS:
        value = img_attrs.get(key)
        if not value:
            continue
        if skip_sleeve_neck and key in ("sleeve", "neckline"):
            continue
        result[key] = [value]
    return result


def build_target_prompt(attrs: dict) -> str:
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


def build_qdrant_filter(filters: dict):
    from qdrant_client.http.models import FieldCondition, Filter, MatchAny, MatchValue

    if not filters:
        return None
    conditions = []
    for key, vals in filters.items():
        if not vals:
            continue
        matcher = MatchValue(value=vals[0]) if len(vals) == 1 else MatchAny(any=vals)
        conditions.append(Filter(should=[
            FieldCondition(key=f"metadata_ai.{key}", match=matcher),
            FieldCondition(key=key, match=matcher),
        ]))
    return Filter(must=conditions) if conditions else None


def composed_qdrant_filter(required: dict, excluded: dict, alternatives: list[dict] | None = None):
    from qdrant_client.http.models import FieldCondition, Filter, MatchAny

    def matches(key, values):
        return Filter(should=[
            FieldCondition(key=f"metadata_ai.{key}", match=MatchAny(any=values)),
            FieldCondition(key=key, match=MatchAny(any=values)),
        ])

    must = [matches(key, values) for key, values in required.items() if values]
    must_not = [matches(key, values) for key, values in excluded.items() if values]
    if alternatives:
        must.append(Filter(should=[
            Filter(must=[matches(key, values) for key, values in option.items()])
            for option in alternatives
        ]))
    return Filter(must=must, must_not=must_not) if must or must_not else None


def fetch_active_metadata_by_id(candidate_ids: list[int]) -> tuple[set[int], dict[int, dict]]:
    """
    Query PostgreSQL only for candidate_ids where is_deleted == False.
    Preserves active IDs even when metadata_ai is NULL so valid items are not dropped.
    """
    if not candidate_ids:
        return set(), {}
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

    active_ids: set[int] = set()
    metadata_by_id: dict[int, dict] = {}
    for row in rows:
        img_id = int(row[0])
        active_ids.add(img_id)
        meta = row[1]
        if isinstance(meta, dict) and meta:
            metadata_by_id[img_id] = meta
    return active_ids, metadata_by_id


def slice_ranked_results(
    ranked: list[tuple[int, float]],
    offset: int,
    page_size: int,
) -> tuple[list[dict[str, Any]], int]:
    total_elements = len(ranked)
    sliced = ranked[offset : offset + page_size] if offset < total_elements else []
    results = [{"imageId": img_id, "score": round(float(score), 6)} for img_id, score in sliced]
    return results, total_elements


def search_by_text_sync(
    query: str,
    embedding: list[float],
    filters: dict,
    auto_added_view_angle: bool,
    offset: int,
    page_size: int,
    effective_limit: int,
    qdrant_wrapper: Any = None,
) -> tuple[list[dict[str, Any]], int]:
    if qdrant_wrapper is None:
        from app.qdrant.client import qdrant_client_wrapper as qdrant_wrapper

    def _count(flt: dict) -> int:
        res = qdrant_wrapper.client.count(
            collection_name=qdrant_wrapper.collection_name,
            count_filter=build_qdrant_filter(flt),
            exact=True,
        )
        return int(getattr(res, "count", 0) or 0)

    def _query(flt: dict, q_offset: int, q_limit: int):
        if q_limit <= 0:
            return []
        return qdrant_wrapper.client.search(
            collection_name=qdrant_wrapper.collection_name,
            query_vector=embedding,
            offset=q_offset,
            limit=q_limit,
            query_filter=build_qdrant_filter(flt),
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


def search_by_image_sync(
    storage_path: str | None,
    image_embedding: list[float] | None,
    effective_limit: int,
    offset: int,
    page_size: int,
    target_category: str | None = None,
    clip_model_obj: Any = None,
    garment_detector_obj: Any = None,
    images_v2_client_obj: Any = None,
    qdrant_wrapper: Any = None,
    load_rgb_image_fn: Callable[[str], Any] | None = None,
) -> dict[str, Any]:
    if clip_model_obj is None:
        from app.embedding.clip_model import clip_model as clip_model_obj
    if garment_detector_obj is None:
        from app.detector.garment_detector import garment_detector as garment_detector_obj
    if images_v2_client_obj is None:
        from app.qdrant.images_v2_client import images_v2_client as images_v2_client_obj
    if qdrant_wrapper is None:
        from app.qdrant.client import qdrant_client_wrapper as qdrant_wrapper
    if load_rgb_image_fn is None:
        load_rgb_image_fn = load_rgb_image_sync

    pil_image = load_rgb_image_fn(storage_path) if storage_path else None
    enable_v2 = os.environ.get("ENABLE_IMAGES_V2", "true").lower() in ("true", "1", "yes")
    use_v2 = (pil_image is not None) and (not garment_detector_obj.is_stub) and enable_v2
    detected_label: str | None = None
    rerank_window = min(effective_limit, MAX_RERANK_WINDOW)
    best_per_image: dict[int, tuple[float, dict]] = {}
    crop_vector: list[float] | None = None

    if use_v2:
        if target_category:
            garment = garment_detector_obj.detect_target(pil_image, target_category)
        else:
            garment = garment_detector_obj.detect_best(pil_image)
        detected_label = garment.label.value
        if detected_label != "full":
            crop_vector = clip_model_obj.get_image_embedding(garment.crop)
            v2_hits = images_v2_client_obj.search(query_vector=crop_vector, limit=rerank_window, label_filter=None)
            for orig_id, score, payload in v2_hits:
                orig_key = int(orig_id)
                previous = best_per_image.get(orig_key)
                if previous is None or float(score) > previous[0]:
                    best_per_image[orig_key] = (float(score), payload or {})

    if crop_vector is not None and best_per_image and len(best_per_image) >= min(5, rerank_window):
        v_query = crop_vector
        candidate_ids = list(best_per_image.keys())
        cosine_scores = {img_id: score for img_id, (score, _) in best_per_image.items()}
        payload_by_id = {img_id: pl for img_id, (_, pl) in best_per_image.items()}
        search_mode = "images_v2"
    else:
        v_query = image_embedding if image_embedding else clip_model_obj.get_image_embedding(pil_image)
        full_hits = qdrant_wrapper.client.search(
            collection_name=qdrant_wrapper.collection_name,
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

    query_filters = image_attribute_filters(clip_model_obj.predict_all_attributes(v_query))
    logger.info("[SearchByImage] mode=%s detected_label=%s candidates=%d", search_mode, detected_label, len(candidate_ids))
    if not candidate_ids:
        return {"results": [], "totalElements": 0, "offset": offset, "queryAttributes": query_filters}

    active_ids, metadata_by_id = fetch_active_metadata_by_id(candidate_ids)
    active_candidates = [img_id for img_id in candidate_ids if img_id in active_ids]
    if not active_candidates:
        return {"results": [], "totalElements": 0, "offset": offset, "queryAttributes": query_filters}

    weights = {"category": 2.0}
    label_bonus_val = 0.05
    all_scores = [cosine_scores.get(img_id, 0.0) for img_id in active_candidates]
    min_cos = min(all_scores) if all_scores else 0.0
    max_cos = max(all_scores) if all_scores else 1.0
    cos_range = (max_cos - min_cos) or 1e-6

    ranked: list[tuple[int, float]] = []
    for img_id in active_candidates:
        cos = cosine_scores.get(img_id, 0.0)
        norm_cos = (cos - min_cos) / cos_range
        meta = metadata_by_id.get(img_id, {})

        total_w, matched_w = 0.0, 0.0
        for key in RERANK_KEYS:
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
    results, total_elements = slice_ranked_results(ranked, offset, page_size)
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
    qdrant_wrapper: Any = None,
) -> dict[str, Any]:
    from sqlalchemy import select
    from app.clients.postgres_client import SessionLocal, ImageEntity as PgImageEntity

    if qdrant_wrapper is None:
        from app.qdrant.client import qdrant_client_wrapper as qdrant_wrapper

    points = qdrant_wrapper.client.retrieve(
        collection_name=qdrant_wrapper.collection_name,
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

    query_meta = row[0] if row and row[0] else {}
    query_filters = {k: [v] for k, v in query_meta.items() if v and k != "view_angle"}
    rerank_window = min(effective_limit, MAX_RERANK_WINDOW)

    qdrant_hits = qdrant_wrapper.client.search(
        collection_name=qdrant_wrapper.collection_name,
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

    active_ids, metadata_by_id = fetch_active_metadata_by_id(candidate_ids)
    active_candidates = [img_id for img_id in candidate_ids if img_id in active_ids]
    if not active_candidates:
        return {"results": [], "totalElements": 0, "offset": offset, "queryAttributes": query_filters}

    weights = {"category": 2.0}
    all_scores = [cosine_scores.get(img_id, 0.0) for img_id in active_candidates]
    min_cos = min(all_scores) if all_scores else 0.0
    max_cos = max(all_scores) if all_scores else 1.0
    cos_range = (max_cos - min_cos) or 1e-6

    ranked: list[tuple[int, float]] = []
    for img_id in active_candidates:
        cos = cosine_scores.get(img_id, 0.0)
        norm_cos = (cos - min_cos) / cos_range
        meta = metadata_by_id.get(img_id, {})

        total_w, matched_w = 0.0, 0.0
        for key in RERANK_KEYS:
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
    results, total_elements = slice_ranked_results(ranked, offset, page_size)
    return {
        "results": results,
        "totalElements": total_elements,
        "offset": offset,
        "queryAttributes": query_filters,
    }


def composed_prepare_sync(
    storage_path: str | None,
    image_embedding: list[float] | None,
    modification_text: str,
    clip_model_obj: Any = None,
    load_rgb_image_fn: Callable[[str], Any] | None = None,
):
    import importlib

    clip_mod = importlib.import_module("app.embedding.clip_model")

    if clip_model_obj is None:
        clip_model_obj = clip_mod.clip_model
    if load_rgb_image_fn is None:
        load_rgb_image_fn = load_rgb_image_sync

    if image_embedding:
        v_img = image_embedding
    else:
        pil_image = load_rgb_image_fn(storage_path)
        v_img = clip_model_obj.get_image_embedding(pil_image)
    img_attrs = clip_model_obj.predict_all_attributes(v_img)

    parser = getattr(clip_mod, "composed_intent_parser", None)
    if parser is not None:
        reference = image_attribute_filters(img_attrs)
        applicable_reference = {key: values[0] for key, values in reference.items()}
        if img_attrs.get("material"):
            applicable_reference["material"] = img_attrs["material"]
        intent = parser.parse(modification_text, applicable_reference)
        text_filters = dict(intent.change)
        if intent.keep or intent.has_exclusion or intent.unverified_clauses or intent.alternatives:
            # Keep explicit and unsupported edits on the structured path.
            text_filters["_has_explicit_intent"] = ["true"]
        return v_img, img_attrs, text_filters

    text_filters = clip_model_obj.extract_tags_from_text(modification_text)
    return v_img, img_attrs, text_filters


def prefer_reference_structure(ranked, reference, metadata):
    """Prefer matching garment details within the first five verified results."""
    if len(ranked) < 2:
        return ranked
    known = {key: reference[key] for key in STRUCTURE_WEIGHTS if reference.get(key)}

    def agreement(values):
        return sum(STRUCTURE_WEIGHTS[key] for key, value in known.items() if values.get(key) == value)

    head_agreement = agreement(metadata.get(ranked[0][0], {}))
    if head_agreement == sum(STRUCTURE_WEIGHTS[key] for key in known):
        return ranked

    candidates = [
        (position, metadata.get(image_id, {}))
        for position, (image_id, _) in enumerate(ranked[:STRUCTURE_RERANK_WINDOW])
        if position > 0
    ]
    for fields in (("sleeve", "neckline", "pattern"), ("sleeve", "neckline"), ("sleeve",)):
        required = {key: known[key] for key in fields if key in known}
        for position, attributes in candidates:
            if required and all(attributes.get(key) == value for key, value in required.items()) and agreement(attributes) > head_agreement:
                return [ranked[position], *ranked[:position], *ranked[position+1:]]
    return ranked


def composed_rank_sync(
    v_img: list[float],
    img_attrs: dict,
    text_filters: dict,
    image_weight: float,
    excluded_image_id: int | None,
    effective_limit: int,
    offset: int,
    page_size: int,
    clip_model_obj: Any = None,
    qdrant_wrapper: Any = None,
    modification_text: str | None = None,
    include_closest: bool = False,
) -> dict[str, Any]:
    import importlib
    import torch
    import torch.nn.functional as F
    from qdrant_client.http.models import FieldCondition, Filter, MatchAny
    from app.embedding.clip_model import NO_SLEEVE_NECK, expand_category_group
    from app.services.composed_intent import rank_candidates

    clip_mod = importlib.import_module("app.embedding.clip_model")

    if clip_model_obj is None:
        clip_model_obj = clip_mod.clip_model
    if qdrant_wrapper is None:
        from app.qdrant.client import qdrant_client_wrapper as qdrant_wrapper

    clean_text_filters = {k: v for k, v in (text_filters or {}).items() if k != "_has_explicit_intent"}
    w = max(0.0, min(1.0, float(image_weight)))
    rerank_window = min(effective_limit, MAX_RERANK_WINDOW)
    search_limit = rerank_window + 1 if excluded_image_id is not None else rerank_window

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
                if len(ids) >= rerank_window:
                    break
        return ids, scores

    parser = getattr(clip_mod, "composed_intent_parser", None)
    prompt_fn = getattr(clip_mod, "composed_target_prompt", None)

    if parser is not None and prompt_fn is not None and modification_text is not None:
        reference = image_attribute_filters(img_attrs)
        applicable_reference = {key: values[0] for key, values in reference.items()}
        if img_attrs.get("material"):
            applicable_reference["material"] = img_attrs["material"]

        intent = parser.parse(modification_text, applicable_reference)
        target = intent.target_attributes(reference)
        explicit = intent.keep | intent.change
        requested = intent.requested_attributes()
        has_constraints = bool(requested or intent.exclude)
        categories = target.get("category", [])
        if categories and all(cat in NO_SLEEVE_NECK for cat in categories):
            for key in ("sleeve", "neckline"):
                if key not in requested:
                    target.pop(key, None)

        prompt = prompt_fn(target)
        if intent.unverified_clauses:
            prompt = prompt_fn(explicit) + ", " + modification_text.strip()
        elif not requested and not intent.has_exclusion:
            if clean_text_filters.get("style"):
                target["style"] = clean_text_filters["style"]
                prompt = prompt_fn(target)
            if modification_text.strip():
                prompt += ", " + modification_text.strip()

        t_img = F.normalize(torch.tensor(v_img, dtype=torch.float32).unsqueeze(0), dim=-1)
        t_text = F.normalize(torch.tensor(clip_model_obj.get_text_embedding(prompt), dtype=torch.float32).unsqueeze(0), dim=-1)
        composed_vector = F.normalize(w * t_img + (1.0 - w) * t_text, dim=-1).squeeze(0)
        category_filter = {"category": expand_category_group(categories)} if categories else {}
        visual_filter = None if has_constraints else composed_qdrant_filter(category_filter, {})
        visual_hits = qdrant_wrapper.client.search(
            collection_name=qdrant_wrapper.collection_name,
            query_vector=composed_vector.tolist(),
            limit=search_limit,
            query_filter=visual_filter,
            with_payload=False,
            with_vectors=False,
        )
        if not visual_hits and visual_filter is not None:
            visual_hits = qdrant_wrapper.client.search(
                collection_name=qdrant_wrapper.collection_name,
                query_vector=composed_vector.tolist(),
                limit=search_limit,
                with_payload=False,
                with_vectors=False,
            )
        candidate_ids, cosine_scores = _dedup(visual_hits)
        targeted_count = 0
        if has_constraints:
            # Rank filtered candidates with the same composed cosine as the visual branch.
            required_filter = composed_qdrant_filter(explicit, intent.exclude, intent.alternatives)
            target_parts = requested.copy()
            if categories:
                target_parts.setdefault("category", categories)
            semantic_vector = clip_model_obj.get_text_embedding(prompt_fn(target_parts))
            targeted_hits = qdrant_wrapper.client.search(
                collection_name=qdrant_wrapper.collection_name,
                query_vector=semantic_vector,
                limit=search_limit,
                query_filter=required_filter,
                with_payload=False,
                with_vectors=True,
            )
            additional = [
                hit for hit in targeted_hits
                if hit.id != excluded_image_id and int(hit.id) not in cosine_scores
                and isinstance(hit.vector, list) and len(hit.vector) == composed_vector.numel()
            ][:rerank_window]
            if additional:
                vectors = F.normalize(torch.tensor([hit.vector for hit in additional], dtype=torch.float32), dim=-1)
                additional_scores = (vectors @ composed_vector).tolist()
                for hit, score in zip(additional, additional_scores, strict=True):
                    image_id = int(hit.id)
                    candidate_ids.append(image_id)
                    cosine_scores[image_id] = score
                targeted_count = len(additional)

        composition = {
            "keep": intent.keep,
            "change": intent.change,
            "exclude": intent.exclude,
            "alternatives": intent.alternatives,
            "closestMatchIssues": [],
            "matchMode": "semantic",
            "closestAvailable": False,
            "unverifiedClauses": intent.unverified_clauses,
        }
        text_keys = list(intent.change)

        use_reference_shape = (
            not include_closest
            and excluded_image_id is not None
            and intent.keep_shape
            and not (intent.exclude or intent.alternatives or intent.unverified_clauses)
            and intent.keep.keys() <= {"category"}
            and intent.change.keys() == {"color"}
            and len(intent.change["color"]) == 1
        )
        metadata_ids = [*candidate_ids, excluded_image_id] if use_reference_shape else candidate_ids
        active_ids, metadata_by_id = fetch_active_metadata_by_id(metadata_ids)
        active_candidates = [img_id for img_id in candidate_ids if img_id in active_ids]
        active_scores = {img_id: cosine_scores[img_id] for img_id in active_candidates}
        active_metadata = {img_id: metadata_by_id.get(img_id, {}) for img_id in active_candidates}
        ranked_with_issues = rank_candidates(active_scores, active_metadata, target, intent)
        if has_constraints or intent.unverified_clauses:
            if intent.unverified_clauses:
                exact, nearest = [], ranked_with_issues
                composition["matchMode"] = "needsClarification"
            else:
                exact = [item for item in ranked_with_issues if not item[2]]
                nearest = [item for item in ranked_with_issues if item[2]]
                composition["matchMode"] = "verified"
            composition["closestAvailable"] = bool(nearest)
            ranked_with_issues = nearest if include_closest else exact
            if include_closest:
                composition["matchMode"] = "closest"
                if offset < len(nearest):
                    composition["closestMatchIssues"] = nearest[offset][2]
            logger.info(
                "[ComposedSearch] active=%d added_by_target=%d verified=%d closest=%d",
                len(active_candidates), targeted_count, len(exact), len(nearest),
            )
        ranked_pairs = [(img_id, score) for img_id, score, _ in ranked_with_issues]
        if use_reference_shape:
            ranked_pairs = prefer_reference_structure(
                ranked_pairs, metadata_by_id.get(excluded_image_id, {}), metadata_by_id,
            )
        ranked_pairs = ranked_pairs[:rerank_window]
        results, total_elements = slice_ranked_results(ranked_pairs, offset, page_size)
        return {
            "results": results,
            "totalElements": total_elements,
            "offset": offset,
            "targetAttributes": target,
            "textKeys": text_keys,
            "composition": composition,
        }

    attributes = image_attribute_filters(img_attrs)
    text_keys: list[str] = []

    for key, vals in clean_text_filters.items():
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

    target_prompt = build_target_prompt(attributes)
    v_text_target = clip_model_obj.get_text_embedding(target_prompt)

    t_img = F.normalize(torch.tensor(v_img, dtype=torch.float32).unsqueeze(0), dim=-1)
    t_text = F.normalize(torch.tensor(v_text_target, dtype=torch.float32).unsqueeze(0), dim=-1)
    v_composed = F.normalize(w * t_img + (1.0 - w) * t_text, dim=-1).squeeze(0).tolist()

    hard_category: list[str] = []
    if attributes.get("category"):
        hard_category = expand_category_group(attributes["category"])

    qdrant_filter = None
    if hard_category:
        qdrant_filter = Filter(must=[FieldCondition(key="category", match=MatchAny(any=hard_category))])

    qdrant_hits = qdrant_wrapper.client.search(
        collection_name=qdrant_wrapper.collection_name,
        query_vector=v_composed,
        limit=search_limit,
        query_filter=qdrant_filter,
        with_payload=False,
        with_vectors=False,
    )

    candidate_ids, cosine_scores = _dedup(qdrant_hits)
    if not candidate_ids and hard_category:
        qdrant_hits = qdrant_wrapper.client.search(
            collection_name=qdrant_wrapper.collection_name,
            query_vector=v_composed,
            limit=search_limit,
            with_payload=False,
            with_vectors=False,
        )
        candidate_ids, cosine_scores = _dedup(qdrant_hits)

    fallback_composition = {
        "keep": {},
        "change": {k: clean_text_filters[k] for k in text_keys if k in clean_text_filters},
        "exclude": {},
        "closestMatchIssues": [],
    }

    if not candidate_ids:
        return {
            "results": [],
            "totalElements": 0,
            "offset": offset,
            "targetAttributes": attributes,
            "textKeys": text_keys,
            "composition": fallback_composition,
        }

    active_ids, metadata_by_id = fetch_active_metadata_by_id(candidate_ids)
    active_candidates = [img_id for img_id in candidate_ids if img_id in active_ids]
    if not active_candidates:
        return {
            "results": [],
            "totalElements": 0,
            "offset": offset,
            "targetAttributes": attributes,
            "textKeys": text_keys,
            "composition": fallback_composition,
        }

    text_key_set = set(text_keys)
    weight_map = {}
    for k in RERANK_KEYS:
        w_val = 3.0 if k in text_key_set else 1.0
        if k == "category":
            w_val = max(w_val, 2.0)
        weight_map[k] = w_val

    all_scores = [cosine_scores.get(img_id, 0.0) for img_id in active_candidates]
    min_cos = min(all_scores) if all_scores else 0.0
    max_cos = max(all_scores) if all_scores else 1.0
    cos_range = (max_cos - min_cos) or 1e-6

    ranked: list[tuple[int, float]] = []
    for img_id in active_candidates:
        cos = cosine_scores.get(img_id, 0.0)
        norm_cos = (cos - min_cos) / cos_range
        candidate_meta = metadata_by_id.get(img_id, {})
        total_w, matched_w, penalized = 0.0, 0.0, False

        for key in RERANK_KEYS:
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
    results, total_elements = slice_ranked_results(ranked, offset, page_size)
    return {
        "results": results,
        "totalElements": total_elements,
        "offset": offset,
        "targetAttributes": attributes,
        "textKeys": text_keys,
        "composition": fallback_composition,
    }
