"""
Unit tests for backend-ai Try-On and Indexing cancellation guards.
Runs with in-memory SQLite and mocked MinIO/Qdrant/CLIP/CatVTON dependencies.
"""

import asyncio
import importlib
import io
import json
import os
import sys
import types
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from PIL import Image
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

BACKEND_AI_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_AI_ROOT not in sys.path:
    sys.path.insert(0, BACKEND_AI_ROOT)

from app.clients.postgres_client import Base, ImageEntity  # noqa: E402


def _make_sample_jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (24, 24), color=(20, 40, 60)).save(buf, format="JPEG")
    return buf.getvalue()


def _make_incoming_message(payload):
    msg = MagicMock()
    msg.body = json.dumps(payload).encode("utf-8")
    msg.reply_to = None
    msg.correlation_id = None
    msg.ack = AsyncMock()
    msg.nack = AsyncMock()
    return msg


def _create_sqlite_session_factory(*, include_tryon=True, include_jobs=True, include_cancelled_col=True):
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine, tables=[ImageEntity.__table__])

    with engine.begin() as conn:
        if include_tryon:
            conn.execute(
                text(
                    "CREATE TABLE tryon_history ("
                    "id INTEGER PRIMARY KEY AUTOINCREMENT, "
                    "job_id VARCHAR(64) UNIQUE, "
                    "user_id INTEGER NOT NULL, "
                    "person_image_path VARCHAR(1000), "
                    "cloth_image_path VARCHAR(1000), "
                    "result_image_path VARCHAR(1000), "
                    "status VARCHAR(20), "
                    "error_message VARCHAR(500)"
                    ")"
                )
            )
        if include_jobs:
            cancelled_def = ", cancelled BOOLEAN NOT NULL DEFAULT 0" if include_cancelled_col else ""
            conn.execute(
                text(
                    f"CREATE TABLE indexing_jobs ("
                    f"id INTEGER PRIMARY KEY AUTOINCREMENT, "
                    f"status VARCHAR(30) NOT NULL"
                    f"{cancelled_def}"
                    f")"
                )
            )
            conn.execute(
                text(
                    "CREATE TABLE indexing_job_items ("
                    "id INTEGER PRIMARY KEY AUTOINCREMENT, "
                    "job_id INTEGER NOT NULL, "
                    "image_id INTEGER NOT NULL, "
                    "status VARCHAR(20) NOT NULL"
                    ")"
                )
            )

    SessionFactory = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    return engine, SessionFactory


