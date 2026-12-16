"""
Black-box acceptance & regression tests for Milestone 3 (Issue #29):
Scalable Vector DB Pagination in backend-ai.

Self-contained: stubs heavy ML/DB packages via sys.modules.setdefault(...) when absent
so pytest runs cleanly both standalone on perf/w10-29-vector-db-pagination and alongside
shared conftest.py after branch integration.
"""

from __future__ import annotations

import importlib
import math
import os
import sys
import tracemalloc
import types
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

BACKEND_AI_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_AI_ROOT not in sys.path:
    sys.path.insert(0, BACKEND_AI_ROOT)

os.environ.setdefault("POSTGRES_PASSWORD", "test-postgres-password")
os.environ.setdefault("MINIO_ACCESS_KEY", "test-minio-access")
os.environ.setdefault("MINIO_SECRET_KEY", "test-minio-secret")


def _build_torch_stub() -> tuple[types.ModuleType, types.ModuleType, types.ModuleType]:
    torch_mod = types.ModuleType("torch")
    nn_mod = types.ModuleType("torch.nn")
    f_mod = types.ModuleType("torch.nn.functional")

    class _FakeTensor:
        def __init__(self, data):
            self.data = data

        def unsqueeze(self, dim: int):
            return _FakeTensor([self.data] if dim == 0 else self.data)

        def squeeze(self, dim: int):
            if dim == 0 and isinstance(self.data, list) and len(self.data) == 1 and isinstance(self.data[0], list):
                return _FakeTensor(self.data[0])
            return self

        def tolist(self):
            return self.data

        def __mul__(self, scalar: float):
            if isinstance(self.data[0], list):
                return _FakeTensor([[x * scalar for x in row] for row in self.data])
            return _FakeTensor([x * scalar for x in self.data])

        def __rmul__(self, scalar: float):
            return self.__mul__(scalar)

        def __add__(self, other):
            if isinstance(self.data[0], list):
                return _FakeTensor([
                    [a + b for a, b in zip(r1, r2)]
                    for r1, r2 in zip(self.data, other.data)
                ])
            return _FakeTensor([a + b for a, b in zip(self.data, other.data)])

    def _tensor(data, dtype=None):
        return _FakeTensor([float(x) for x in data])

    def _normalize(t: _FakeTensor, dim: int = -1):
        def _norm_row(row):
            denom = math.sqrt(sum(x * x for x in row)) or 1.0
            return [x / denom for x in row]

        if isinstance(t.data[0], list):
            return _FakeTensor([_norm_row(r) for r in t.data])
        return _FakeTensor(_norm_row(t.data))

    torch_mod.float32 = "float32"
    torch_mod.tensor = _tensor
    torch_mod.cuda = SimpleNamespace(is_available=lambda: False)
    f_mod.normalize = _normalize
    nn_mod.functional = f_mod
    torch_mod.nn = nn_mod
    return torch_mod, nn_mod, f_mod


