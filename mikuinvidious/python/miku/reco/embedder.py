# Copyright (c) 2023-2026 MikuInvidious Team
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Ollama lightweight Chinese embedding client (qwen3-embedding:0.6b)."""

from __future__ import annotations

import os
import sys
from typing import Any

import httpx

from .store import pack_vec

OLLAMA_EMBED_URL = os.environ.get("OLLAMA_EMBED_URL", "http://ollama:11434").rstrip("/")
OLLAMA_EMBED_MODEL = os.environ.get("OLLAMA_EMBED_MODEL", "qwen3-embedding:0.6b")
EMBED_DIM = 256

_warned_once = False


async def embed_texts(
    texts: list[str],
    *,
    dim: int = EMBED_DIM,
    timeout: float = 30.0,
) -> list[bytes | None]:
    """Batch-embed titles/tags via Ollama /api/embed with keep_alive=2m."""
    global _warned_once
    if not texts:
        return []
    url = f"{OLLAMA_EMBED_URL}/api/embed"
    payload = {
        "model": OLLAMA_EMBED_MODEL,
        "input": texts,
        "keep_alive": "2m",
    }
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(url, json=payload)
            resp.raise_for_status()
            data = resp.json()
        embeddings = data.get("embeddings")
        if not isinstance(embeddings, list) or len(embeddings) != len(texts):
            return [None] * len(texts)
        _warned_once = False
        return [pack_vec(vec, dim=dim) if isinstance(vec, list) else None for vec in embeddings]
    except Exception as exc:
        if not _warned_once:
            print(f"[Reco/Embed] Ollama embed unavailable ({exc}); falling back to sparse/tag signals", file=sys.stderr, flush=True)
            _warned_once = True
        return [None] * len(texts)


async def check_ollama_health(timeout: float = 2.0) -> dict[str, Any]:
    """Check whether Ollama is reachable and OLLAMA_EMBED_MODEL is installed."""
    url = f"{OLLAMA_EMBED_URL}/api/tags"
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            data = resp.json()
        models = [m.get("name") for m in (data.get("models") or []) if isinstance(m, dict)]
        has_model = any(
            m == OLLAMA_EMBED_MODEL or (isinstance(m, str) and m.startswith(OLLAMA_EMBED_MODEL + ":"))
            for m in models
        )
        return {
            "ollama_ok": True,
            "model": OLLAMA_EMBED_MODEL,
            "model_ready": has_model,
            "url": OLLAMA_EMBED_URL,
        }
    except Exception as exc:
        return {
            "ollama_ok": False,
            "model": OLLAMA_EMBED_MODEL,
            "model_ready": False,
            "url": OLLAMA_EMBED_URL,
            "error": str(exc),
        }
