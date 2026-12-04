import io
import io
import os
import logging
from minio import Minio

from app.security.file_validator import validate_storage_path

logger = logging.getLogger(__name__)

class MinIOClientWrapper:
    def __init__(self):
        # Read from environment variables
        endpoint = os.environ.get("MINIO_ENDPOINT", "http://minio:9000")
        access_key = os.environ["MINIO_ACCESS_KEY"]
        secret_key = os.environ["MINIO_SECRET_KEY"]
        self.bucket = os.environ.get("MINIO_BUCKET", "images")
        
        # Remove http:// or https:// from endpoint for the python minio client
        if endpoint.startswith("http://"):
            endpoint = endpoint[7:]
            secure = False
        elif endpoint.startswith("https://"):
            endpoint = endpoint[8:]
            secure = True
        else:
            secure = False
            
        logger.info(f" Kết nối tới MinIO tại địa chỉ:{endpoint}...")
        import urllib3
        self.client = Minio(
            endpoint,
            access_key=access_key,
            secret_key=secret_key,
            secure=secure,
            http_client=urllib3.PoolManager(
                maxsize=20,        # tăng pool từ 10 lên 20, đủ cho 16 download workers
                timeout=urllib3.Timeout(connect=5, read=30),
            )
        )
    
    # Tải ảnh về từ MinIO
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
            logger.error(f" Lỗi khi download {safe_path} từ MinIO: {e}")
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