def _install_default_stubs() -> None:
    if "torch" not in sys.modules:
        try:
            import torch  # noqa: F401
        except ImportError:
            t_mod, nn_mod, f_mod = _build_torch_stub()
            sys.modules.setdefault("torch", t_mod)
            sys.modules.setdefault("torch.nn", nn_mod)
            sys.modules.setdefault("torch.nn.functional", f_mod)

    for pkg_name, attrs in [
        ("transformers", {
            "CLIPModel": MagicMock(),
            "CLIPProcessor": MagicMock(),
            "MarianMTModel": MagicMock(),
            "MarianTokenizer": MagicMock(),
        }),
        ("open_clip", {"create_model_and_transforms": MagicMock(), "get_tokenizer": MagicMock()}),
        ("ultralytics", {"YOLO": MagicMock()}),
        ("onnxruntime", {"InferenceSession": MagicMock()}),
        ("minio", {"Minio": MagicMock()}),
        ("psycopg2", {"connect": MagicMock()}),
        ("psycopg", {"connect": MagicMock()}),
    ]:
        if pkg_name not in sys.modules:
            try:
                importlib.import_module(pkg_name)
            except ImportError:
                mod = types.ModuleType(pkg_name)
                for k, v in attrs.items():
                    setattr(mod, k, v)
                sys.modules.setdefault(pkg_name, mod)

    if "qdrant_client" not in sys.modules:
        try:
            import qdrant_client  # noqa: F401
        except ImportError:
            qc = types.ModuleType("qdrant_client")
            qc.QdrantClient = MagicMock()
            qc_http = types.ModuleType("qdrant_client.http")
            qc_models = types.ModuleType("qdrant_client.http.models")

            class _ModelObj:
                def __init__(self, **kwargs):
                    for k, v in kwargs.items():
                        setattr(self, k, v)

            qc_models.Distance = SimpleNamespace(COSINE="Cosine")
            qc_models.PointStruct = _ModelObj
            qc_models.VectorParams = _ModelObj
            qc_models.Filter = _ModelObj
            qc_models.FieldCondition = _ModelObj
            qc_models.MatchValue = _ModelObj
            qc_models.MatchAny = _ModelObj
            qc_http.models = qc_models
            qc.http = qc_http
            sys.modules.setdefault("qdrant_client", qc)
            sys.modules.setdefault("qdrant_client.http", qc_http)
            sys.modules.setdefault("qdrant_client.http.models", qc_models)


_install_default_stubs()


def _build_10k_dataset(num_records: int = 10_000):
    categories = ("áo sơ mi", "áo thun", "quần jean", "váy đầm", "áo khoác")
    colors = ("xanh dương", "đen", "trắng", "be", "đỏ")
    patterns = ("sọc", "trơn", "hoa", "caro")
    points = []
    pg_rows = {}
    for idx in range(1, num_records + 1):
        score = round(0.999 - (idx / (num_records * 1.1)) * 0.5, 6)
        meta = {
            "category": categories[idx % len(categories)],
            "color": colors[idx % len(colors)],
            "pattern": patterns[idx % len(patterns)],
            "style": "thường ngày",
            "sleeve": "dài tay",
            "neckline": "có cổ",
            "gender": "nữ" if idx % 2 == 0 else "nam",
            "view_angle": "mặt trước",
        }
        points.append({
            "id": idx,
            "score": score,
            "vector": [0.05] * 8,
            "payload": meta,
        })
        pg_rows[idx] = meta
    return points, pg_rows


class _FakeQdrantClient:
    def __init__(self, dataset: list[dict]):
        self.dataset = dataset
        self.count_calls: list[dict] = []
        self.search_calls: list[dict] = []
        self.retrieve_calls: list[dict] = []
        self.missing_ids: set[int] = set()

    @classmethod
    def _lookup_key(cls, payload: dict, key: str):
        cur = payload
        for part in key.split("."):
            if not isinstance(cur, dict) or part not in cur:
                return None
            cur = cur[part]
        return cur

    @classmethod
    def _matches_filter(cls, payload: dict, qdrant_filter) -> bool:
        if qdrant_filter is None:
            return True
        if getattr(qdrant_filter, "key", None) is not None:
            val = cls._lookup_key(payload, qdrant_filter.key)
            match = getattr(qdrant_filter, "match", None)
            if hasattr(match, "value") and match.value is not None:
                return val == match.value
            if hasattr(match, "any") and match.any is not None:
                return val in match.any
            return True
        must = getattr(qdrant_filter, "must", None) or []
        for cond in must:
            if not cls._matches_filter(payload, cond):
                return False
        should = getattr(qdrant_filter, "should", None) or []
        if should and not any(cls._matches_filter(payload, cond) for cond in should):
            return False
        return True

    def count(self, collection_name: str, count_filter=None, exact: bool = False):
        self.count_calls.append({"collection_name": collection_name, "filter": count_filter, "exact": exact})
        matched = sum(1 for p in self.dataset if self._matches_filter(p["payload"], count_filter))
        return SimpleNamespace(count=matched)

    def search(
        self,
        collection_name: str,
        query_vector,
        limit: int = 10,
        offset: int = 0,
        query_filter=None,
        with_payload: bool = False,
        with_vectors: bool = False,
    ):
        self.search_calls.append({
            "collection_name": collection_name,
            "limit": limit,
            "offset": offset,
            "filter": query_filter,
        })
        filtered = [p for p in self.dataset if self._matches_filter(p["payload"], query_filter)]
        window = filtered[offset : offset + limit]
        return [
            SimpleNamespace(
                id=p["id"],
                score=p["score"],
                payload=p["payload"] if with_payload else None,
                vector=p["vector"] if with_vectors else None,
            )
            for p in window
        ]

    def retrieve(self, collection_name: str, ids: list[int], with_vectors: bool = True):
        self.retrieve_calls.append({"collection_name": collection_name, "ids": list(ids)})
        found = []
        for req_id in ids:
            if req_id in self.missing_ids:
                continue
            if 1 <= req_id <= len(self.dataset):
                p = self.dataset[req_id - 1]
                found.append(SimpleNamespace(id=p["id"], vector=p["vector"] if with_vectors else None))
        return found


