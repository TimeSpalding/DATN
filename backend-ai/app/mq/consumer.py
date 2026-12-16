import asyncio
from contextlib import contextmanager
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

from app.services.search_pipeline import (
    MAX_PAGE_SIZE,
    MAX_RERANK_WINDOW,
    MAX_SEARCH_LIMIT,
    composed_prepare_sync as _composed_prepare_sync,
    composed_rank_sync as _composed_rank_sync,
    load_rgb_image_sync as _load_rgb_image_sync,
    normalize_pagination,
    search_by_image_id_sync as _search_by_image_id_sync,
    search_by_image_sync as _search_by_image_sync,
    search_by_text_sync as _search_by_text_sync,
)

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


def _resolve_rabbitmq_url() -> str:
    explicit_url = os.environ.get("RABBITMQ_URL", "").strip()
    if explicit_url:
        return explicit_url
    host = os.environ.get("RABBITMQ_HOST", "localhost")
    port = os.environ.get("RABBITMQ_PORT", "5672")
    user = quote(os.environ.get("RABBITMQ_USER", "visualsearch"), safe="")
    password = quote(os.environ.get("RABBITMQ_PASSWORD") or os.environ.get("RABBITMQ_PASS", ""), safe="")
    return f"amqp://{user}:{password}@{host}:{port}/"


@contextmanager
def _safe_savepoint(db: Any):
    if hasattr(db, "begin_nested"):
        with db.begin_nested():
            yield
    else:
        yield


def _is_indexing_job_cancelled(db: Any, job_id: Any) -> bool:
    if job_id is None:
        return False
    try:
        normalized_job_id = int(job_id)
    except (TypeError, ValueError):
        return False

    try:
        from sqlalchemy import text
    except ImportError:
        return False

    row = None
    try:
        with _safe_savepoint(db):
            row = db.execute(
                text("SELECT status, cancelled FROM indexing_jobs WHERE id = :job_id"),
                {"job_id": normalized_job_id},
            ).fetchone()
    except Exception:
        # Fallback for schemas without the cancelled column or indexing_jobs table
        try:
            with _safe_savepoint(db):
                row = db.execute(
                    text("SELECT status FROM indexing_jobs WHERE id = :job_id"),
                    {"job_id": normalized_job_id},
                ).fetchone()
        except Exception as exc:
            logger.debug("[IndexingWorker] Skipping job cancellation check for jobId=%s: %s", job_id, exc)
            return False

    if row is None:
        return False

    status_val = row[0].strip().upper() if isinstance(row[0], str) else ""
    cancelled_flag = bool(row[1]) if len(row) > 1 and isinstance(row[1], (bool, int)) else False
    return cancelled_flag or status_val in {"CANCELLED", "FAILED"}


def _is_tryon_job_cancelled(job_id: Any) -> bool:
    if not job_id:
        return False
    try:
        from sqlalchemy import text
        from app.clients.postgres_client import SessionLocal
    except ImportError:
        return False

    db = None
    try:
        db = SessionLocal()
        row = db.execute(
            text("SELECT status FROM tryon_history WHERE job_id = :job_id"),
            {"job_id": str(job_id)},
        ).fetchone()
        if row is None:
            return False
        status_val = row[0]
        return isinstance(status_val, str) and status_val.strip().upper() == "CANCELLED"
    except Exception as exc:
        logger.debug("[TryOnWorker] Could not check cancel status for jobId=%s: %s", job_id, exc)
        return False
    finally:
        if db is not None:
            try:
                db.close()
            except Exception:
                pass


def _is_missing_minio_object_error(exc: Exception) -> bool:
    if isinstance(exc, FileNotFoundError):
        return True
    code = getattr(exc, "code", None)
    if isinstance(code, str) and code in {"NoSuchKey", "NoSuchBucket", "ResourceNotFound", "404"}:
        return True
    status = getattr(exc, "status", None) or getattr(getattr(exc, "response", None), "status", None)
    if status == 404:
        return True
    msg = str(exc).lower()
    return any(
        token in msg
        for token in ("nosuchkey", "nosuchbucket", "object does not exist", "key does not exist", "not found")
    )


