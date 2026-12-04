"""
Self-contained black-box acceptance tests for backend-ai RabbitMQ worker (Issue #27).
Runs without requiring conftest.py or live RabbitMQ/MinIO/Qdrant/PostgreSQL/GPU.
"""

import asyncio
import io
import json
import math
import os
import sys
import time
import types
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from PIL import Image

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))


def _install_stub_if_missing(module_name: str, builder, installed_stubs: dict):
    """Install a temporary stub module into sys.modules only if absent or forced."""
    if module_name in sys.modules:
        return sys.modules[module_name]
    mod = builder()
    sys.modules[module_name] = mod
    installed_stubs[module_name] = None
    return mod


def _build_torch_stub():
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
    f_mod.normalize = _normalize
    nn_mod.functional = f_mod
    torch_mod.nn = nn_mod
    return torch_mod, nn_mod, f_mod


def _build_qdrant_models_stub():
    qdrant_pkg = types.ModuleType("qdrant_client")
    qdrant_http = types.ModuleType("qdrant_client.http")
    qdrant_models = types.ModuleType("qdrant_client.http.models")

    class _BaseModel:
        def __init__(self, **kwargs):
            for k, v in kwargs.items():
                setattr(self, k, v)

    qdrant_models.FieldCondition = _BaseModel
    qdrant_models.Filter = _BaseModel
    qdrant_models.MatchAny = _BaseModel
    qdrant_models.MatchValue = _BaseModel
    qdrant_http.models = qdrant_models
    qdrant_pkg.http = qdrant_http
    return qdrant_pkg, qdrant_http, qdrant_models


def _build_sqlalchemy_stub():
    sa = types.ModuleType("sqlalchemy")

    class _Col:
        def __init__(self, name: str):
            self.name = name

        def in_(self, values):
            return (self.name, "in", list(values))

        def __eq__(self, other):
            return (self.name, "eq", other)

    class _SelectStmt:
        def __init__(self, *cols):
            self.cols = cols
            self.wheres = []

        def where(self, cond):
            self.wheres.append(cond)
            return self

    sa.select = lambda *cols: _SelectStmt(*cols)
    sa._Col = _Col
    return sa