@pytest.fixture
def search_env():
    saved_modules: dict[str, types.ModuleType | None] = {}

    def _set_module(name: str, mod: types.ModuleType):
        if name not in saved_modules:
            saved_modules[name] = sys.modules.get(name)
        sys.modules[name] = mod

    # Ensure torch has working tensor + F.normalize math even if conftest installed a MagicMock stub
    existing_torch = sys.modules.get("torch")
    if existing_torch is None or not hasattr(existing_torch, "tensor") or isinstance(getattr(existing_torch, "tensor", None), MagicMock):
        t_mod, nn_mod, f_mod = _build_torch_stub()
        _set_module("torch", t_mod)
        _set_module("torch.nn", nn_mod)
        _set_module("torch.nn.functional", f_mod)

    dataset, pg_rows = _build_10k_dataset(10_000)
    fake_qdrant = _FakeQdrantClient(dataset)
    db_queried_id_batches: list[list[int]] = []

    class _FakeClipModel:
        def get_text_embedding(self, text: str) -> list[float]:
            return [0.05] * 8

        def get_image_embedding(self, img) -> list[float]:
            return [0.05] * 8

        def predict_all_attributes(self, vec: list[float]) -> dict:
            return {
                "category": "áo sơ mi",
                "color": "trắng",
                "pattern": "trơn",
                "style": "thường ngày",
                "sleeve": "dài tay",
                "neckline": "có cổ",
                "gender": "nữ",
            }

        def extract_tags_from_text(self, text: str) -> dict[str, list[str]]:
            lowered = text.lower()
            tags: dict[str, list[str]] = {}
            if "áo sơ mi" in lowered:
                tags["category"] = ["áo sơ mi"]
            if "áo kẻ" in lowered or "sọc" in lowered:
                tags["pattern"] = ["sọc"]
            if "xanh dương" in lowered:
                tags["color"] = ["xanh dương"]
            return tags

    clip_mod = types.ModuleType("app.embedding.clip_model")
    clip_mod.clip_model = _FakeClipModel()
    clip_mod.NO_SLEEVE_NECK = {"quần jean", "quần âu", "quần short", "chân váy", "giày sneaker", "mũ", "mũ lưỡi trai", "túi xách"}
    clip_mod.expand_category_group = lambda cats: list(cats)
    _set_module("app.embedding.clip_model", clip_mod)

    detector_mod = types.ModuleType("app.detector.garment_detector")
    detector_mod.GarmentLabel = SimpleNamespace(UPPER="upper_clothes", LOWER="lower_clothes", DRESS="dress", FULL="full")
    detector_mod.garment_detector = SimpleNamespace(is_stub=True)
    _set_module("app.detector.garment_detector", detector_mod)

    v2_mod = types.ModuleType("app.qdrant.images_v2_client")
    v2_mod.images_v2_client = SimpleNamespace(search=lambda **kwargs: [])
    _set_module("app.qdrant.images_v2_client", v2_mod)

    qdrant_wrap_mod = types.ModuleType("app.qdrant.client")
    qdrant_wrap_mod.qdrant_client_wrapper = SimpleNamespace(client=fake_qdrant, collection_name="images")
    _set_module("app.qdrant.client", qdrant_wrap_mod)

    minio_mod = types.ModuleType("app.clients.minio_client")
    minio_mod.minio_client_wrapper = SimpleNamespace(download_image=lambda path: b"")
    _set_module("app.clients.minio_client", minio_mod)

    from sqlalchemy import BigInteger, Boolean, Column, JSON
    from sqlalchemy.orm import declarative_base

    base = declarative_base()

    class _FakePgImageEntity(base):
        __tablename__ = "images"
        id = Column(BigInteger, primary_key=True)
        metadata_ai = Column(JSON)
        is_deleted = Column(Boolean)

    class _FakeResult:
        def __init__(self, rows):
            self._rows = rows

        def fetchall(self):
            return self._rows

        def fetchone(self):
            return self._rows[0] if self._rows else None

    class _FakeSession:
        def execute(self, stmt):
            params = stmt.compile().params
            raw_id_param = next(iter(params.values()), [])
            if isinstance(raw_id_param, (list, tuple, set)):
                ids = [int(x) for x in raw_id_param]
                db_queried_id_batches.append(ids)
                rows = [(img_id, pg_rows.get(img_id)) for img_id in ids if img_id in pg_rows]
                return _FakeResult(rows)
            single_id = int(raw_id_param)
            db_queried_id_batches.append([single_id])
            meta = pg_rows.get(single_id)
            return _FakeResult([(meta,)] if meta is not None else [])

        def close(self):
            pass

    pg_mod = types.ModuleType("app.clients.postgres_client")
    pg_mod.ImageEntity = _FakePgImageEntity
    pg_mod.SessionLocal = lambda: _FakeSession()
    _set_module("app.clients.postgres_client", pg_mod)

    saved_modules["app.api.routes.search"] = sys.modules.get("app.api.routes.search")
    sys.modules.pop("app.api.routes.search", None)
    search_route_mod = importlib.import_module("app.api.routes.search")

    app = FastAPI()
    app.include_router(search_route_mod.search_router)
    client = TestClient(app)

    try:
        yield SimpleNamespace(
            client=client,
            qdrant=fake_qdrant,
            dataset=dataset,
            pg_rows=pg_rows,
            db_queried_id_batches=db_queried_id_batches,
            search_module=search_route_mod,
        )
    finally:
        for mod_name, original in saved_modules.items():
            if original is None:
                sys.modules.pop(mod_name, None)
            else:
                sys.modules[mod_name] = original


