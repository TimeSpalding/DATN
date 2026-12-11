"""
Additional boundary and cancellation race tests for backend-ai workers.
"""

import asyncio
import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy import text

from tests.test_cancellation_guards import (
    _FakeS3NoSuchKeyError,
    _create_sqlite_session_factory,
    _make_incoming_message,
    _seed_image_and_job,
    guard_env,  # noqa: F401
)


def test_indexing_worker_ignores_non_numeric_job_id_and_runs(guard_env, monkeypatch):
    engine, SessionFactory = _create_sqlite_session_factory(include_tryon=False)
    monkeypatch.setattr("app.clients.postgres_client.SessionLocal", SessionFactory)

    mock_process = MagicMock()
    monkeypatch.setattr(guard_env.indexing_service, "process_pending_images", mock_process)

    msg = _make_incoming_message({"jobId": "not-an-int", "imageIds": [1]})
    asyncio.run(guard_env.manager.handle_indexing_message(msg))

    mock_process.assert_called_once()
    msg.ack.assert_awaited_once()
    engine.dispose()


def test_indexing_service_cancels_cleanly_even_when_embed_raises_after_cancel(guard_env):
    engine, SessionFactory = _create_sqlite_session_factory(include_tryon=False)
    _seed_image_and_job(SessionFactory, image_id=1, job_id=70, job_status="RUNNING", job_cancelled=False)

    def _embed_cancel_and_fail(imgs):
        with SessionFactory() as s:
            s.execute(text("UPDATE indexing_jobs SET status = 'CANCELLED', cancelled = 1 WHERE id = 70"))
            s.execute(text("UPDATE images SET index_status = 'FAILED' WHERE id = 1"))
            s.commit()
        raise RuntimeError("CLIP OOM")

    guard_env.clip.get_image_embeddings.side_effect = _embed_cancel_and_fail

    with SessionFactory() as db:
        guard_env.indexing_service.process_pending_images(db)

    guard_env.qdrant_wrapper.upsert_vectors.assert_not_called()
    with SessionFactory() as s:
        status = s.execute(text("SELECT index_status FROM images WHERE id = 1")).scalar()
        assert status == "FAILED"
    engine.dispose()


def test_tryon_missing_minio_object_when_history_row_deleted_returns_failed_and_acks(guard_env, monkeypatch):
    engine, SessionFactory = _create_sqlite_session_factory(include_tryon=True, include_jobs=False)
    monkeypatch.setattr("app.clients.postgres_client.SessionLocal", SessionFactory)

    guard_env.minio.download_image.side_effect = _FakeS3NoSuchKeyError("tryon/person/deleted.jpg")

    msg = _make_incoming_message({
        "jobId": "job-deleted-history",
        "historyId": 999,
        "personImagePath": "tryon/person/deleted.jpg",
        "clothImagePath": "tryon/cloth/c.jpg",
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


def test_tryon_malformed_message_nacks_without_requeue(guard_env):
    msg = _make_incoming_message({"jobId": "only-job-id"})
    asyncio.run(guard_env.manager.handle_tryon_message(msg))
    msg.nack.assert_awaited_once_with(requeue=False)
    msg.ack.assert_not_awaited()


def test_search_rpc_rejects_empty_query_and_unsupported_action(guard_env):
    res_empty = asyncio.run(guard_env.consumer.execute_search_rpc({"action": "by_text", "query": "   "}))
    assert res_empty["errorCode"] == "BAD_REQUEST"
    assert res_empty["results"] == []

    res_unknown = asyncio.run(guard_env.consumer.execute_search_rpc({"action": "unknown_mode"}))
    assert res_unknown["errorCode"] == "BAD_REQUEST"
    assert res_unknown["results"] == []