@pytest.fixture
def mq_env(monkeypatch):
    """
    Provides an isolated RabbitMQConsumerManager plus fake MinIO, Qdrant, CLIP,
    GarmentDetector, PostgreSQL, and Indexing service modules injected cleanly.
    """
    monkeypatch.setenv("MINIO_ACCESS_KEY", "test-access")
    monkeypatch.setenv("MINIO_SECRET_KEY", "test-secret")
    monkeypatch.setenv("CATVTON_SERVICE_URL", "http://catvton.local/api/tryon")
    monkeypatch.setenv("CATVTON_TIMEOUT_SECONDS", "30")

    saved = {}

    def _override(name: str, mod):
        saved[name] = sys.modules.get(name)
        sys.modules[name] = mod

    # Stub heavy optional libs only if not installed (or only partially stubbed by conftest)
    existing_torch = sys.modules.get("torch")
    if existing_torch is None:
        try:
            import torch  # noqa: F401
        except ImportError:
            t_mod, nn_mod, f_mod = _build_torch_stub()
            _override("torch", t_mod)
            _override("torch.nn", nn_mod)
            _override("torch.nn.functional", f_mod)
    elif not hasattr(existing_torch, "tensor"):
        t_mod, nn_mod, f_mod = _build_torch_stub()
        _override("torch", t_mod)
        _override("torch.nn", nn_mod)
        _override("torch.nn.functional", f_mod)

    if "open_clip" not in sys.modules:
        try:
            import open_clip  # noqa: F401
        except ImportError:
            oc_mod = types.ModuleType("open_clip")
            oc_mod.create_model_and_transforms = MagicMock()
            oc_mod.get_tokenizer = MagicMock()
            _override("open_clip", oc_mod)

    if "qdrant_client.http.models" not in sys.modules:
        try:
            from qdrant_client.http import models  # noqa: F401
        except ImportError:
            q_pkg, q_http, q_models = _build_qdrant_models_stub()
            _override("qdrant_client", q_pkg)
            _override("qdrant_client.http", q_http)
            _override("qdrant_client.http.models", q_models)

    if "sqlalchemy" not in sys.modules:
        try:
            import sqlalchemy  # noqa: F401
        except ImportError:
            _override("sqlalchemy", _build_sqlalchemy_stub())

    if "fastapi" not in sys.modules:
        try:
            import fastapi  # noqa: F401
        except ImportError:
            fa_mod = types.ModuleType("fastapi")

            class _HTTPException(Exception):
                def __init__(self, status_code: int = 400, detail: str = ""):
                    super().__init__(detail)
                    self.status_code = status_code
                    self.detail = detail

            class _UploadFile:
                pass

            fa_mod.HTTPException = _HTTPException
            fa_mod.UploadFile = _UploadFile
            _override("fastapi", fa_mod)

    # Fake app.clients.minio_client
    minio_mod = types.ModuleType("app.clients.minio_client")
    fake_minio = MagicMock()
    img_buf = io.BytesIO()
    Image.new("RGB", (24, 24), color=(10, 20, 30)).save(img_buf, format="JPEG")
    sample_jpeg = img_buf.getvalue()
    fake_minio.download_image.return_value = sample_jpeg
    fake_minio.upload_bytes.side_effect = lambda data, path, content_type="image/png": path
    minio_mod.minio_client_wrapper = fake_minio
    _override("app.clients.minio_client", minio_mod)

    # Fake app.clients.postgres_client
    pg_mod = types.ModuleType("app.clients.postgres_client")
    fake_db = MagicMock()
    fake_db.execute.return_value.fetchall.return_value = []
    fake_db.execute.return_value.fetchone.return_value = None
    pg_mod.SessionLocal = MagicMock(return_value=fake_db)

    sa_mod = sys.modules.get("sqlalchemy")
    if sa_mod is not None and hasattr(sa_mod, "column"):
        class _PgImageEntity:
            id = sa_mod.column("id")
            metadata_ai = sa_mod.column("metadata_ai")
            is_deleted = sa_mod.column("is_deleted")
    else:
        class _PgImageEntity:
            id = MagicMock()
            metadata_ai = MagicMock()
            is_deleted = MagicMock()

            def __init__(self):
                pass

        _PgImageEntity.id.in_ = lambda vals: ("id", "in", vals)
    pg_mod.ImageEntity = _PgImageEntity
    _override("app.clients.postgres_client", pg_mod)

    # Fake app.qdrant.client & app.qdrant.images_v2_client
    q_client_mod = types.ModuleType("app.qdrant.client")
    fake_qdrant_wrapper = MagicMock()
    fake_qdrant_wrapper.collection_name = "images"
    fake_qdrant_wrapper.client = MagicMock()
    q_client_mod.qdrant_client_wrapper = fake_qdrant_wrapper
    _override("app.qdrant.client", q_client_mod)

    q_v2_mod = types.ModuleType("app.qdrant.images_v2_client")
    fake_v2 = MagicMock()
    fake_v2.search.return_value = []
    q_v2_mod.images_v2_client = fake_v2
    _override("app.qdrant.images_v2_client", q_v2_mod)

    # Fake app.embedding.clip_model
    clip_mod = types.ModuleType("app.embedding.clip_model")
    fake_clip = MagicMock()
    fake_clip.get_text_embedding.return_value = [0.1, 0.2, 0.3, 0.4]
    fake_clip.get_image_embedding.return_value = [0.4, 0.3, 0.2, 0.1]
    fake_clip.extract_tags_from_text.return_value = {"category": ["ao thun"], "color": ["trang"]}
    fake_clip.predict_all_attributes.return_value = {"category": "ao thun", "color": "trang"}
    clip_mod.clip_model = fake_clip
    clip_mod.NO_SLEEVE_NECK = {"quan dai", "quan short", "chan vay", "giay"}
    clip_mod.expand_category_group = lambda cats: list(cats)
    _override("app.embedding.clip_model", clip_mod)

    # Fake app.detector.garment_detector
    det_mod = types.ModuleType("app.detector.garment_detector")
    fake_detector = MagicMock()
    fake_detector.is_stub = True
    det_mod.garment_detector = fake_detector
    _override("app.detector.garment_detector", det_mod)

    # Fake app.services.indexing_service
    idx_mod = types.ModuleType("app.services.indexing_service")
    fake_process_pending = MagicMock()
    idx_mod.process_pending_images = fake_process_pending
    _override("app.services.indexing_service", idx_mod)

    # Fake app.services.llm_intent_parser
    llm_mod = types.ModuleType("app.services.llm_intent_parser")
    llm_mod.parse_fashion_intent = AsyncMock(return_value={})
    _override("app.services.llm_intent_parser", llm_mod)

    try:
        from app.mq.consumer import RabbitMQConsumerManager

        manager = RabbitMQConsumerManager()
        manager._ai_exchange = MagicMock()
        manager._ai_exchange.publish = AsyncMock()
        manager._publish_channel = MagicMock()
        manager._publish_channel.default_exchange = MagicMock()
        manager._publish_channel.default_exchange.publish = AsyncMock()

        yield SimpleNamespace(
            manager=manager,
            minio=fake_minio,
            qdrant=fake_qdrant_wrapper.client,
            v2=fake_v2,
            clip=fake_clip,
            detector=fake_detector,
            db=fake_db,
            session_factory=pg_mod.SessionLocal,
            process_pending=fake_process_pending,
            sample_jpeg=sample_jpeg,
        )
    finally:
        for name, prev in saved.items():
            if prev is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = prev