def test_by_text_paginates_10k_dataset_with_bounded_payload_and_memory(search_env):
    # Dataset has 10,000 items; all match empty/broad filter or 2,000 match category="áo sơ mi".
    # Use a query without category/color filters so all 10,000 items match view_angle="mặt trước".
    p0 = search_env.client.post(
        "/api/v1/search/by-text",
        json={"query": "streetwear outfit", "limit": 500, "offset": 0, "pageSize": 20},
    )
    assert p0.status_code == 200
    d0 = p0.json()
    assert d0["totalElements"] == 500
    assert d0["offset"] == 0
    assert len(d0["results"]) == 20
    assert [item["imageId"] for item in d0["results"]] == list(range(1, 21))
    assert len(p0.content) < 4096

    tracemalloc.start()
    p10 = search_env.client.post(
        "/api/v1/search/by-text",
        json={"query": "streetwear outfit", "limit": 500, "offset": 200, "pageSize": 20},
    )
    _, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    assert p10.status_code == 200
    d10 = p10.json()
    assert d10["totalElements"] == 500
    assert d10["offset"] == 200
    assert len(d10["results"]) == 20
    assert [item["imageId"] for item in d10["results"]] == list(range(201, 221))
    assert len(p10.content) < 4096
    assert peak_bytes < 512 * 1024

    # Verify Qdrant received native offset=200, limit=20 (never 10,000)
    last_qdrant_search = search_env.qdrant.search_calls[-1]
    assert last_qdrant_search["offset"] == 200
    assert last_qdrant_search["limit"] == 20


