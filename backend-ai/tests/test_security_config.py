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
import sys
import threading
import types
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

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
        "APP_SECURITY_VALIDATE_SECRETS",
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
        "RABBITMQ_ENABLED",
        "RABBITMQ_PASSWORD",
        "RABBITMQ_URL",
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


def test_postgres_and_minio_clients_reject_weak_secrets(isolated_env, monkeypatch):
    from app.clients import postgres_client
    from app.clients.minio_client import MinIOClientWrapper

    for weak_pg in ("postgres", "postgres_" + "secure_password_123", "changeme", "change-this-postgres-password"):
        monkeypatch.setenv("POSTGRES_PASSWORD", weak_pg)
        with pytest.raises(RuntimeError):
            postgres_client.get_database_url()

    monkeypatch.setenv("POSTGRES_PASSWORD", "StrongPostgresSecret!987654321")
    db_url = postgres_client.get_database_url()
    assert "StrongPostgresSecret!987654321" in db_url

    for weak_secret in ("minioadmin", "minioadmin_" + "secure_password_123", "changeme"):
        monkeypatch.setenv("MINIO_ACCESS_KEY", "prod-minio-user-89ab")
        monkeypatch.setenv("MINIO_SECRET_KEY", weak_secret)
        wrapper = MinIOClientWrapper()
        with pytest.raises(RuntimeError):
            wrapper._ensure_initialized()

    monkeypatch.setenv("MINIO_ACCESS_KEY", "change-this-minio-user")
    monkeypatch.setenv("MINIO_SECRET_KEY", "StrongMinioSecret!987654321")
    wrapper_bad_key = MinIOClientWrapper()
    with pytest.raises(RuntimeError):
        wrapper_bad_key._ensure_initialized()

    monkeypatch.setenv("MINIO_ACCESS_KEY", "prod-minio-user-89ab")
    monkeypatch.setenv("MINIO_SECRET_KEY", "StrongMinioSecret!987654321")
    wrapper_ok = MinIOClientWrapper()
    wrapper_ok._ensure_initialized()
    assert wrapper_ok._client is not None


def _import_main_with_stubs():
    """Import app.main with lightweight stubs for heavy ML/infra modules."""
    saved = {}

    def _stub(name: str, mod: types.ModuleType) -> None:
        saved[name] = sys.modules.get(name)
        sys.modules[name] = mod

    clip_mod = types.ModuleType("app.embedding.clip_model")
    clip_mod.clip_model = MagicMock()
    clip_mod.NO_SLEEVE_NECK = set()
    clip_mod.expand_category_group = lambda cats: list(cats)
    _stub("app.embedding.clip_model", clip_mod)

    det_mod = types.ModuleType("app.detector.garment_detector")
    det_mod.garment_detector = MagicMock(is_stub=True)
    det_mod.GarmentLabel = MagicMock()
    _stub("app.detector.garment_detector", det_mod)

    q_mod = types.ModuleType("app.qdrant.client")
    q_mod.qdrant_client_wrapper = MagicMock()
    _stub("app.qdrant.client", q_mod)

    q_v2_mod = types.ModuleType("app.qdrant.images_v2_client")
    q_v2_mod.images_v2_client = MagicMock()
    _stub("app.qdrant.images_v2_client", q_v2_mod)

    idx_mod = types.ModuleType("app.services.indexing_service")
    idx_mod.process_pending_images = MagicMock()
    _stub("app.services.indexing_service", idx_mod)

    llm_mod = types.ModuleType("app.services.llm_intent_parser")
    llm_mod.parse_fashion_intent = AsyncMock(return_value={})
    _stub("app.services.llm_intent_parser", llm_mod)

    if "app.main" in sys.modules:
        main_mod = importlib.reload(sys.modules["app.main"])
    else:
        main_mod = importlib.import_module("app.main")

    return main_mod, saved


def _restore_modules(saved: dict) -> None:
    for name, prev in saved.items():
        if prev is None:
            sys.modules.pop(name, None)
        else:
            sys.modules[name] = prev