@pytest.fixture
def guard_env(monkeypatch):
    monkeypatch.setenv("MINIO_ACCESS_KEY", "test-access")
    monkeypatch.setenv("MINIO_SECRET_KEY", "test-secret")
    monkeypatch.setenv("CATVTON_SERVICE_URL", "http://catvton.local/api/tryon")
    monkeypatch.setenv("CATVTON_TIMEOUT_SECONDS", "30")

    saved = {}

    def _override(name: str, mod):
        saved[name] = sys.modules.get(name)
        sys.modules[name] = mod

    sample_jpeg = _make_sample_jpeg()

    minio_mod = types.ModuleType("app.clients.minio_client")
    fake_minio = MagicMock()
    fake_minio.download_image.return_value = sample_jpeg
    fake_minio.upload_bytes.side_effect = lambda data, path, content_type="image/png": path
    minio_mod.minio_client_wrapper = fake_minio
    _override("app.clients.minio_client", minio_mod)

    q_client_mod = types.ModuleType("app.qdrant.client")
    fake_qdrant_wrapper = MagicMock()
    fake_qdrant_wrapper.collection_name = "images"
    fake_qdrant_wrapper.client = MagicMock()
    q_client_mod.qdrant_client_wrapper = fake_qdrant_wrapper
    _override("app.qdrant.client", q_client_mod)

    q_v2_mod = types.ModuleType("app.qdrant.images_v2_client")
    fake_v2 = MagicMock()
    q_v2_mod.images_v2_client = fake_v2
    q_v2_mod.encode_point_id = lambda image_id, box_idx: image_id * 100 + box_idx
    _override("app.qdrant.images_v2_client", q_v2_mod)

    clip_mod = types.ModuleType("app.embedding.clip_model")
    fake_clip = MagicMock()
    fake_clip.get_image_embeddings.side_effect = lambda imgs: [[0.1, 0.2, 0.3, 0.4] for _ in imgs]
    fake_clip.predict_all_attributes_batch.side_effect = lambda embs: [
        {"category": "ao thun", "color": "trang"} for _ in embs
    ]
    clip_mod.clip_model = fake_clip
    clip_mod.NO_SLEEVE_NECK = set()
    clip_mod.expand_category_group = lambda cats: list(cats)
    _override("app.embedding.clip_model", clip_mod)

    det_mod = types.ModuleType("app.detector.garment_detector")
    fake_detector = MagicMock()
    fake_detector.is_stub = True
    det_mod.garment_detector = fake_detector
    det_mod.GarmentLabel = MagicMock()
    _override("app.detector.garment_detector", det_mod)

    llm_mod = types.ModuleType("app.services.llm_intent_parser")
    llm_mod.parse_fashion_intent = AsyncMock(return_value={})
    _override("app.services.llm_intent_parser", llm_mod)

    # Ensure indexing_service and consumer bind to our fresh mocks
    for mod_name in ("app.services.indexing_service", "app.mq.consumer"):
        saved[mod_name] = sys.modules.get(mod_name)
        sys.modules.pop(mod_name, None)

    indexing_service = importlib.import_module("app.services.indexing_service")
    consumer = importlib.import_module("app.mq.consumer")

    manager = consumer.RabbitMQConsumerManager()
    manager._ai_exchange = MagicMock()
    manager._ai_exchange.publish = AsyncMock()

    try:
        yield SimpleNamespace(
            consumer=consumer,
            manager=manager,
            indexing_service=indexing_service,
            minio=fake_minio,
            qdrant_wrapper=fake_qdrant_wrapper,
            v2=fake_v2,
            clip=fake_clip,
            detector=fake_detector,
        )
    finally:
        for name, prev in saved.items():
            if prev is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = prev


class _FakeS3NoSuchKeyError(Exception):
    def __init__(self, key: str):
        super().__init__(f"S3Error: NoSuchKey for {key}")
        self.code = "NoSuchKey"


# ---------------------------------------------------------------------------
# Try-On cancellation & missing MinIO input guards
# ---------------------------------------------------------------------------


def test_tryon_skips_download_and_inference_when_job_already_cancelled_in_db(guard_env, monkeypatch):
    engine, SessionFactory = _create_sqlite_session_factory()
    with SessionFactory() as s:
        s.execute(
            text(
                "INSERT INTO tryon_history (job_id, user_id, person_image_path, cloth_image_path, status) "
                "VALUES (:job_id, 1, 'tryon/person/p1.jpg', 'tryon/cloth/c1.jpg', 'CANCELLED')"
            ),
            {"job_id": "job-cancelled-1"},
        )
        s.commit()

    monkeypatch.setattr("app.clients.postgres_client.SessionLocal", SessionFactory)

    msg = _make_incoming_message({
        "jobId": "job-cancelled-1",
        "historyId": 10,
        "personImagePath": "tryon/person/p1.jpg",
        "clothImagePath": "tryon/cloth/c1.jpg",
    })

    with patch.object(guard_env.consumer.httpx, "AsyncClient") as mock_http:
        asyncio.run(guard_env.manager.handle_tryon_message(msg))

    guard_env.minio.download_image.assert_not_called()
    guard_env.minio.upload_bytes.assert_not_called()
    mock_http.assert_not_called()
    msg.ack.assert_awaited_once()
    msg.nack.assert_not_awaited()

    body = json.loads(guard_env.manager._ai_exchange.publish.call_args[0][0].body.decode("utf-8"))
    assert body["status"] == "CANCELLED"
    assert body["errorCode"] == "TRYON_CANCELLED"
    engine.dispose()