def test_by_text_deep_page_empty_hits_does_not_retrigger_fallback(search_env):
    # At offset=980 with limit=500 across 10,000 matching records, offset >= bounded_total (500):
    # results must be [], totalElements=500, and count() must run ONLY ONCE (no fallback cascade!).
    search_env.qdrant.count_calls.clear()
    search_env.qdrant.search_calls.clear()

    deep = search_env.client.post(
        "/api/v1/search/by-text",
        json={"query": "áo sơ mi", "limit": 500, "offset": 980, "pageSize": 20},
    )
    assert deep.status_code == 200
    body = deep.json()
    assert body["results"] == []
    assert body["totalElements"] == 500
    assert body["offset"] == 980
    assert len(search_env.qdrant.count_calls) == 1
    assert len(search_env.qdrant.search_calls) == 0

    # When total_count IS genuinely 0 (e.g. non-matching view_angle), fallback runs ONLY when total_count == 0
    for p in search_env.dataset:
        p["payload"]["view_angle"] = "mặt sau"
    search_env.qdrant.count_calls.clear()
    search_env.qdrant.search_calls.clear()

    fallback_resp = search_env.client.post(
        "/api/v1/search/by-text",
        json={"query": "áo sơ mi", "limit": 500, "offset": 200, "pageSize": 20},
    )
    assert fallback_resp.status_code == 200
    fb_body = fallback_resp.json()
    assert fb_body["totalElements"] == 500
    assert fb_body["offset"] == 200
    assert len(fb_body["results"]) == 20
    # 1st count (with view_angle) == 0 -> drops view_angle -> 2nd count == 2000 (> 0) -> stops fallback
    assert len(search_env.qdrant.count_calls) == 2


def test_by_image_paginates_10k_dataset_with_bounded_rerank_and_payload(search_env):
    p0 = search_env.client.post(
        "/api/v1/search/by-image",
        json={"imageEmbedding": [0.05] * 8, "limit": 200, "offset": 0, "pageSize": 20},
    )
    assert p0.status_code == 200
    d0 = p0.json()
    assert d0["totalElements"] == 200
    assert d0["offset"] == 0
    assert len(d0["results"]) == 20
    assert len(p0.content) < 4096

    p9 = search_env.client.post(
        "/api/v1/search/by-image",
        json={"imageEmbedding": [0.05] * 8, "limit": 200, "offset": 180, "pageSize": 20},
    )
    assert p9.status_code == 200
    d9 = p9.json()
    assert d9["totalElements"] == 200
    assert d9["offset"] == 180
    assert len(d9["results"]) == 20
    ids_p0 = {r["imageId"] for r in d0["results"]}
    ids_p9 = {r["imageId"] for r in d9["results"]}
    assert ids_p0.isdisjoint(ids_p9)

    for deep_offset in (200, 980):
        deep = search_env.client.post(
            "/api/v1/search/by-image",
            json={"imageEmbedding": [0.05] * 8, "limit": 200, "offset": deep_offset, "pageSize": 20},
        )
        assert deep.status_code == 200
        dd = deep.json()
        assert dd["results"] == []
        assert dd["totalElements"] == 200
        assert dd["offset"] == deep_offset

    # Rerank window and Postgres metadata hydration strictly bounded to <= 200 (never 10,000)
    assert all(call["limit"] <= 200 for call in search_env.qdrant.search_calls)
    assert all(len(batch) <= 200 for batch in search_env.db_queried_id_batches)


