"""
Black-box acceptance tests for Milestone 1 — Security & Infrastructure Hardening (Issue #28).

Covers:
1. Settings validation rejects missing/blank and weak/placeholder secrets, and accepts strong secrets.
2. Client modules initialize lazily without crashing when live infra or env secrets are absent.
3. tryon.py contains no hardcoded ngrok URL and returns HTTP 503 when CATVTON_SERVICE_URL is unset.
4. Repository secret scan over git ls-files asserts zero leaked credential/infra/path literals.
"""

from __future__ import annotations

import importlib
import io
import subprocess
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_AI_ROOT = Path(__file__).resolve().parents[1]

# Dynamically constructed so this test file itself contains zero literal secret matches
FORBIDDEN_LITERALS = [
    "minioadmin_" + "secure_password_123",
    "postgres_" + "secure_password_123",
    "AdminPassword" + "@123",
    "54.254." + "216.166",
    "aspire-traps-" + "deserving.ngrok-free.dev",
    "c2VjdXJlX2p3dF9" + "zZWNyZXRfa2V5",
    "admin" + "123",
    "e:\\" + "DATN",
    "E:\\" + "DATN",
]

EXCLUDED_SCAN_PREFIXES = (
    "Evidence/",
    "backend-ai/notebooks/",
)

BINARY_EXTENSIONS = {
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".gif",
    ".ico",
    ".svg",
    ".docx",
    ".pdf",
    ".zip",
    ".onnx",
    ".pt",
    ".pth",
    ".bin",
    ".lock",
}


@pytest.fixture
def isolated_env(monkeypatch):
    """Clear sensitive backend-ai env vars for isolated configuration tests."""
    for key in (
        "APP_ENV",
        "DATABASE_URL",
        "POSTGRES_HOST",
        "POSTGRES_PORT",
        "POSTGRES_DB",
        "POSTGRES_USER",
        "POSTGRES_PASSWORD",
        "MINIO_ENDPOINT",
        "MINIO_ACCESS_KEY",
        "MINIO_SECRET_KEY",
        "MINIO_BUCKET",
        "QDRANT_URL",
        "QDRANT_COLLECTION",
        "QDRANT_COLLECTION_V2",
        "QDRANT_API_KEY",
        "CATVTON_SERVICE_URL",
    ):
        monkeypatch.delenv(key, raising=False)
    return monkeypatch


def _create_valid_jpeg_bytes() -> bytes:
    img = Image.new("RGB", (24, 24), color=(110, 140, 190))
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    return buf.getvalue()


def test_settings_allows_safe_import_without_env_and_rejects_missing_secrets(isolated_env):
    from app.config.setting import Settings

    blank_settings = Settings(_env_file=None)
    assert blank_settings.postgres_password == ""
    assert blank_settings.minio_access_key == ""
    assert blank_settings.minio_secret_key == ""

    with pytest.raises(ValueError):
        blank_settings.validate_runtime_secrets()


@pytest.mark.parametrize(
    "weak_value",
    [
        "postgres_" + "secure_password_123",
        "minioadmin_" + "secure_password_123",
        "AdminPassword" + "@123",
        "admin" + "123",
        "changeme",
        "secret",
        "password",
        "change-this-postgres-password",
        "your-minio-secret-key",
        "placeholder-secret",
    ],
)
def test_settings_rejects_weak_or_placeholder_secrets(isolated_env, weak_value):
    from app.config.setting import Settings

    s_pg = Settings(
        _env_file=None,
        app_env="docker",
        postgres_password=weak_value,
        minio_access_key="prod-minio-user-89ab",
        minio_secret_key="StrongMinioSecret!987654321",
    )
    with pytest.raises(ValueError):
        s_pg.validate_runtime_secrets()

    s_minio = Settings(
        _env_file=None,
        app_env="prod",
        postgres_password="StrongPostgresSecret!987654321",
        minio_access_key="prod-minio-user-89ab",
        minio_secret_key=weak_value,
    )
    with pytest.raises(ValueError):
        s_minio.validate_runtime_secrets()


