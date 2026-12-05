import io
import logging
import os
import threading
from minio import Minio

from app.config.setting import is_placeholder_key, is_placeholder_or_weak_secret
from app.security.file_validator import validate_storage_path

logger = logging.getLogger(__name__)


class MinIOClientWrapper:
    def __init__(self):
        self._lock = threading.Lock()
        self._client: Minio | None = None
        self._bucket: str | None = None

    def _ensure_initialized(self) -> None:
        if self._client is not None:
            return
        with self._lock:
            if self._client is not None:
                return

            endpoint = os.environ.get("MINIO_ENDPOINT", "http://minio:9000").strip()
            access_key = os.environ.get("MINIO_ACCESS_KEY", "").strip()
            secret_key = os.environ.get("MINIO_SECRET_KEY", "").strip()
            self._bucket = os.environ.get("MINIO_BUCKET", "images").strip() or "images"

            if is_placeholder_key(access_key) or is_placeholder_or_weak_secret(secret_key):
                raise RuntimeError(
                    "MINIO_ACCESS_KEY and MINIO_SECRET_KEY must be configured with non-placeholder, non-weak values"
                )

            if endpoint.startswith("http://"):
                endpoint = endpoint[7:]
                secure = False
            elif endpoint.startswith("https://"):
                endpoint = endpoint[8:]
                secure = True
            else:
                secure = False

            logger.info("Connecting to MinIO at %s...", endpoint)
            import urllib3

            self._client = Minio(
                endpoint,
                access_key=access_key,
                secret_key=secret_key,
                secure=secure,
                http_client=urllib3.PoolManager(
                    maxsize=20,
                    timeout=urllib3.Timeout(connect=5, read=30),
                ),
            )

    @property
    def client(self) -> Minio:
        self._ensure_initialized()
        assert self._client is not None
        return self._client

    @property
    def bucket(self) -> str:
        if self._bucket is None:
            self._bucket = os.environ.get("MINIO_BUCKET", "images").strip() or "images"
        return self._bucket

    def download_image(self, storage_path: str) -> bytes:
        """
        Downloads a file directly from MinIO using the validated storage path.
        Returns the file content as bytes.
        """
        safe_path = validate_storage_path(storage_path)
        try:
            response = self.client.get_object(self.bucket, safe_path)
            data = response.read()
            response.close()
            response.release_conn()
            return data
        except Exception as e:
            logger.error("Failed to download %s from MinIO: %s", safe_path, e)
            raise

    def upload_bytes(self, data: bytes, object_name: str, content_type: str = "image/png") -> str:
        """
        Uploads raw bytes to MinIO under a validated object path and returns the canonical path.
        """
        if isinstance(data, str) and isinstance(object_name, (bytes, bytearray)):
            data, object_name = object_name, data
        safe_path = validate_storage_path(object_name)
        try:
            stream = io.BytesIO(data)
            self.client.put_object(
                self.bucket,
                safe_path,
                stream,
                length=len(data),
                content_type=content_type,
            )
            logger.info(f"Uploaded {len(data)} bytes to MinIO: {safe_path}")
            return safe_path
        except Exception as e:
            logger.error(f"Lỗi khi upload {safe_path} lên MinIO: {e}")
            raise

minio_client_wrapper = MinIOClientWrapper()