@pytest.mark.parametrize("distinct_images", [0, 2, 5])
def test_by_image_matches_embedding_to_selected_index(search_env, monkeypatch, distinct_images):
    search = search_env.search_module
    full_image = object()
    crop = object()
    full_vector = [0.3] * 8
    crop_vector = [0.7] * 8
    garment = SimpleNamespace(label=SimpleNamespace(value="upper_clothes"), crop=crop)
    crop_hits = [(index % distinct_images + 1, 0.8, {}) for index in range(5)] if distinct_images else []
    query_full = MagicMock(wraps=search_env.qdrant.search)
    query_crops = MagicMock(return_value=crop_hits)
    predict_attributes = MagicMock(return_value={})

    monkeypatch.setenv("ENABLE_IMAGES_V2", "true")
    monkeypatch.setattr(search, "_load_rgb_image_from_minio", lambda path: full_image)
    monkeypatch.setattr(search, "garment_detector", SimpleNamespace(is_stub=False, detect_best=lambda image: garment))
    monkeypatch.setattr(search, "images_v2_client", SimpleNamespace(search=query_crops))
    monkeypatch.setattr(search_env.qdrant, "search", query_full)
    monkeypatch.setattr(search.clip_model, "get_image_embedding", lambda image: crop_vector if image is crop else full_vector)
    monkeypatch.setattr(search.clip_model, "predict_all_attributes", predict_attributes)

    result = search_env.client.post(
        "/api/v1/search/by-image", json={"storagePath": "query.jpeg", "limit": 10, "pageSize": 5},
    )

    assert result.status_code == 200
    query_crops.assert_called_once_with(query_vector=crop_vector, limit=10, label_filter=None)
    if distinct_images == 5:
        query_full.assert_not_called()
        predict_attributes.assert_called_once_with(crop_vector)
    else:
        assert query_full.call_args.kwargs["query_vector"] == full_vector
        predict_attributes.assert_called_once_with(full_vector)


