"""Ollama lightweight embedding client (qwen3-embedding:0.6b, stdlib urllib)."""

from __future__ import annotations

import json
import os
import sys
import urllib.request
from typing import Any

from store import pack_vec

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://ollama:11434").rstrip("/")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "qwen3-embedding:0.6b")
EMBED_DIM = 256

_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
_warned_once = False


def embed_texts(
    texts: list[str],
    *,
    dim: int = EMBED_DIM,
    timeout: float = 20.0,
) -> list[bytes | None]:
    """Batch-embed titles/metadata via Ollama /api/embed with keep_alive=2m."""
    global _warned_once
    if not texts:
        return []
    url = f"{OLLAMA_URL}/api/embed"
    body = json.dumps(
        {
            "model": OLLAMA_MODEL,
            "input": texts,
            "keep_alive": "2m",
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with _opener.open(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        embeddings = data.get("embeddings")
        if not isinstance(embeddings, list) or len(embeddings) != len(texts):
            return [None] * len(texts)
        _warned_once = False
        return [pack_vec(vec, dim=dim) if isinstance(vec, list) else None for vec in embeddings]
    except Exception as exc:
        if not _warned_once:
            print(
                f"[Reco/Embed] Ollama embed unavailable ({exc}); falling back to sparse/tag signals",
                file=sys.stderr,
                flush=True,
            )
            _warned_once = True
        return [None] * len(texts)


def check_ollama_health(timeout: float = 2.0) -> dict[str, Any]:
    """Check whether Ollama is reachable and OLLAMA_MODEL is installed."""
    url = f"{OLLAMA_URL}/api/tags"
    req = urllib.request.Request(url, method="GET")
    try:
        with _opener.open(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        models = [m.get("name") for m in (data.get("models") or []) if isinstance(m, dict)]
        has_model = any(
            m == OLLAMA_MODEL or (isinstance(m, str) and m.startswith(OLLAMA_MODEL + ":"))
            for m in models
        )
        return {
            "ollama_ok": True,
            "model": OLLAMA_MODEL,
            "model_ready": has_model,
            "url": OLLAMA_URL,
        }
    except Exception as exc:
        return {
            "ollama_ok": False,
            "model": OLLAMA_MODEL,
            "model_ready": False,
            "url": OLLAMA_URL,
            "error": str(exc),
        }