def _make_incoming_message(payload, reply_to=None, correlation_id=None):
    msg = MagicMock()
    if isinstance(payload, (bytes, bytearray)):
        msg.body = bytes(payload)
    elif isinstance(payload, str):
        msg.body = payload.encode("utf-8")
    else:
        msg.body = json.dumps(payload).encode("utf-8")
    msg.reply_to = reply_to
    msg.correlation_id = correlation_id
    msg.ack = AsyncMock()
    msg.nack = AsyncMock()
    return msg


def test_tryon_job_success_uploads_result_publishes_and_acks(mq_env):
    png_buf = io.BytesIO()
    Image.new("RGB", (32, 32), color=(200, 100, 50)).save(png_buf, format="PNG")
    result_png = png_buf.getvalue()

    fake_resp = MagicMock()
    fake_resp.status_code = 200
    fake_resp.content = result_png

    mock_client = AsyncMock()
    mock_client.__aenter__.return_value = mock_client
    mock_client.post = AsyncMock(return_value=fake_resp)

    incoming = _make_incoming_message({
        "jobId": "job-100",
        "historyId": 100,
        "userId": 1,
        "personImagePath": "tryon/person/p100.jpg",
        "clothImagePath": "tryon/cloth/c100.jpg",
        "category": "upper",
        "seed": 42,
        "steps": 12,
        "guidanceScale": 2.5,
        "maskMode": "baseline",
    })

    with patch("app.mq.consumer.httpx.AsyncClient", return_value=mock_client):
        asyncio.run(mq_env.manager.handle_tryon_message(incoming))

    mq_env.minio.download_image.assert_any_call("tryon/person/p100.jpg")
    mq_env.minio.download_image.assert_any_call("tryon/cloth/c100.jpg")
    mq_env.minio.upload_bytes.assert_called_once()
    uploaded_bytes, uploaded_path, uploaded_mime = mq_env.minio.upload_bytes.call_args[0]
    assert uploaded_bytes == result_png
    assert uploaded_path.startswith("tryon/result/") and uploaded_path.endswith(".png")
    assert uploaded_mime == "image/png"

    mq_env.manager._ai_exchange.publish.assert_awaited_once()
    published_msg, kwargs = (
        mq_env.manager._ai_exchange.publish.call_args[0][0],
        mq_env.manager._ai_exchange.publish.call_args[1],
    )
    assert kwargs["routing_key"] == "ai.tryon.result"
    body = json.loads(published_msg.body.decode("utf-8"))
    assert body["jobId"] == "job-100"
    assert body["historyId"] == 100
    assert body["status"] == "COMPLETED"
    assert body["resultImagePath"] == uploaded_path
    assert isinstance(body["processingTimeMs"], int)

    incoming.ack.assert_awaited_once()
    incoming.nack.assert_not_awaited()


