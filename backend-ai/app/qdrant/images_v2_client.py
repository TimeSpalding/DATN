"""
app/qdrant/images_v2_client.py
-------------------------------
Qdrant client dành riêng cho collection `images_v2` — lưu vector crop từng
món đồ được phát hiện bởi YOLOv8n.
"""

import logging
import os
import threading

from qdrant_client import QdrantClient
from qdrant_client.http.models import (
    Distance,
    PointStruct,
    VectorParams,
)

logger = logging.getLogger(__name__)

_VECTOR_DIM = 512  # FashionCLIP ViT-B/32
_BOX_STRIDE = 100


def encode_point_id(image_id: int, box_index: int) -> int:
    return image_id * _BOX_STRIDE + box_index


def decode_point_id(point_id: int) -> tuple[int, int]:
    return point_id // _BOX_STRIDE, point_id % _BOX_STRIDE


class ImagesV2Client:
    """
    Wrapper quanh Qdrant cho collection images_v2.
    Khởi tạo kết nối Qdrant theo cơ chế lazy để tránh crash khi import trong môi trường test/CI.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._client: QdrantClient | None = None
        self._col = os.environ.get("QDRANT_COLLECTION_V2", "images_v2")
        self._collection_ensured = False

    def _get_client(self) -> QdrantClient:
        if self._client is not None and self._collection_ensured:
            return self._client
        with self._lock:
            if self._client is None:
                qdrant_url = os.environ.get("QDRANT_URL", "http://qdrant:6333")
                qdrant_api_key = os.environ.get("QDRANT_API_KEY", None)
                self._col = os.environ.get("QDRANT_COLLECTION_V2", self._col)
                self._client = QdrantClient(url=qdrant_url, api_key=qdrant_api_key)
            if not self._collection_ensured:
                self._ensure_collection()
                self._collection_ensured = True
        return self._client

    def _ensure_collection(self):
        if self._client is None:
            return
        try:
            existing = [c.name for c in self._client.get_collections().collections]
            if self._col not in existing:
                self._client.create_collection(
                    collection_name=self._col,
                    vectors_config=VectorParams(size=_VECTOR_DIM, distance=Distance.COSINE),
                )
                logger.info("[ImagesV2Client] Đã tạo collection '%s'.", self._col)
            else:
                logger.info("[ImagesV2Client] Collection '%s' đã tồn tại.", self._col)
        except Exception as exc:
            logger.error("[ImagesV2Client] Lỗi khi kiểm tra / tạo collection: %s", exc)

    def upsert(
        self,
        image_id: int,
        box_index: int,
        vector: list[float],
        label: str,
        confidence: float,
        is_fallback: bool,
        area_ratio: float,
    ) -> None:
        client = self._get_client()
        point_id = encode_point_id(image_id, box_index)
        payload = {
            "image_id": image_id,
            "box_index": box_index,
            "label": label,
            "confidence": confidence,
            "is_fallback": is_fallback,
            "area_ratio": area_ratio,
        }
        client.upsert(
            collection_name=self._col,
            points=[PointStruct(id=point_id, vector=vector, payload=payload)],
            wait=True,
        )

    def upsert_batch(self, points: list[PointStruct]) -> None:
        """Đẩy nhiều points cùng lúc."""
        if not points:
            return
        client = self._get_client()
        client.upsert(
            collection_name=self._col,
            points=points,
            wait=True,
        )

    def delete_by_image_id(self, image_id: int, max_boxes: int = _BOX_STRIDE - 1) -> None:
        """
        Xóa tất cả Point thuộc image_id (khi ảnh bị xóa hoặc re-index).
        """
        client = self._get_client()
        ids_to_delete = [encode_point_id(image_id, i) for i in range(max_boxes + 1)]
        try:
            client.delete(
                collection_name=self._col,
                points_selector=ids_to_delete,
            )
        except Exception as exc:
            logger.warning("[ImagesV2Client] Không xóa được points cho image_id=%d: %s", image_id, exc)

    def search(
        self,
        query_vector: list[float],
        limit: int = 200,
        label_filter: str | None = None,
    ) -> list[tuple[int, float, dict]]:
        """
        Tìm kiếm vector trong images_v2.
        Trả về list of (image_id_original, score, payload).
        """
        from qdrant_client.http.models import FieldCondition, Filter, MatchValue

        client = self._get_client()
        qdrant_filter = None
        if label_filter:
            qdrant_filter = Filter(
                must=[FieldCondition(key="label", match=MatchValue(value=label_filter))]
            )

        hits = client.search(
            collection_name=self._col,
            query_vector=query_vector,
            limit=limit,
            query_filter=qdrant_filter,
            with_payload=True,
            with_vectors=False,
        )

        results = []
        for h in hits:
            payload = h.payload or {}
            orig_image_id = payload.get("image_id", decode_point_id(int(h.id))[0])
            results.append((orig_image_id, h.score, payload))
        return results

    @property
    def collection_name(self) -> str:
        return self._col


images_v2_client = ImagesV2Client()