def test_tryon_missing_minio_input_after_cancel_returns_cancelled_without_requeue(guard_env, monkeypatch):
    engine, SessionFactory = _create_sqlite_session_factory()
    with SessionFactory() as s:
        s.execute(
            text(
                "INSERT INTO tryon_history (job_id, user_id, person_image_path, cloth_image_path, status) "
                "VALUES (:job_id, 1, 'tryon/person/p2.jpg', 'tryon/cloth/c2.jpg', 'QUEUED')"
            ),
            {"job_id": "job-purged-2"},
        )
        s.commit()

    def _purge_and_raise(path: str):
        with SessionFactory() as s:
            s.execute(
                text("UPDATE tryon_history SET status = 'CANCELLED' WHERE job_id = 'job-purged-2'")
            )
            s.commit()
        raise _FakeS3NoSuchKeyError(path)

    guard_env.minio.download_image.side_effect = _purge_and_raise
    monkeypatch.setattr("app.clients.postgres_client.SessionLocal", SessionFactory)

    msg = _make_incoming_message({
        "jobId": "job-purged-2",
        "historyId": 11,
        "personImagePath": "tryon/person/p2.jpg",
        "clothImagePath": "tryon/cloth/c2.jpg",
    })

    with patch.object(guard_env.consumer.httpx, "AsyncClient") as mock_http:
        asyncio.run(guard_env.manager.handle_tryon_message(msg))

    mock_http.assert_not_called()
    msg.ack.assert_awaited_once()
    msg.nack.assert_not_awaited()
    body = json.loads(guard_env.manager._ai_exchange.publish.call_args[0][0].body.decode("utf-8"))
    assert body["status"] == "CANCELLED"
    assert body["errorCode"] == "TRYON_CANCELLED"
    engine.dispose()


def test_tryon_missing_minio_input_without_cancelled_status_returns_failed_and_acks(guard_env, monkeypatch):
    engine, SessionFactory = _create_sqlite_session_factory()
    with SessionFactory() as s:
        s.execute(
            text(
                "INSERT INTO tryon_history (job_id, user_id, person_image_path, cloth_image_path, status) "
                "VALUES (:job_id, 1, 'tryon/person/missing.jpg', 'tryon/cloth/c3.jpg', 'QUEUED')"
            ),
            {"job_id": "job-missing-3"},
        )
        s.commit()

    guard_env.minio.download_image.side_effect = FileNotFoundError("object does not exist")
    monkeypatch.setattr("app.clients.postgres_client.SessionLocal", SessionFactory)

    msg = _make_incoming_message({
        "jobId": "job-missing-3",
        "historyId": 12,
        "personImagePath": "tryon/person/missing.jpg",
        "clothImagePath": "tryon/cloth/c3.jpg",
    })

    with patch.object(guard_env.consumer.httpx, "AsyncClient") as mock_http:
        asyncio.run(guard_env.manager.handle_tryon_message(msg))

    mock_http.assert_not_called()
    msg.ack.assert_awaited_once()
    msg.nack.assert_not_awaited()
    body = json.loads(guard_env.manager._ai_exchange.publish.call_args[0][0].body.decode("utf-8"))
    assert body["status"] == "FAILED"
    assert body["errorCode"] == "TRYON_INPUT_MISSING"
    engine.dispose()