def test_tryon_job_failures_publish_failed_result_and_ack(mq_env, monkeypatch):
    # 1. Missing CATVTON_SERVICE_URL -> CATVTON_UNCONFIGURED
    monkeypatch.setenv("CATVTON_SERVICE_URL", "")
    msg1 = _make_incoming_message({
        "jobId": "job-unconfigured",
        "historyId": 1,
        "personImagePath": "tryon/person/p.jpg",
        "clothImagePath": "tryon/cloth/c.jpg",
    })
    asyncio.run(mq_env.manager.handle_tryon_message(msg1))
    body1 = json.loads(mq_env.manager._ai_exchange.publish.call_args[0][0].body.decode("utf-8"))
    assert body1["status"] == "FAILED"
    assert body1["errorCode"] == "CATVTON_UNCONFIGURED"
    msg1.ack.assert_awaited_once()

    # 2. HTTP 502 from CatVTON -> CATVTON_HTTP_ERROR
    monkeypatch.setenv("CATVTON_SERVICE_URL", "http://catvton.local/api/tryon")
    fail_resp = MagicMock()
    fail_resp.status_code = 502
    mock_client = AsyncMock()
    mock_client.__aenter__.return_value = mock_client
    mock_client.post = AsyncMock(return_value=fail_resp)
    msg2 = _make_incoming_message({
        "jobId": "job-http-502",
        "historyId": 2,
        "personImagePath": "tryon/person/p.jpg",
        "clothImagePath": "tryon/cloth/c.jpg",
    })
    with patch("app.mq.consumer.httpx.AsyncClient", return_value=mock_client):
        asyncio.run(mq_env.manager.handle_tryon_message(msg2))
    body2 = json.loads(mq_env.manager._ai_exchange.publish.call_args[0][0].body.decode("utf-8"))
    assert body2["status"] == "FAILED"
    assert body2["errorCode"] == "CATVTON_HTTP_ERROR"
    msg2.ack.assert_awaited_once()

    # 3. Timeout -> CATVTON_TIMEOUT
    mock_client.post = AsyncMock(side_effect=httpx.ReadTimeout("timed out"))
    msg3 = _make_incoming_message({
        "jobId": "job-timeout",
        "historyId": 3,
        "personImagePath": "tryon/person/p.jpg",
        "clothImagePath": "tryon/cloth/c.jpg",
    })
    with patch("app.mq.consumer.httpx.AsyncClient", return_value=mock_client):
        asyncio.run(mq_env.manager.handle_tryon_message(msg3))
    body3 = json.loads(mq_env.manager._ai_exchange.publish.call_args[0][0].body.decode("utf-8"))
    assert body3["status"] == "FAILED"
    assert body3["errorCode"] == "CATVTON_TIMEOUT"
    msg3.ack.assert_awaited_once()