def test_by_image_id_paginates_10k_dataset_and_excludes_self(search_env):
    p0 = search_env.client.post(
        "/api/v1/search/by-image-id",
        json={"imageId": 1, "limit": 200, "offset": 0, "pageSize": 20},
    )
    assert p0.status_code == 200
    d0 = p0.json()
    assert d0["totalElements"] == 200
    assert d0["offset"] == 0
    assert len(d0["results"]) == 20
    assert all(r["imageId"] != 1 for r in d0["results"])
    assert len(p0.content) < 4096

    for check_offset, expected_len in [(180, 20), (200, 0), (980, 0)]:
        resp = search_env.client.post(
            "/api/v1/search/by-image-id",
            json={"imageId": 1, "limit": 200, "offset": check_offset, "pageSize": 20},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert len(data["results"]) == expected_len
        assert data["totalElements"] == 200
        assert data["offset"] == check_offset
        assert all(r["imageId"] != 1 for r in data["results"])

    search_env.qdrant.missing_ids.add(999999)
    not_found = search_env.client.post(
        "/api/v1/search/by-image-id",
        json={"imageId": 999999, "limit": 200, "offset": 0, "pageSize": 20},
    )
    assert not_found.status_code == 404


def test_composed_paginates_10k_dataset_and_bounds_payload(search_env):
    p0 = search_env.client.post(
        "/api/v1/search/composed",
        json={
            "imageEmbedding": [0.05] * 8,
            "modificationText": "áo kẻ màu xanh dương",
            "imageWeight": 0.6,
            "excludedImageId": 1,
            "limit": 200,
            "offset": 0,
            "pageSize": 20,
        },
    )
    assert p0.status_code == 200
    d0 = p0.json()
    assert d0["totalElements"] == 200
    assert d0["offset"] == 0
    assert len(d0["results"]) == 20
    assert all(r["imageId"] != 1 for r in d0["results"])
    assert "pattern" in (d0["textKeys"] or [])
    assert "color" in (d0["textKeys"] or [])
    assert len(p0.content) < 4096

    for check_offset, expected_len in [(180, 20), (200, 0), (980, 0)]:
        resp = search_env.client.post(
            "/api/v1/search/composed",
            json={
                "imageEmbedding": [0.05] * 8,
                "modificationText": "áo kẻ màu xanh dương",
                "imageWeight": 0.6,
                "excludedImageId": 1,
                "limit": 200,
                "offset": check_offset,
                "pageSize": 20,
            },
        )
        assert resp.status_code == 200
        data = resp.json()
        assert len(data["results"]) == expected_len
        assert data["totalElements"] == 200
        assert data["offset"] == check_offset
        assert len(resp.content) < 4096


def test_pagination_bounds_and_invalid_offset(search_env):
    # Negative offset rejected by Pydantic validation (422)
    bad = search_env.client.post(
        "/api/v1/search/by-text",
        json={"query": "streetwear", "limit": 20, "offset": -1, "pageSize": 20},
    )
    assert bad.status_code == 422

    # Oversized limit and pageSize are clamped to MAX_SEARCH_LIMIT (500) and MAX_PAGE_SIZE (100)
    oversized = search_env.client.post(
        "/api/v1/search/by-text",
        json={"query": "streetwear", "limit": 5000, "offset": 0, "pageSize": 500},
    )
    assert oversized.status_code == 200
    data = oversized.json()
    assert data["totalElements"] == 500
    assert len(data["results"]) == 100


def test_normalize_pagination_clamps_page_size_when_none(search_env):
    from app.services.search_pipeline import MAX_PAGE_SIZE, normalize_pagination

    eff_limit, offset, page_size = normalize_pagination(limit=500, offset=0, page_size=None)
    assert eff_limit == 500
    assert offset == 0
    assert page_size == MAX_PAGE_SIZE == 100

    # End-to-end route without pageSize also caps response at MAX_PAGE_SIZE (100)
    resp = search_env.client.post(
        "/api/v1/search/by-text",
        json={"query": "streetwear", "limit": 500, "offset": 0},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["totalElements"] == 500
    assert len(body["results"]) == 100


def test_composed_excluded_image_id_returns_200_candidates_when_201_exist(search_env):
    from app.services.search_pipeline import composed_rank_sync

    # In _build_10k_dataset, id=5 has category="áo sơ mi" (5 % 5 == 0), matching hard_category.
    # Requesting limit=200 with excludedImageId=5 must fetch 201 and return 200 candidates.
    res_with_excluded = composed_rank_sync(
        v_img=[0.05] * 8,
        img_attrs={"category": "áo sơ mi", "color": "trắng"},
        text_filters={"color": ["xanh dương"]},
        image_weight=0.6,
        excluded_image_id=5,
        effective_limit=200,
        offset=180,
        page_size=20,
    )
    assert res_with_excluded["totalElements"] == 200
    assert len(res_with_excluded["results"]) == 20
    assert all(r["imageId"] != 5 for r in res_with_excluded["results"])

    # When excluded_image_id is NOT among the 201 Qdrant hits, candidates are still capped at 200.
    res_not_in_hits = composed_rank_sync(
        v_img=[0.05] * 8,
        img_attrs={"category": "áo sơ mi", "color": "trắng"},
        text_filters={"color": ["xanh dương"]},
        image_weight=0.6,
        excluded_image_id=1,
        effective_limit=200,
        offset=0,
        page_size=20,
    )
    assert res_not_in_hits["totalElements"] == 200
    assert len(res_not_in_hits["results"]) == 20
