import hashlib
import ipaddress
from urllib.parse import urlparse
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# SHA-256 hex digests (computed on lowercased trimmed values) of known
# weak/default/leaked service secrets so no raw literals appear in source.
_FORBIDDEN_WEAK_SECRET_HASHES = frozenset({
    "240be518fabd2724ddb6f04eeb1da5967448d7e831c08c8fa822809f74c720a9",
    "d5368df7763dfc92e1b0e624b42ec6337e479ee4f26ae5065b247ad46d8eec2e",
    "2cc2b88eda18cabf037657c71c14169cf6367f936133224b67e9e4bb418c20ff",
    "c55d74a068b8fbcd66d20ffe74be043948c322b6d11220f3158b7cfdf17efca3",
    "5751a44782594819e4cb8aa27c2c9d87a420af82bc6a5a05bc7f19c3bb00452b",
    "ad9858116e63b0c5a4d7dc7f50f034c7247e56838dae22c1832712ffde48e694",
    "a942b37ccfaf5a813b1432caa209a43b9d144e47ad0de1549c289c253e556cd5",
    "5e884898da28047151d0e56f8dc6292773603d0d6aabbdd62a11ef721d1542d8",
    "2bb80d537b1da3e38bd30361aa855686bde0eacd7162fef6a25fe97bf527a25b",
    "057ba03d6c44104863dc7361fe4578965d1887360f90a0895882e58a6248fc86",
})

_PLACEHOLDER_PREFIXES = (
    "change-this-",
    "your-",
    "placeholder",
)

# SHA-256 hex digests (computed on lowercased hostnames) of forbidden leaked/placeholder hosts.
_FORBIDDEN_CATVTON_HOST_HASHES = frozenset({
    "f380257d44baabdce780e71bebcca53d6e103c9d3c3c130d17e0ea21b642ff59",
    "a0d8c04626557286264a2ccb892cbe85d2e521e399ca9b7975e96cc5ad03379a",
})


def _sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def is_placeholder_or_weak_secret(value: str | None) -> bool:
    if not value or not value.strip():
        return True
    lowered = value.strip().lower()
    if _sha256_hex(lowered) in _FORBIDDEN_WEAK_SECRET_HASHES:
        return True
    return any(lowered.startswith(prefix) for prefix in _PLACEHOLDER_PREFIXES)


def is_placeholder_key(value: str | None) -> bool:
    if not value or not value.strip():
        return True
    lowered = value.strip().lower()
    return any(lowered.startswith(prefix) for prefix in _PLACEHOLDER_PREFIXES)


def is_forbidden_catvton_host(hostname: str | None) -> bool:
    if not hostname:
        return False
    normalized = hostname.strip().lower().rstrip(".")
    if not normalized:
        return False
    if normalized.startswith("[") and normalized.endswith("]"):
        normalized = normalized[1:-1]
    if _sha256_hex(normalized) in _FORBIDDEN_CATVTON_HOST_HASHES:
        return True
    if normalized == "localhost" or normalized.endswith(".localhost"):
        return True
    try:
        ip_obj = ipaddress.ip_address(normalized)
    except ValueError:
        return False
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        ip_obj = ip_obj.ipv4_mapped
    return ip_obj.is_loopback or ip_obj.is_link_local or ip_obj.is_unspecified


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "docker"
    app_security_validate_secrets: bool = True
    app_host: str = "0.0.0.0"
    app_port: int = 8000

    @field_validator("app_security_validate_secrets", mode="before")
    @classmethod
    def _default_validate_secrets_if_blank(cls, value):
        if value is None or (isinstance(value, str) and not value.strip()):
            return True
        return value

    postgres_host: str = "postgres"
    postgres_port: int = 5432
    postgres_db: str = "imagesearch"
    postgres_user: str = "postgres"
    postgres_password: str = ""

    qdrant_url: str = "http://qdrant:6333"
    qdrant_collection: str = "images"
    qdrant_collection_v2: str = "images_v2"
    qdrant_api_key: str | None = None

    minio_endpoint: str = "http://minio:9000"
    minio_access_key: str = ""
    minio_secret_key: str = ""
    minio_bucket: str = "images"

    backend_java_url: str = "http://backend-java:8080"

    catvton_service_url: str = ""
    catvton_timeout_seconds: int = 180
    tryon_max_image_size_bytes: int = 10 * 1024 * 1024

    def validate_runtime_secrets(self, require_all: bool = True) -> None:
        if require_all or self.postgres_password:
            if is_placeholder_or_weak_secret(self.postgres_password):
                raise ValueError(
                    "POSTGRES_PASSWORD is missing or uses a forbidden weak/placeholder value."
                )

        if require_all or self.minio_access_key:
            if is_placeholder_key(self.minio_access_key):
                raise ValueError(
                    "MINIO_ACCESS_KEY is missing or uses a forbidden placeholder value."
                )

        if require_all or self.minio_secret_key:
            if is_placeholder_or_weak_secret(self.minio_secret_key):
                raise ValueError(
                    "MINIO_SECRET_KEY is missing or uses a forbidden weak/placeholder value."
                )

        if self.catvton_service_url and self.catvton_service_url.strip():
            raw_url = self.catvton_service_url.strip()
            parsed = urlparse(raw_url)
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                raise ValueError("CATVTON_SERVICE_URL must be a valid http/https URL.")
            if is_forbidden_catvton_host(parsed.hostname):
                raise ValueError(
                    "CATVTON_SERVICE_URL uses a forbidden leaked or placeholder host."
                )


def get_settings() -> Settings:
    return Settings()


settings = Settings()