def test_tryon_malformed_payload_nacks_to_dlq_and_publish_error_requeues(mq_env):
    bad_json = _make_incoming_message(b"{not-valid-json")
    asyncio.run(mq_env.manager.handle_tryon_message(bad_json))
    bad_json.nack.assert_awaited_once_with(requeue=False)
    mq_env.manager._ai_exchange.publish.assert_not_awaited()

    missing_fields = _make_incoming_message({"jobId": "only-id"})
    asyncio.run(mq_env.manager.handle_tryon_message(missing_fields))
    missing_fields.nack.assert_awaited_once_with(requeue=False)

    # Broker publish failure during result emit -> requeue=True
    mq_env.manager._ai_exchange.publish = AsyncMock(side_effect=RuntimeError("channel closed"))
    valid_msg = _make_incoming_message({
        "jobId": "job-requeue",
        "historyId": 9,
        "personImagePath": "tryon/person/p.jpg",
        "clothImagePath": "tryon/cloth/c.jpg",
    })
    fake_resp = MagicMock(status_code=200, content=b"pngbytes")
    mock_client = AsyncMock()
    mock_client.__aenter__.return_value = mock_client
    mock_client.post = AsyncMock(return_value=fake_resp)
    with patch("app.mq.consumer.httpx.AsyncClient", return_value=mock_client):
        asyncio.run(mq_env.manager.handle_tryon_message(valid_msg))
    valid_msg.nack.assert_awaited_once_with(requeue=True)
    valid_msg.ack.assert_not_awaited()


def test_search_rpc_by_text_pagination_and_no_false_fallback_on_deep_page(mq_env):
    # Total count = 5, request page offset=4, pageSize=2 -> returns 1 item without dropping filters
    mq_env.qdrant.count.return_value = SimpleNamespace(count=5)
    mq_env.qdrant.search.return_value = [SimpleNamespace(id=505, score=0.87654321)]

    rpc_msg = _make_incoming_message(
        {
            "action": "by_text",
            "query": "ao thun trang",
            "limit": 100,
            "offset": 4,
            "pageSize": 2,
        },
        reply_to="amq.rabbitmq.reply-to",
        correlation_id="corr-text-1",
    )
    asyncio.run(mq_env.manager.handle_search_rpc_message(rpc_msg))

    mq_env.manager._publish_channel.default_exchange.publish.assert_awaited_once()
    reply_msg = mq_env.manager._publish_channel.default_exchange.publish.call_args[0][0]
    assert reply_msg.correlation_id == "corr-text-1"
    payload = json.loads(reply_msg.body.decode("utf-8"))
    assert payload["totalElements"] == 5
    assert payload["offset"] == 4
    assert payload["results"] == [{"imageId": 505, "score": 0.876543}]
    assert mq_env.qdrant.search.call_args.kwargs["offset"] == 4
    assert mq_env.qdrant.search.call_args.kwargs["limit"] == 1
    rpc_msg.ack.assert_awaited_once()

    # Deep page beyond total_count (offset=10, total_count=5) -> empty list, NO fallback retry
    mq_env.qdrant.count.reset_mock()
    mq_env.qdrant.search.reset_mock()
    mq_env.manager._publish_channel.default_exchange.publish.reset_mock()
    mq_env.qdrant.count.return_value = SimpleNamespace(count=5)

    deep_msg = _make_incoming_message(
        {"action": "by_text", "query": "ao thun trang", "limit": 100, "offset": 10, "pageSize": 5},
        reply_to="amq.rabbitmq.reply-to",
        correlation_id="corr-deep",
    )
    asyncio.run(mq_env.manager.handle_search_rpc_message(deep_msg))

    assert mq_env.qdrant.count.call_count == 1
    mq_env.qdrant.search.assert_not_called()
    deep_payload = json.loads(
        mq_env.manager._publish_channel.default_exchange.publish.call_args[0][0].body.decode("utf-8")
    )
    assert deep_payload["results"] == []
    assert deep_payload["totalElements"] == 5
    assert deep_payload["offset"] == 10