def test_tryon_cancelled_during_inference_skips_result_upload(guard_env, monkeypatch):
    engine, SessionFactory = _create_sqlite_session_factory()
    with SessionFactory() as s:
        s.execute(
            text(
                "INSERT INTO tryon_history (job_id, user_id, person_image_path, cloth_image_path, status) "
                "VALUES (:job_id, 1, 'tryon/person/p4.jpg', 'tryon/cloth/c4.jpg', 'PROCESSING')"
            ),
            {"job_id": "job-mid-cancel-4"},
        )
        s.commit()

    monkeypatch.setattr("app.clients.postgres_client.SessionLocal", SessionFactory)

    async def _post_and_cancel(*args, **kwargs):
        with SessionFactory() as s:
            s.execute(
                text("UPDATE tryon_history SET status = 'CANCELLED' WHERE job_id = 'job-mid-cancel-4'")
            )
            s.commit()
        return MagicMock(status_code=200, content=b"fake-png-bytes")

    mock_client = AsyncMock()
    mock_client.__aenter__.return_value = mock_client
    mock_client.post = AsyncMock(side_effect=_post_and_cancel)

    msg = _make_incoming_message({
        "jobId": "job-mid-cancel-4",
        "historyId": 13,
        "personImagePath": "tryon/person/p4.jpg",
        "clothImagePath": "tryon/cloth/c4.jpg",
    })

    with patch.object(guard_env.consumer.httpx, "AsyncClient", return_value=mock_client):
        asyncio.run(guard_env.manager.handle_tryon_message(msg))

    guard_env.minio.upload_bytes.assert_not_called()
    msg.ack.assert_awaited_once()
    body = json.loads(guard_env.manager._ai_exchange.publish.call_args[0][0].body.decode("utf-8"))
    assert body["status"] == "CANCELLED"
    assert body["errorCode"] == "TRYON_CANCELLED"
    engine.dispose()


def test_tryon_publish_failure_on_cancelled_job_acks_cleanly(guard_env, monkeypatch):
    engine, SessionFactory = _create_sqlite_session_factory()
    with SessionFactory() as s:
        s.execute(
            text(
                "INSERT INTO tryon_history (job_id, user_id, status) "
                "VALUES ('job-pub-fail', 1, 'CANCELLED')"
            )
        )
        s.commit()

    monkeypatch.setattr("app.clients.postgres_client.SessionLocal", SessionFactory)
    guard_env.manager._ai_exchange.publish = AsyncMock(side_effect=RuntimeError("broker down"))

    msg = _make_incoming_message({
        "jobId": "job-pub-fail",
        "historyId": 14,
        "personImagePath": "tryon/person/p.jpg",
        "clothImagePath": "tryon/cloth/c.jpg",
    })

    asyncio.run(guard_env.manager.handle_tryon_message(msg))
    msg.ack.assert_awaited_once()
    msg.nack.assert_not_awaited()
    engine.dispose()


def test_tryon_degrades_gracefully_when_tryon_history_table_missing(guard_env, monkeypatch):
    engine, SessionFactory = _create_sqlite_session_factory(include_tryon=False, include_jobs=False)
    monkeypatch.setattr("app.clients.postgres_client.SessionLocal", SessionFactory)

    mock_client = AsyncMock()
    mock_client.__aenter__.return_value = mock_client
    mock_client.post = AsyncMock(return_value=MagicMock(status_code=200, content=b"png-ok"))

    msg = _make_incoming_message({
        "jobId": "job-no-table",
        "historyId": 15,
        "personImagePath": "tryon/person/p.jpg",
        "clothImagePath": "tryon/cloth/c.jpg",
    })

    with patch.object(guard_env.consumer.httpx, "AsyncClient", return_value=mock_client):
        asyncio.run(guard_env.manager.handle_tryon_message(msg))

    guard_env.minio.upload_bytes.assert_called_once()
    msg.ack.assert_awaited_once()
    body = json.loads(guard_env.manager._ai_exchange.publish.call_args[0][0].body.decode("utf-8"))
    assert body["status"] == "COMPLETED"
    engine.dispose()


# ---------------------------------------------------------------------------
# Indexing MQ consumer cancellation guards
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "status,cancelled_flag",
    [
        ("CANCELLED", 0),
        ("RUNNING", 1),
        ("FAILED", 0),
    ],
)
def test_indexing_message_skips_processing_when_job_cancelled_or_failed(
    guard_env, monkeypatch, status, cancelled_flag
):
    engine, SessionFactory = _create_sqlite_session_factory(include_tryon=False)
    with SessionFactory() as s:
        s.execute(
            text("INSERT INTO indexing_jobs (id, status, cancelled) VALUES (101, :st, :c)"),
            {"st": status, "c": cancelled_flag},
        )
        s.commit()

    monkeypatch.setattr("app.clients.postgres_client.SessionLocal", SessionFactory)
    mock_process = MagicMock()
    monkeypatch.setattr(guard_env.indexing_service, "process_pending_images", mock_process)

    msg = _make_incoming_message({"jobId": 101, "imageIds": [1, 2], "jobType": "UPLOAD"})
    asyncio.run(guard_env.manager.handle_indexing_message(msg))

    mock_process.assert_not_called()
    msg.ack.assert_awaited_once()
    msg.nack.assert_not_awaited()
    engine.dispose()