@pytest.mark.parametrize(
    "bad_env",
    [
        {"POSTGRES_PASSWORD": "postgres", "MINIO_ACCESS_KEY": "prod-minio-user-89ab", "MINIO_SECRET_KEY": "StrongMinioSecret!987654321"},
        {"POSTGRES_PASSWORD": "StrongPostgresSecret!987654321", "MINIO_ACCESS_KEY": "prod-minio-user-89ab", "MINIO_SECRET_KEY": "minioadmin"},
        {"POSTGRES_PASSWORD": "change-this-postgres-password", "MINIO_ACCESS_KEY": "prod-minio-user-89ab", "MINIO_SECRET_KEY": "StrongMinioSecret!987654321"},
    ],
)
def test_main_lifespan_fails_fast_on_weak_or_placeholder_secrets(isolated_env, monkeypatch, bad_env):
    for k, v in bad_env.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("APP_ENV", "docker")
    monkeypatch.setenv("APP_SECURITY_VALIDATE_SECRETS", "true")
    monkeypatch.setenv("RABBITMQ_ENABLED", "false")

    main_mod, saved = _import_main_with_stubs()
    try:
        fake_scheduler = MagicMock()
        fake_mq = MagicMock()
        fake_mq.start = AsyncMock()
        fake_mq.stop = AsyncMock()
        monkeypatch.setattr(main_mod, "scheduler", fake_scheduler)
        monkeypatch.setattr(main_mod, "mq_consumer", fake_mq)

        with pytest.raises(ValueError):
            with TestClient(main_mod.app):
                pass

        fake_scheduler.start.assert_not_called()
        fake_mq.start.assert_not_called()
    finally:
        sys.modules.pop("app.main", None)
        _restore_modules(saved)


def test_is_forbidden_catvton_host_rejects_ssrf_and_allows_valid_hosts(isolated_env):
    from app.config.setting import Settings, is_forbidden_catvton_host

    leaked_host = "aspire-traps-" + "deserving.ngrok-free.dev"
    for bad_host in (
        leaked_host,
        f"{leaked_host}.",
        f" {leaked_host.upper()}. ",
        "169.254.169.254",
        "[::1]",
        "::1",
        "0.0.0.0",
        "::",
        "LOCALHOST",
        "localhost.",
        "api.localhost",
        "127.0.0.1",
        "::ffff:127.0.0.1",
    ):
        assert is_forbidden_catvton_host(bad_host) is True, f"Expected forbidden: {bad_host}"

    for allowed_host in (
        "host.docker.internal",
        "catvton.local",
        "tryon.internal.example",
        None,
        "",
    ):
        assert is_forbidden_catvton_host(allowed_host) is False, f"Expected allowed: {allowed_host}"

    for bad_url in (
        f"https://{leaked_host}./api/tryon",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]:8001/tryon",
        "http://0.0.0.0:8001/tryon",
        "http://LOCALHOST:8001/tryon",
    ):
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

    for good_url in (
        "http://host.docker.internal:8001/api/tryon",
        "https://tryon.internal.example/api/tryon",
    ):
        cfg = Settings(
            _env_file=None,
            app_env="docker",
            postgres_password="StrongPostgresSecret!987654321",
            minio_access_key="prod-minio-user-89ab",
            minio_secret_key="StrongMinioSecret!987654321",
            catvton_service_url=good_url,
        )
        cfg.validate_runtime_secrets()