def test_search_rpc_by_image_by_image_id_and_composed(mq_env):
    # 1. by_image
    mq_env.qdrant.search.return_value = [
        SimpleNamespace(id=10, score=0.95),
        SimpleNamespace(id=20, score=0.85),
        SimpleNamespace(id=30, score=0.75),
    ]
    mq_env.db.execute.return_value.fetchall.return_value = [
        (10, {"category": "ao thun", "color": "trang"}),
        (20, {"category": "ao thun", "color": "den"}),
        (30, {"category": "quan dai", "color": "den"}),
    ]

    msg_img = _make_incoming_message(
        {"action": "by_image", "storagePath": "search/q.jpg", "limit": 50, "offset": 1, "pageSize": 1},
        reply_to="reply.q",
        correlation_id="corr-img",
    )
    asyncio.run(mq_env.manager.handle_search_rpc_message(msg_img))
    img_reply = json.loads(
        mq_env.manager._publish_channel.default_exchange.publish.call_args[0][0].body.decode("utf-8")
    )
    assert img_reply["totalElements"] == 3
    assert img_reply["offset"] == 1
    assert len(img_reply["results"]) == 1
    assert img_reply["queryAttributes"] == {"category": ["ao thun"], "color": ["trang"]}
    msg_img.ack.assert_awaited_once()

    # 2. by_image_id (missing in Qdrant -> IMAGE_NOT_FOUND)
    mq_env.manager._publish_channel.default_exchange.publish.reset_mock()
    mq_env.qdrant.retrieve.return_value = []
    msg_missing = _make_incoming_message(
        {"action": "by_image_id", "imageId": 999, "limit": 20, "offset": 0, "pageSize": 20},
        reply_to="reply.q",
        correlation_id="corr-missing",
    )
    asyncio.run(mq_env.manager.handle_search_rpc_message(msg_missing))
    missing_reply = json.loads(
        mq_env.manager._publish_channel.default_exchange.publish.call_args[0][0].body.decode("utf-8")
    )
    assert missing_reply["errorCode"] == "IMAGE_NOT_FOUND"
    assert missing_reply["results"] == []

    # 3. composed search
    mq_env.manager._publish_channel.default_exchange.publish.reset_mock()
    mq_env.clip.extract_tags_from_text.return_value = {"color": ["den"]}
    mq_env.qdrant.search.return_value = [
        SimpleNamespace(id=10, score=0.90),
        SimpleNamespace(id=20, score=0.80),
    ]
    msg_comp = _make_incoming_message(
        {
            "action": "composed",
            "imageEmbedding": [0.4, 0.3, 0.2, 0.1],
            "modificationText": "mau den",
            "imageWeight": 0.6,
            "excludedImageId": 10,
            "limit": 50,
            "offset": 0,
            "pageSize": 5,
        },
        reply_to="reply.q",
        correlation_id="corr-comp",
    )
    asyncio.run(mq_env.manager.handle_search_rpc_message(msg_comp))
    comp_reply = json.loads(
        mq_env.manager._publish_channel.default_exchange.publish.call_args[0][0].body.decode("utf-8")
    )
    assert comp_reply["totalElements"] == 1
    assert comp_reply["results"][0]["imageId"] == 20
    assert comp_reply["textKeys"] == ["color"]
    assert comp_reply["targetAttributes"]["color"] == ["den"]