def test_indexing_message_degrades_gracefully_without_cancelled_column_or_table(guard_env, monkeypatch):
    # Case 1: indexing_jobs exists without `cancelled` column
    engine1, SessionFactory1 = _create_sqlite_session_factory(
        include_tryon=False, include_jobs=True, include_cancelled_col=False
    )
    with SessionFactory1() as s:
        s.execute(text("INSERT INTO indexing_jobs (id, status) VALUES (1, 'CANCELLED')"))
        s.execute(text("INSERT INTO indexing_jobs (id, status) VALUES (2, 'RUNNING')"))
        s.commit()

    monkeypatch.setattr("app.clients.postgres_client.SessionLocal", SessionFactory1)
    mock_process = MagicMock()
    monkeypatch.setattr(guard_env.indexing_service, "process_pending_images", mock_process)

    msg_cancelled = _make_incoming_message({"jobId": 1, "imageIds": [1]})
    asyncio.run(guard_env.manager.handle_indexing_message(msg_cancelled))
    mock_process.assert_not_called()
    msg_cancelled.ack.assert_awaited_once()

    msg_running = _make_incoming_message({"jobId": 2, "imageIds": [2]})
    asyncio.run(guard_env.manager.handle_indexing_message(msg_running))
    mock_process.assert_called_once()
    msg_running.ack.assert_awaited_once()
    engine1.dispose()

    # Case 2: indexing_jobs table missing completely
    engine2, SessionFactory2 = _create_sqlite_session_factory(include_tryon=False, include_jobs=False)
    monkeypatch.setattr("app.clients.postgres_client.SessionLocal", SessionFactory2)
    mock_process.reset_mock()

    msg_no_table = _make_incoming_message({"jobId": 99, "imageIds": [3]})
    asyncio.run(guard_env.manager.handle_indexing_message(msg_no_table))
    mock_process.assert_called_once()
    msg_no_table.ack.assert_awaited_once()
    engine2.dispose()


# ---------------------------------------------------------------------------
# Indexing service mid-batch cancellation guards
# ---------------------------------------------------------------------------


