"""
Shared CPU/CI pytest configuration and lightweight module stubs for backend-ai.
Allows pytest collection and unit tests to run cleanly without live Postgres,
MinIO, Qdrant, RabbitMQ, or GPU/ML weight downloads.
"""

import importlib.util
import os
import sys
import types
from unittest.mock import MagicMock

BACKEND_AI_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_AI_ROOT not in sys.path:
    sys.path.insert(0, BACKEND_AI_ROOT)


def _is_package_available(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def _ensure_stub_module(fullname: str, attrs: dict | None = None) -> types.ModuleType:
    if fullname in sys.modules:
        mod = sys.modules[fullname]
    else:
        mod = types.ModuleType(fullname)
        sys.modules[fullname] = mod

    if attrs:
        for k, v in attrs.items():
            if not hasattr(mod, k):
                setattr(mod, k, v)
    return mod


def _install_ci_stubs() -> None:
    if not _is_package_available("torch"):
        torch_mod = _ensure_stub_module("torch", {
            "cuda": MagicMock(is_available=MagicMock(return_value=False)),
            "float16": "float16",
            "float32": "float32",
            "no_grad": MagicMock(return_value=MagicMock(__enter__=MagicMock(), __exit__=MagicMock())),
            "device": MagicMock(return_value="cpu"),
        })
        nn_mod = _ensure_stub_module("torch.nn", {})
        f_mod = _ensure_stub_module("torch.nn.functional", {"normalize": MagicMock()})
        nn_mod.functional = f_mod
        torch_mod.nn = nn_mod

    if not _is_package_available("transformers"):
        _ensure_stub_module("transformers", {
            "CLIPModel": MagicMock(from_pretrained=MagicMock(return_value=MagicMock())),
            "CLIPProcessor": MagicMock(from_pretrained=MagicMock(return_value=MagicMock())),
            "MarianMTModel": MagicMock(from_pretrained=MagicMock(return_value=MagicMock())),
            "MarianTokenizer": MagicMock(from_pretrained=MagicMock(return_value=MagicMock())),
        })

    for pkg in ("open_clip", "onnxruntime", "sentence_transformers", "peft"):
        if not _is_package_available(pkg):
            _ensure_stub_module(pkg, {"InferenceSession": MagicMock()})

    if not _is_package_available("google.generativeai"):
        google_mod = _ensure_stub_module("google", {})
        genai_mod = _ensure_stub_module("google.generativeai", {"configure": MagicMock(), "GenerativeModel": MagicMock()})
        google_mod.generativeai = genai_mod

    if not _is_package_available("apscheduler"):
        aps = _ensure_stub_module("apscheduler", {})
        sched = _ensure_stub_module("apscheduler.schedulers", {})
        async_sched = _ensure_stub_module("apscheduler.schedulers.asyncio", {
            "AsyncIOScheduler": MagicMock(),
        })
        aps.schedulers = sched
        sched.asyncio = async_sched

    if not _is_package_available("minio"):
        _ensure_stub_module("minio", {"Minio": MagicMock()})

    if not _is_package_available("qdrant_client"):
        qc = _ensure_stub_module("qdrant_client", {"QdrantClient": MagicMock()})
        qc_http = _ensure_stub_module("qdrant_client.http", {})
        qc_models = _ensure_stub_module("qdrant_client.http.models", {
            "Distance": MagicMock(COSINE="Cosine"),
            "PointStruct": MagicMock(),
            "VectorParams": MagicMock(),
            "Filter": MagicMock(),
            "FieldCondition": MagicMock(),
            "MatchValue": MagicMock(),
            "MatchAny": MagicMock(),
        })
        qc.http = qc_http
        qc_http.models = qc_models


_install_ci_stubs()
