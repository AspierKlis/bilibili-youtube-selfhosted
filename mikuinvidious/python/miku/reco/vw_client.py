# Copyright (c) 2023-2026 MikuInvidious Team
# SPDX-License-Identifier: AGPL-3.0-or-later
"""HTTP client for the Vowpal Wabbit (--cb_explore_adf --squarecb) sidecar."""

from __future__ import annotations

import os
import sys
from typing import Any

import httpx

VW_RECO_URL = os.environ.get("VW_RECO_URL", "http://vw:8090").rstrip("/")


def _log(msg: str) -> None:
    print(f"[Reco/VW] {msg}", file=sys.stderr, flush=True)


def predict_slate(
    *,
    user_id: int,
    intervention_level: str,
    shared_features: dict[str, Any],
    candidates: list[dict[str, Any]],
    limit: int = 28,
    max_per_domain: int = 6,
    max_per_author: int = 1,
    timeout: float = 1.8,
) -> dict[str, Any] | None:
    """Ask miku_vw for SquareCB exploration-sampled slate and exact sampling probabilities."""
    if not candidates:
        return {"ok": True, "selected": [], "examples_trained": 0}
    payload = {
        "user_id": f"creator-topic-v2-{int(user_id)}",
        "intervention_level": intervention_level,
        "shared_features": shared_features,
        "candidates": candidates,
        "limit": int(limit),
        "max_per_domain": int(max_per_domain),
        "max_per_author": int(max_per_author),
    }
    try:
        with httpx.Client(timeout=timeout) as client:
            resp = client.post(f"{VW_RECO_URL}/predict_slate", json=payload)
            resp.raise_for_status()
            data = resp.json()
            if isinstance(data, dict) and data.get("ok"):
                return data
    except Exception as exc:
        _log(f"predict_slate failed: {exc}")
    return None


def learn_batch(
    *,
    user_id: int,
    examples: list[dict[str, Any]],
    timeout: float = 1.8,
) -> dict[str, Any] | None:
    """Send settled counterfactual bandit examples to miku_vw for online learning."""
    if not examples:
        return {"ok": True, "trained_now": 0}
    payload = {
        "user_id": f"creator-topic-v2-{int(user_id)}",
        "examples": examples,
    }
    try:
        with httpx.Client(timeout=timeout) as client:
            resp = client.post(f"{VW_RECO_URL}/learn", json=payload)
            resp.raise_for_status()
            data = resp.json()
            if isinstance(data, dict) and data.get("ok"):
                return data
    except Exception as exc:
        _log(f"learn_batch failed: {exc}")
    return None


def reset_user_model(user_id: int, *, timeout: float = 1.5) -> bool:
    """Reset persisted VW model for user_id."""
    try:
        with httpx.Client(timeout=timeout) as client:
            resp = client.post(f"{VW_RECO_URL}/reset/creator-topic-v2-{int(user_id)}")
            return resp.status_code == 200
    except Exception as exc:
        _log(f"reset_user_model failed: {exc}")
        return False


def get_user_vw_stats(user_id: int, *, timeout: float = 1.2) -> dict[str, Any] | None:
    try:
        with httpx.Client(timeout=timeout) as client:
            resp = client.get(f"{VW_RECO_URL}/stats/creator-topic-v2-{int(user_id)}")
            if resp.status_code == 200:
                return resp.json()
    except Exception:
        pass
    return None


async def check_vw_health(*, user_id: int = 1, timeout: float = 1.5) -> dict[str, Any]:
    """Check miku_vw availability and user model stats for /api/recsys/status."""
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            r_health = await client.get(f"{VW_RECO_URL}/health")
            r_health.raise_for_status()
            h = r_health.json()
            r_stats = await client.get(f"{VW_RECO_URL}/stats/creator-topic-v2-{int(user_id)}")
            s = r_stats.json() if r_stats.status_code == 200 else {}
        return {
            "vw_ok": bool(h.get("ok")),
            "vw_version": h.get("vw_version", ""),
            "vw_examples_trained": int(s.get("examples_trained") or 0),
            "vw_model_bytes": int(s.get("model_bytes") or 0),
            "vw_domain_probs": s.get("domain_probs") or {},
        }
    except Exception as exc:
        return {
            "vw_ok": False,
            "vw_error": str(exc),
            "vw_examples_trained": 0,
        }