def _seed_image_and_job(
    SessionFactory,
    *,
    image_id: int,
    job_id: int | None,
    image_status: str = "PROCESSING",
    job_status: str = "RUNNING",
    job_cancelled: bool = False,
    include_cancelled_col: bool = True,
):
    with SessionFactory() as s:
        s.execute(
            text(
                "INSERT INTO images (id, storage_path, original_filename, index_status, is_deleted, created_at, updated_at) "
                "VALUES (:id, :path, :fname, :st, 0, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            ),
            {
                "id": image_id,
                "path": f"catalog/img_{image_id}.jpg",
                "fname": f"img_{image_id}.jpg",
                "st": image_status,
            },
        )
        if job_id is not None:
            existing_job = s.execute(
                text("SELECT id FROM indexing_jobs WHERE id = :jid"), {"jid": job_id}
            ).fetchone()
            if existing_job is None:
                if include_cancelled_col:
                    s.execute(
                        text("INSERT INTO indexing_jobs (id, status, cancelled) VALUES (:jid, :jst, :jc)"),
                        {"jid": job_id, "jst": job_status, "jc": 1 if job_cancelled else 0},
                    )
                else:
                    s.execute(
                        text("INSERT INTO indexing_jobs (id, status) VALUES (:jid, :jst)"),
                        {"jid": job_id, "jst": job_status},
                    )
            s.execute(
                text(
                    "INSERT INTO indexing_job_items (job_id, image_id, status) "
                    "VALUES (:jid, :iid, :ist)"
                ),
                {"jid": job_id, "iid": image_id, "ist": image_status},
            )
        s.commit()


def test_indexing_service_skips_embedding_and_qdrant_when_cancelled_during_download(guard_env):
    engine, SessionFactory = _create_sqlite_session_factory(include_tryon=False)
    _seed_image_and_job(SessionFactory, image_id=1, job_id=10, job_status="RUNNING", job_cancelled=False)
    _seed_image_and_job(SessionFactory, image_id=2, job_id=10, job_status="RUNNING", job_cancelled=False)

    sample_jpeg = _make_sample_jpeg()

    def _download_then_cancel(storage_path: str):
        with SessionFactory() as s:
            s.execute(text("UPDATE indexing_jobs SET status = 'CANCELLED', cancelled = 1 WHERE id = 10"))
            s.execute(text("UPDATE images SET index_status = 'FAILED' WHERE id IN (1, 2)"))
            s.commit()
        return sample_jpeg

    guard_env.minio.download_image.side_effect = _download_then_cancel

    with SessionFactory() as db:
        guard_env.indexing_service.process_pending_images(db)

    guard_env.clip.get_image_embeddings.assert_not_called()
    guard_env.qdrant_wrapper.upsert_vectors.assert_not_called()

    with SessionFactory() as s:
        statuses = dict(s.execute(text("SELECT id, index_status FROM images ORDER BY id")).fetchall())
        assert statuses == {1: "FAILED", 2: "FAILED"}
    engine.dispose()


def test_indexing_service_skips_qdrant_upsert_when_cancelled_during_clip_embedding(guard_env):
    engine, SessionFactory = _create_sqlite_session_factory(include_tryon=False)
    _seed_image_and_job(SessionFactory, image_id=1, job_id=20, job_status="RUNNING", job_cancelled=False)
    _seed_image_and_job(SessionFactory, image_id=2, job_id=20, job_status="RUNNING", job_cancelled=False)

    def _embed_then_cancel_job_only(imgs):
        # Simulate race where indexing_jobs is marked cancelled=1 before images.index_status flips
        with SessionFactory() as s:
            s.execute(text("UPDATE indexing_jobs SET status = 'CANCELLED', cancelled = 1 WHERE id = 20"))
            s.commit()
        return [[0.1, 0.2, 0.3, 0.4] for _ in imgs]

    guard_env.clip.get_image_embeddings.side_effect = _embed_then_cancel_job_only

    with SessionFactory() as db:
        guard_env.indexing_service.process_pending_images(db)

    guard_env.clip.get_image_embeddings.assert_called_once()
    guard_env.qdrant_wrapper.upsert_vectors.assert_not_called()

    with SessionFactory() as s:
        statuses = dict(s.execute(text("SELECT id, index_status FROM images ORDER BY id")).fetchall())
        assert statuses == {1: "PROCESSING", 2: "PROCESSING"}
    engine.dispose()


def test_indexing_service_skips_db_indexed_commit_when_cancelled_during_qdrant_upsert(guard_env):
    engine, SessionFactory = _create_sqlite_session_factory(include_tryon=False)
    _seed_image_and_job(SessionFactory, image_id=1, job_id=30, job_status="RUNNING", job_cancelled=False)

    def _upsert_then_cancel(*args, **kwargs):
        with SessionFactory() as s:
            s.execute(text("UPDATE indexing_jobs SET status = 'CANCELLED', cancelled = 1 WHERE id = 30"))
            s.execute(text("UPDATE images SET index_status = 'FAILED' WHERE id = 1"))
            s.commit()

    guard_env.qdrant_wrapper.upsert_vectors.side_effect = _upsert_then_cancel

    with SessionFactory() as db:
        guard_env.indexing_service.process_pending_images(db)

    with SessionFactory() as s:
        row = s.execute(text("SELECT index_status, indexed_at FROM images WHERE id = 1")).fetchone()
        assert row[0] == "FAILED"
        assert row[1] is None
    engine.dispose()


def test_indexing_service_partial_batch_only_indexes_active_job_images(guard_env):
    engine, SessionFactory = _create_sqlite_session_factory(include_tryon=False)
    _seed_image_and_job(SessionFactory, image_id=1, job_id=41, job_status="RUNNING", job_cancelled=False)
    _seed_image_and_job(SessionFactory, image_id=2, job_id=42, job_status="CANCELLED", job_cancelled=True)

    with SessionFactory() as db:
        guard_env.indexing_service.process_pending_images(db)

    guard_env.qdrant_wrapper.upsert_vectors.assert_called_once()
    call_kwargs = guard_env.qdrant_wrapper.upsert_vectors.call_args.kwargs
    assert call_kwargs["point_ids"] == [1]
    assert len(call_kwargs["vectors"]) == 1
    assert [p["image_id"] for p in call_kwargs["payloads"]] == [1]

    with SessionFactory() as s:
        statuses = dict(s.execute(text("SELECT id, index_status FROM images ORDER BY id")).fetchall())
        assert statuses == {1: "INDEXED", 2: "PROCESSING"}
    engine.dispose()


def test_indexing_service_allows_retry_when_newer_job_is_running_after_older_failed_job(guard_env):
    engine, SessionFactory = _create_sqlite_session_factory(include_tryon=False)
    # Older failed job 50, then newer running job 51 for the same image
    _seed_image_and_job(
        SessionFactory, image_id=1, job_id=50, image_status="PROCESSING", job_status="FAILED", job_cancelled=False
    )
    with SessionFactory() as s:
        s.execute(text("INSERT INTO indexing_jobs (id, status, cancelled) VALUES (51, 'RUNNING', 0)"))
        s.execute(text("INSERT INTO indexing_job_items (job_id, image_id, status) VALUES (51, 1, 'PROCESSING')"))
        s.commit()

    with SessionFactory() as db:
        guard_env.indexing_service.process_pending_images(db)

    guard_env.qdrant_wrapper.upsert_vectors.assert_called_once()
    with SessionFactory() as s:
        status = s.execute(text("SELECT index_status FROM images WHERE id = 1")).scalar()
        assert status == "INDEXED"
    engine.dispose()


def test_indexing_service_degrades_gracefully_without_cancelled_col_or_jobs_table(guard_env):
    # Case A: indexing_jobs exists without `cancelled` column
    engine1, SessionFactory1 = _create_sqlite_session_factory(
        include_tryon=False, include_jobs=True, include_cancelled_col=False
    )
    _seed_image_and_job(
        SessionFactory1, image_id=1, job_id=60, job_status="RUNNING", include_cancelled_col=False
    )
    _seed_image_and_job(
        SessionFactory1, image_id=2, job_id=61, job_status="CANCELLED", include_cancelled_col=False
    )

    with SessionFactory1() as db:
        guard_env.indexing_service.process_pending_images(db)

    call_kwargs = guard_env.qdrant_wrapper.upsert_vectors.call_args.kwargs
    assert call_kwargs["point_ids"] == [1]
    with SessionFactory1() as s:
        statuses = dict(s.execute(text("SELECT id, index_status FROM images ORDER BY id")).fetchall())
        assert statuses == {1: "INDEXED", 2: "PROCESSING"}
    engine1.dispose()

    # Case B: indexing_jobs and indexing_job_items tables do not exist
    guard_env.qdrant_wrapper.upsert_vectors.reset_mock()
    engine2, SessionFactory2 = _create_sqlite_session_factory(include_tryon=False, include_jobs=False)
    _seed_image_and_job(SessionFactory2, image_id=10, job_id=None)

    with SessionFactory2() as db:
        guard_env.indexing_service.process_pending_images(db)

    guard_env.qdrant_wrapper.upsert_vectors.assert_called_once()
    assert guard_env.qdrant_wrapper.upsert_vectors.call_args.kwargs["point_ids"] == [10]
    with SessionFactory2() as s:
        assert s.execute(text("SELECT index_status FROM images WHERE id = 10")).scalar() == "INDEXED"
    engine2.dispose()