def test_settings_rejects_forbidden_or_invalid_catvton_url(isolated_env):
    from app.config.setting import Settings

    leaked_host = "aspire-traps-" + "deserving.ngrok-free.dev"
    for bad_url in (f"https://{leaked_host}/api/tryon", "ftp://example.com/tryon", "not-a-url"):
        cfg = Settings(
            _env_file=None,
            app_env="prod",
            postgres_password="StrongPostgresSecret!987654321",
            minio_access_key="prod-minio-user-89ab",
            minio_secret_key="StrongMinioSecret!987654321",
            catvton_service_url=bad_url,
        )
        with pytest.raises(ValueError):
            cfg.validate_runtime_secrets()


def test_settings_accepts_strong_distinct_secrets_in_docker_and_prod(isolated_env):
    from app.config.setting import Settings

    for env_name in ("docker", "prod"):
        cfg = Settings(
            _env_file=None,
            app_env=env_name,
            postgres_password="StrongPostgresSecret!987654321",
            minio_access_key="prod-minio-user-89ab",
            minio_secret_key="StrongMinioSecret!987654321",
            catvton_service_url="https://tryon.internal.example/api/tryon",
        )
        cfg.validate_runtime_secrets()


def test_clients_initialize_lazily_without_env_or_live_services(isolated_env):
    for mod_name in (
        "app.config.setting",
        "app.clients.minio_client",
        "app.clients.postgres_client",
        "app.qdrant.images_v2_client",
    ):
        mod = importlib.import_module(mod_name)
        importlib.reload(mod)

    from app.clients import postgres_client
    from app.clients.minio_client import MinIOClientWrapper
    from app.qdrant.images_v2_client import ImagesV2Client

    assert getattr(postgres_client, "_engine", None) is None
    with pytest.raises(RuntimeError):
        postgres_client.get_database_url()

    minio_wrapper = MinIOClientWrapper()
    assert getattr(minio_wrapper, "_client", None) is None

    v2_client = ImagesV2Client()
    assert getattr(v2_client, "_client", None) is None


def test_tryon_has_no_hardcoded_ngrok_url_and_returns_503_when_unset(monkeypatch):
    tryon_path = BACKEND_AI_ROOT / "app" / "api" / "routes" / "tryon.py"
    source = tryon_path.read_text(encoding="utf-8")
    assert ("aspire-traps-" + "deserving.ngrok-free.dev") not in source
    assert "ngrok-free.dev" not in source

    monkeypatch.delenv("CATVTON_SERVICE_URL", raising=False)
    from app.api.routes import tryon

    reloaded = importlib.reload(tryon)
    assert reloaded.CATVTON_SERVICE_URL == ""

    app = FastAPI()
    app.include_router(reloaded.router)
    client = TestClient(app)

    jpeg_bytes = _create_valid_jpeg_bytes()
    response = client.post(
        "/api/v1/tryon",
        files={
            "person_image": ("person.jpg", jpeg_bytes, "image/jpeg"),
            "cloth_image": ("cloth.jpg", jpeg_bytes, "image/jpeg"),
        },
        data={"category": "upper"},
    )
    assert response.status_code == 503


def test_repository_secret_scan_across_tracked_files():
    result = subprocess.run(
        ["git", "ls-files"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=True,
    )
    tracked_files = [line.strip() for line in result.stdout.splitlines() if line.strip()]

    findings: list[str] = []
    for rel_path in tracked_files:
        normalized = rel_path.replace("\\", "/")
        if normalized.startswith(EXCLUDED_SCAN_PREFIXES):
            continue
        file_path = REPO_ROOT / rel_path
        if not file_path.is_file() or file_path.suffix.lower() in BINARY_EXTENSIONS:
            continue

        content = file_path.read_text(encoding="utf-8", errors="ignore")
        for literal in FORBIDDEN_LITERALS:
            if literal in content:
                findings.append(f"{normalized} contains forbidden literal '{literal}'")

    assert findings == [], "Leaked literals detected in tracked files:\n" + "\n".join(findings)