def _run_indexing_sync(job_id: Any = None) -> None:
    from app.clients.postgres_client import SessionLocal
    from app.services.indexing_service import process_pending_images

    db = SessionLocal()
    try:
        if job_id is not None and _is_indexing_job_cancelled(db, job_id):
            logger.info("[IndexingWorker] Skipping cancelled indexing jobId=%s", job_id)
            return
        process_pending_images(db)
    finally:
        db.close()


def _text_prepare_sync(query: str):
    from app.embedding.clip_model import clip_model

    embedding = clip_model.get_text_embedding(query)
    filters = clip_model.extract_tags_from_text(query)
    return embedding, filters


async def execute_search_rpc(payload: dict[str, Any]) -> dict[str, Any]:
    action = (payload.get("action") or "").strip().lower()
    effective_limit, offset, page_size = normalize_pagination(
        payload.get("limit"),
        payload.get("offset"),
        payload.get("pageSize"),
        default_limit=100,
    )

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
        target_category = payload.get("targetCategory")
        if not storage_path and not image_embedding:
            return {"results": [], "totalElements": 0, "offset": offset, "errorCode": "BAD_REQUEST", "errorMessage": "storagePath or imageEmbedding required"}
        return await asyncio.to_thread(
            _search_by_image_sync,
            storage_path,
            image_embedding,
            effective_limit,
            offset,
            page_size,
            target_category,
        )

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
        if not text_filters.get("category") and not text_filters.get("_has_explicit_intent") and not text_filters:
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
            None,
            None,
            modification_text,
            include_closest=payload.get("includeClosest") is True,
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
        if await asyncio.to_thread(_is_tryon_job_cancelled, job_id):
            logger.info("[TryOnWorker] Job jobId=%s is already cancelled; skipping inference", job_id)
            return {
                "jobId": job_id,
                "historyId": history_id,
                "status": "CANCELLED",
                "processingTimeMs": int((time.monotonic() - started) * 1000),
                "errorCode": "TRYON_CANCELLED",
                "errorMessage": "Try-on job was cancelled",
            }

        try:
            person_bytes = await asyncio.to_thread(minio_client_wrapper.download_image, person_path)
            cloth_bytes = await asyncio.to_thread(minio_client_wrapper.download_image, cloth_path)
        except Exception as dl_exc:
            if _is_missing_minio_object_error(dl_exc):
                was_cancelled = await asyncio.to_thread(_is_tryon_job_cancelled, job_id)
                if was_cancelled:
                    logger.info("[TryOnWorker] Input objects purged for cancelled jobId=%s", job_id)
                    return {
                        "jobId": job_id,
                        "historyId": history_id,
                        "status": "CANCELLED",
                        "processingTimeMs": int((time.monotonic() - started) * 1000),
                        "errorCode": "TRYON_CANCELLED",
                        "errorMessage": "Try-on job was cancelled and input images were purged",
                    }
                logger.warning("[TryOnWorker] Missing MinIO input for jobId=%s: %s", job_id, dl_exc)
                return {
                    "jobId": job_id,
                    "historyId": history_id,
                    "status": "FAILED",
                    "processingTimeMs": int((time.monotonic() - started) * 1000),
                    "errorCode": "TRYON_INPUT_MISSING",
                    "errorMessage": f"Input image missing in storage: {dl_exc}"[:500],
                }
            raise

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

        if await asyncio.to_thread(_is_tryon_job_cancelled, job_id):
            logger.info("[TryOnWorker] Job jobId=%s was cancelled during inference; skipping result upload", job_id)
            return {
                "jobId": job_id,
                "historyId": history_id,
                "status": "CANCELLED",
                "processingTimeMs": int((time.monotonic() - started) * 1000),
                "errorCode": "TRYON_CANCELLED",
                "errorMessage": "Try-on job was cancelled during inference",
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
            if result.get("status") == "CANCELLED":
                logger.warning("[TryOnWorker] Could not publish CANCELLED status for jobId=%s (%s); acking cleanly", payload.get("jobId"), exc)
                await message.ack()
                return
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

        job_id = payload.get("jobId")
        try:
            if job_id is not None:
                await asyncio.to_thread(_run_indexing_sync, job_id)
            else:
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
