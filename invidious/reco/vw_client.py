"""HTTP client for invidious-vw (Vowpal Wabbit Softmax online contextual bandit)."""

from __future__ import annotations

import json
import os
import sys
import urllib.request
from typing import Any

VW_RECO_URL = os.environ.get("VW_RECO_URL", "http://vw:8090").rstrip("/")


def _log(msg: str) -> None:
    print(f"[YT-Reco/VW] {msg}", file=sys.stderr, flush=True)


def _post_json(path: str, payload: dict[str, Any] | None = None, *, timeout: float = 1.8) -> dict[str, Any] | None:
    data = json.dumps(payload or {}).encode("utf-8")
    req = urllib.request.Request(
        f"{VW_RECO_URL}{path}",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        _log(f"POST {path} failed: {exc}")
        return None


def _get_json(path: str, *, timeout: float = 1.5) -> dict[str, Any] | None:
    req = urllib.request.Request(f"{VW_RECO_URL}{path}", method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None


def predict_slate(
    *,
    user_id: str,
    intervention_level: str,
    shared_features: dict[str, Any],
    candidates: list[dict[str, Any]],
    limit: int = 36,
    max_per_domain: int = 7,
    max_per_author: int = 1,
) -> dict[str, Any] | None:
    if not candidates:
        return {"ok": True, "selected": [], "examples_trained": 0}
    res = _post_json(
        "/predict_slate",
        {
            "user_id": str(user_id),
            "intervention_level": intervention_level,
            "shared_features": shared_features,
            "candidates": candidates,
            "limit": int(limit),
            "max_per_domain": int(max_per_domain),
            "max_per_author": int(max_per_author),
        },
        timeout=2.0,
    )
    return res if isinstance(res, dict) and res.get("ok") else None


def learn_batch(*, user_id: str, examples: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not examples:
        return {"ok": True, "trained_now": 0}
    return _post_json("/learn", {"user_id": str(user_id), "examples": examples}, timeout=2.0)


def reset_user_model(user_id: str) -> bool:
    res = _post_json(f"/reset/{user_id}", {}, timeout=1.5)
    return bool(res and res.get("ok"))


def check_vw_health(*, user_id: str | None = None) -> dict[str, Any]:
    h = _get_json("/health", timeout=1.2)
    if not h or not h.get("ok"):
        return {"vw_ok": False, "vw_examples_trained": 0}
    s = _get_json(f"/stats/{user_id}", timeout=1.2) if user_id else {}
    s = s or {}
    return {
        "vw_ok": True,
        "vw_version": h.get("vw_version", ""),
        "vw_examples_trained": int(s.get("examples_trained") or 0),
        "vw_model_bytes": int(s.get("model_bytes") or 0),
        "vw_domain_probs": s.get("domain_probs") or {},
    }