def test_search_rpc_rerank_window_clamp_target_category_and_deterministic_sort(mq_env):
    # 1. targetCategory forwarded when garment_detector is active, and limit=500 clamped to MAX_RERANK_WINDOW=200
    mq_env.detector.is_stub = False
    cropped_img = Image.new("RGB", (16, 16), color=(50, 60, 70))
    mq_env.detector.detect_target.return_value = SimpleNamespace(
        label=SimpleNamespace(value="upper_clothes"),
        crop=cropped_img,
    )
    mq_env.v2.search.return_value = []
    # Equal cosine scores and identical metadata -> tie-breaker must sort ascending by imageId (5, 10, 30)
    mq_env.qdrant.search.return_value = [
        SimpleNamespace(id=30, score=0.80),
        SimpleNamespace(id=5, score=0.80),
        SimpleNamespace(id=10, score=0.80),
    ]
    mq_env.db.execute.return_value.fetchall.return_value = [
        (30, {"category": "ao thun", "color": "trang"}),
        (5, {"category": "ao thun", "color": "trang"}),
        (10, {"category": "ao thun", "color": "trang"}),
    ]

    msg = _make_incoming_message(
        {
            "action": "by_image",
            "storagePath": "search/q.jpg",
            "targetCategory": "upper_clothes",
            "limit": 500,
            "offset": 0,
            "pageSize": 10,
        },
        reply_to="reply.q",
        correlation_id="corr-rerank-det",
    )
    asyncio.run(mq_env.manager.handle_search_rpc_message(msg))

    mq_env.detector.detect_target.assert_called_once()
    assert mq_env.detector.detect_target.call_args[0][1] == "upper_clothes"
    assert mq_env.v2.search.call_args.kwargs["limit"] == 200
    assert mq_env.qdrant.search.call_args.kwargs["limit"] == 200

    reply = json.loads(
        mq_env.manager._publish_channel.default_exchange.publish.call_args[0][0].body.decode("utf-8")
    )
    assert [r["imageId"] for r in reply["results"]] == [5, 10, 30]
    msg.ack.assert_awaited_once()


def test_search_rpc_malformed_json_replies_bad_request_and_nacks(mq_env):
    bad_rpc = _make_incoming_message(b"{invalid-json", reply_to="reply.q", correlation_id="corr-bad")
    asyncio.run(mq_env.manager.handle_search_rpc_message(bad_rpc))

    mq_env.manager._publish_channel.default_exchange.publish.assert_awaited_once()
    reply_msg = mq_env.manager._publish_channel.default_exchange.publish.call_args[0][0]
    assert reply_msg.correlation_id == "corr-bad"
    body = json.loads(reply_msg.body.decode("utf-8"))
    assert body["errorCode"] == "BAD_REQUEST"
    bad_rpc.nack.assert_awaited_once_with(requeue=False)
    bad_rpc.ack.assert_not_awaited()


def test_indexing_message_triggers_processing_and_rejects_malformed(mq_env):
    valid_idx = _make_incoming_message({"jobId": 12, "imageIds": [1, 2, 3], "jobType": "UPLOAD"})
    asyncio.run(mq_env.manager.handle_indexing_message(valid_idx))

    mq_env.process_pending.assert_called_once_with(mq_env.db)
    mq_env.db.close.assert_called_once()
    valid_idx.ack.assert_awaited_once()

    bad_idx = _make_incoming_message(b"not-json")
    asyncio.run(mq_env.manager.handle_indexing_message(bad_idx))
    bad_idx.nack.assert_awaited_once_with(requeue=False)


def test_concurrent_burst_search_and_tryon_remain_stable(mq_env):
    mq_env.qdrant.count.return_value = SimpleNamespace(count=3)
    mq_env.qdrant.search.return_value = [
        SimpleNamespace(id=1, score=0.9),
        SimpleNamespace(id=2, score=0.8),
    ]

    png_buf = io.BytesIO()
    Image.new("RGB", (16, 16), color=(10, 20, 30)).save(png_buf, format="PNG")
    fake_resp = MagicMock(status_code=200, content=png_buf.getvalue())
    mock_client = AsyncMock()
    mock_client.__aenter__.return_value = mock_client
    mock_client.post = AsyncMock(return_value=fake_resp)

    search_msgs = [
        _make_incoming_message(
            {"action": "by_text", "query": f"item {i}", "limit": 20, "offset": 0, "pageSize": 2},
            reply_to="reply.q",
            correlation_id=f"c-{i}",
        )
        for i in range(15)
    ]
    bad_search = _make_incoming_message(b"corrupt", reply_to="reply.q", correlation_id="c-bad")

    tryon_msgs = [
        _make_incoming_message({
            "jobId": f"burst-job-{i}",
            "historyId": i,
            "personImagePath": "tryon/person/p.jpg",
            "clothImagePath": "tryon/cloth/c.jpg",
            "category": "upper",
        })
        for i in range(5)
    ]

    async def _run_burst():
        with patch("app.mq.consumer.httpx.AsyncClient", return_value=mock_client):
            tasks = [mq_env.manager.handle_search_rpc_message(m) for m in search_msgs]
            tasks.append(mq_env.manager.handle_search_rpc_message(bad_search))
            tasks.extend(mq_env.manager.handle_tryon_message(m) for m in tryon_msgs)
            await asyncio.gather(*tasks)

    asyncio.run(_run_burst())

    for m in search_msgs:
        m.ack.assert_awaited_once()
    bad_search.nack.assert_awaited_once_with(requeue=False)
    for m in tryon_msgs:
        m.ack.assert_awaited_once()
    assert mq_env.manager._ai_exchange.publish.await_count == 5