def test_main_lifespan_succeeds_with_strong_secrets_and_supports_opt_out(isolated_env, monkeypatch):
    main_mod, saved = _import_main_with_stubs()
    try:
        fake_scheduler = MagicMock()
        fake_mq = MagicMock()
        fake_mq.start = AsyncMock()
        fake_mq.stop = AsyncMock()
        monkeypatch.setattr(main_mod, "scheduler", fake_scheduler)
        monkeypatch.setattr(main_mod, "mq_consumer", fake_mq)
        monkeypatch.setattr(main_mod, "SessionLocal", MagicMock(side_effect=RuntimeError("no db in unit test")))

        # 1. Strong secrets matching docker-compose.yml env vars pass startup validation
        monkeypatch.setenv("APP_ENV", "docker")
        monkeypatch.setenv("APP_SECURITY_VALIDATE_SECRETS", "true")
        monkeypatch.setenv("POSTGRES_PASSWORD", "StrongPostgresSecret!987654321")
        monkeypatch.setenv("MINIO_ACCESS_KEY", "prod-minio-user-89ab")
        monkeypatch.setenv("MINIO_SECRET_KEY", "StrongMinioSecret!987654321")
        monkeypatch.setenv("CATVTON_SERVICE_URL", "")
        monkeypatch.setenv("RABBITMQ_ENABLED", "false")

        with TestClient(main_mod.app) as client:
            resp = client.get("/health")
            assert resp.status_code == 200
            assert resp.json() == {"status": "ok", "service": "backend-ai"}

        fake_scheduler.start.assert_called_once()
        fake_mq.start.assert_awaited_once()
        fake_mq.stop.assert_awaited_once()
        fake_scheduler.shutdown.assert_called_once()

        # 2. APP_SECURITY_VALIDATE_SECRETS=false bypasses startup validation in local dev
        fake_scheduler.reset_mock()
        fake_mq.start.reset_mock()
        fake_mq.stop.reset_mock()
        monkeypatch.setenv("APP_SECURITY_VALIDATE_SECRETS", "false")
        monkeypatch.setenv("POSTGRES_PASSWORD", "postgres")
        monkeypatch.setenv("MINIO_SECRET_KEY", "minioadmin")

        with TestClient(main_mod.app) as client:
            assert client.get("/health").status_code == 200

        fake_scheduler.start.assert_called_once()
        fake_mq.start.assert_awaited_once()
    finally:
        sys.modules.pop("app.main", None)
        _restore_modules(saved)


def test_is_forbidden_catvton_host_rejects_ssrf_and_allows_valid_hosts(isolated_env):
    from app.config.setting import Settings, is_forbidden_catvton_host

    leaked_host = "aspire-traps-" + "deserving.ngrok-free.dev"
    for bad_host in (
        leaked_host,
        f"{leaked_host}.",
        f" {leaked_host.upper()}. ",
        "169.254.169.254",
        "[::1]",
        "::1",
        "0.0.0.0",
        "::",
        "LOCALHOST",
        "localhost.",
        "api.localhost",
        "127.0.0.1",
        "::ffff:127.0.0.1",
    ):
        assert is_forbidden_catvton_host(bad_host) is True, f"Expected forbidden: {bad_host}"

    for allowed_host in (
        "host.docker.internal",
        "catvton.local",
        "tryon.internal.example",
        None,
        "",
    ):
        assert is_forbidden_catvton_host(allowed_host) is False, f"Expected allowed: {allowed_host}"

    for bad_url in (
        f"https://{leaked_host}./api/tryon",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]:8001/tryon",
        "http://0.0.0.0:8001/tryon",
        "http://LOCALHOST:8001/tryon",
    ):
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

    for good_url in (
        "http://host.docker.internal:8001/api/tryon",
        "https://tryon.internal.example/api/tryon",
    ):
        cfg = Settings(
            _env_file=None,
            app_env="docker",
            postgres_password="StrongPostgresSecret!987654321",
            minio_access_key="prod-minio-user-89ab",
            minio_secret_key="StrongMinioSecret!987654321",
            catvton_service_url=good_url,
        )
        cfg.validate_runtime_secrets()


def test_postgres_session_local_does_not_deadlock(isolated_env, monkeypatch):
    from app.clients import postgres_client

    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
    postgres_client._engine = None
    postgres_client._session_factory = None

    result: dict[str, object] = {}

    def _open_session() -> None:
        try:
            result["session"] = postgres_client.SessionLocal()
        except BaseException as exc:  # pragma: no cover
            result["error"] = exc

    thread = threading.Thread(target=_open_session, daemon=True)
    try:
        thread.start()
        thread.join(timeout=3.0)
        assert not thread.is_alive(), "SessionLocal() deadlocked during lazy engine/session initialization"
        assert "error" not in result, f"SessionLocal() failed: {result.get('error')}"
        assert result.get("session") is not None
    finally:
        session = result.get("session")
        if session is not None:
            session.close()
        if postgres_client._engine is not None:
            postgres_client._engine.dispose()
        postgres_client._engine = None
        postgres_client._session_factory = None