def test_search_rpc_offloads_to_thread_without_blocking_event_loop(mq_env):
    def slow_embedding(_query: str):
        time.sleep(0.08)
        return [0.1, 0.2, 0.3, 0.4]

    mq_env.clip.get_text_embedding.side_effect = slow_embedding
    mq_env.qdrant.count.return_value = SimpleNamespace(count=2)
    mq_env.qdrant.search.return_value = [SimpleNamespace(id=1, score=0.9)]

    msgs = [
        _make_incoming_message(
            {"action": "by_text", "query": f"slow-{i}", "limit": 20, "offset": 0, "pageSize": 5},
            reply_to="reply.q",
            correlation_id=f"thread-corr-{i}",
        )
        for i in range(4)
    ]

    async def _run_with_heartbeat():
        ticks = 0
        done = asyncio.Event()

        async def _heartbeat():
            nonlocal ticks
            while not done.is_set():
                ticks += 1
                await asyncio.sleep(0.01)

        hb = asyncio.create_task(_heartbeat())
        try:
            await asyncio.gather(*(mq_env.manager.handle_search_rpc_message(m) for m in msgs))
        finally:
            done.set()
            await hb
        return ticks

    ticks = asyncio.run(_run_with_heartbeat())
    # If asyncio.to_thread had NOT been used, time.sleep(0.08) x 4 would freeze the loop (ticks <= 1)
    assert ticks >= 3
    for m in msgs:
        m.ack.assert_awaited_once()


def test_tryon_rejects_forbidden_catvton_host_and_invalid_scheme_without_requeue(mq_env, monkeypatch):
    from app.mq.consumer import process_tryon_job_payload

    forbidden_host = "aspire-traps-" + "deserving.ngrok-free.dev"
    payload = {
        "jobId": "job-forbidden-host",
        "historyId": 42,
        "personImagePath": "tryon/person/p.jpg",
        "clothImagePath": "tryon/cloth/c.jpg",
    }

    for bad_url in (f"https://{forbidden_host}/api/tryon", "ftp://invalid-catvton-host/api/tryon", "not-a-url"):
        monkeypatch.setenv("CATVTON_SERVICE_URL", bad_url)
        with pytest.raises(ValueError):
            asyncio.run(process_tryon_job_payload(payload))
        mq_env.minio.download_image.assert_not_called()

        mq_env.manager._ai_exchange.publish.reset_mock()
        msg = _make_incoming_message(payload)
        asyncio.run(mq_env.manager.handle_tryon_message(msg))
        msg.nack.assert_not_awaited()
        msg.ack.assert_awaited_once()
        published_body = json.loads(
            mq_env.manager._ai_exchange.publish.call_args[0][0].body.decode("utf-8")
        )
        assert published_body["status"] == "FAILED"
        assert published_body["errorCode"] == "CATVTON_UNCONFIGURED"
