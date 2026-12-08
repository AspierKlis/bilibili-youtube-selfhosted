"""Vowpal Wabbit (--cb_explore_adf --squarecb) online contextual bandit service."""

from __future__ import annotations

import json
import math
import os
import random
import re
import threading
import time
from tempfile import TemporaryDirectory
from zipfile import ZipFile
from pathlib import Path
from typing import Any

import vowpalwabbit
from fastapi import FastAPI
from pydantic import BaseModel, Field

MODEL_DIR = Path(os.environ.get("VW_MODEL_DIR", "/data/vw_models"))
MODEL_DIR.mkdir(parents=True, exist_ok=True)

VW_BASE_ARGS = (
    "--cb_explore_adf "
    "--softmax "
    "--lambda 6.0 "
    "--cb_type mtr "
    "--power_t 0 "
    "--learning_rate 0.03 "
    "--l2 1e-4 "
    "--interactions ua "
    "--quiet"
)

app = FastAPI(title="MikuInvidious VW Bandit Service", version="1.0.0")

_global_lock = threading.Lock()
_user_locks: dict[str, threading.RLock] = {}
_user_states: dict[str, dict[str, Any]] = {}


def _safe_uid(uid: int | str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9_-]", "_", str(uid if uid not in (None, "") else "1"))
    return clean[:64] or "1"


def _get_user_lock(uid: int | str) -> threading.RLock:
    k = _safe_uid(uid)
    with _global_lock:
        if k not in _user_locks:
            _user_locks[k] = threading.RLock()
        return _user_locks[k]


def _model_path(uid: int | str) -> Path:
    return MODEL_DIR / f"user_{_safe_uid(uid)}.vw"


def _meta_path(uid: int | str) -> Path:
    return MODEL_DIR / f"user_{_safe_uid(uid)}.meta.json"


def _load_meta(uid: int | str) -> dict[str, Any]:
    mp = _meta_path(uid)
    if mp.exists():
        try:
            data = json.loads(mp.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {"examples_trained": 0}


def _checkpoint_path(uid: int | str) -> Path:
    return MODEL_DIR / f"user_{_safe_uid(uid)}.zip"


def _get_user_state(uid: int | str) -> dict[str, Any]:
    k = _safe_uid(uid)
    with _get_user_lock(k):
        if k in _user_states:
            return _user_states[k]
        legacy = _model_path(k)
        checkpoint = _checkpoint_path(k)
        if checkpoint.exists():
            with ZipFile(checkpoint) as archive, TemporaryDirectory(dir=MODEL_DIR) as directory:
                model = Path(directory) / "model.vw"
                model.write_bytes(archive.read("model.vw"))
                meta = json.loads(archive.read("metadata.json"))
                ws = vowpalwabbit.Workspace(f"-i {model} {VW_BASE_ARGS}")
        else:
            args = f"-i {legacy} {VW_BASE_ARGS}" if legacy.exists() and legacy.stat().st_size else VW_BASE_ARGS
            ws = vowpalwabbit.Workspace(args)
            meta = _load_meta(k)
        state = {
            "ws": ws,
            "examples_trained": int(meta.get("examples_trained") or 0),
            "accepted_events": {int(event_id): stamp for event_id, stamp in meta.get("accepted_events", {}).items()},
        }
        _user_states[k] = state
        return state


def _persist_user_state(uid: int | str, state: dict[str, Any]) -> None:
    with TemporaryDirectory(dir=MODEL_DIR) as directory:
        model = Path(directory) / "model.vw"
        checkpoint = Path(directory) / "checkpoint.zip"
        state["ws"].save(str(model))
        with ZipFile(checkpoint, "w") as archive:
            archive.write(model, "model.vw")
            archive.writestr("metadata.json", json.dumps({
                "examples_trained": state["examples_trained"],
                "accepted_events": state["accepted_events"],
            }))
        with checkpoint.open("rb") as handle:
            os.fsync(handle.fileno())
        os.replace(checkpoint, _checkpoint_path(uid))


def _format_namespace(ns: str, feats: dict[str, Any]) -> str:
    tokens: list[str] = []
    for k, v in feats.items():
        if v is None or v == "":
            continue
        clean_k = str(k).replace(" ", "_").replace(":", "_").replace("|", "_")
        if isinstance(v, bool):
            if v:
                tokens.append(clean_k)
        elif isinstance(v, (int, float)):
            if not math.isfinite(float(v)):
                continue
            tokens.append(f"{clean_k}:{float(v):.6f}")
        else:
            clean_v = str(v).replace(" ", "_").replace(":", "_").replace("|", "_")
            tokens.append(f"{clean_k}={clean_v}")
    return f"|{ns} " + " ".join(tokens) if tokens else f"|{ns} _none"


def _build_adf_lines(
    shared_features: dict[str, Any],
    candidates_features: list[dict[str, Any]],
    *,
    chosen_idx: int | None = None,
    cost: float | None = None,
    probability: float | None = None,
) -> list[str]:
    lines = [f"shared {_format_namespace('u', shared_features)}"]
    for idx, feats in enumerate(candidates_features):
        a_str = _format_namespace("a", feats)
        if chosen_idx is not None and idx == chosen_idx and cost is not None and probability is not None:
            p = max(1e-4, min(1.0, float(probability)))
            c = max(-2.0, min(2.0, float(cost)))
            lines.append(f"0:{c:.6f}:{p:.6f} {a_str}")
        else:
            lines.append(a_str)
    return lines


def _apply_intervention(vw_probs: list[float], level: str, examples_trained: int) -> list[float]:
    n = len(vw_probs)
    if n == 0:
        return []
    probs = [max(1e-6, float(p)) for p in vw_probs]
    s = sum(probs)
    probs = [p / s for p in probs]

    if level == "explore":
        probs = [1.0 / n for _ in probs]
    elif level == "focused" and examples_trained >= 100:
        probs = [p ** 1.5 for p in probs]
        s2 = sum(probs)
        probs = [p / s2 for p in probs]
    return probs


class CandidateItem(BaseModel):
    bvid: str
    domain: str = "other"
    author_id: int | str = 0
    features: dict[str, Any] = Field(default_factory=dict)


class PredictSlateRequest(BaseModel):
    user_id: int | str = 1
    intervention_level: str = "balanced"
    shared_features: dict[str, Any] = Field(default_factory=dict)
    candidates: list[CandidateItem] = Field(default_factory=list)
    limit: int = 28
    max_per_domain: int = 6
    max_per_author: int = 1
    seed: int | None = None


class LearnExample(BaseModel):
    event_id: int | None = None
    shared_features: dict[str, Any] = Field(default_factory=dict)
    candidates_features: list[dict[str, Any]] = Field(default_factory=list)
    chosen_idx: int
    cost: float
    probability: float


class LearnRequest(BaseModel):
    user_id: int | str = 1
    examples: list[LearnExample] = Field(default_factory=list)


@app.get("/health")
def health() -> dict[str, Any]:
    return {
        "ok": True,
        "vw_version": getattr(vowpalwabbit, "__version__", "unknown"),
        "loaded_users": sorted(_user_states.keys()),
    }


@app.post("/predict_slate")
def predict_slate(req: PredictSlateRequest) -> dict[str, Any]:
    uid = _safe_uid(req.user_id)
    cands = req.candidates
    if not cands:
        return {"ok": True, "selected": [], "examples_trained": 0}

    lock = _get_user_lock(uid)
    with lock:
        state = _get_user_state(uid)
        ws = state["ws"]
        examples_trained = int(state["examples_trained"])
        lines = _build_adf_lines(
            req.shared_features,
            [c.features for c in cands],
        )
        vw_probs = list(ws.predict(lines))

    if req.limit == 0:
        return {"ok": True, "scores": vw_probs, "examples_trained": examples_trained}

    probs = _apply_intervention(vw_probs, req.intervention_level, examples_trained)
    rng = random.Random(req.seed) if req.seed is not None else random

    # Weighted sampling without replacement with hard per-author / per-domain caps
    selected: list[dict[str, Any]] = []
    chosen_indices: set[int] = set()
    author_counts: dict[str, int] = {}
    domain_counts: dict[str, int] = {}

    def _sample_pass(enforce_domain: bool) -> None:
        while len(selected) < req.limit:
            eligible: list[tuple[int, float]] = []
            for idx, c in enumerate(cands):
                if idx in chosen_indices:
                    continue
                aid_str = str(c.author_id or "")
                if req.max_per_author > 0 and aid_str and aid_str != "0":
                    if author_counts.get(aid_str, 0) >= req.max_per_author:
                        continue
                if enforce_domain and req.max_per_domain > 0:
                    if domain_counts.get(c.domain, 0) >= req.max_per_domain:
                        continue
                eligible.append((idx, probs[idx]))
            if not eligible:
                break
            total_w = sum(w for _, w in eligible)
            r = rng.random() * total_w
            acc = 0.0
            pick_idx = eligible[-1][0]
            for idx, w in eligible:
                acc += w
                if acc >= r:
                    pick_idx = idx
                    break
            c = cands[pick_idx]
            chosen_indices.add(pick_idx)
            aid_str = str(c.author_id or "")
            if aid_str and aid_str != "0":
                author_counts[aid_str] = author_counts.get(aid_str, 0) + 1
            domain_counts[c.domain] = domain_counts.get(c.domain, 0) + 1
            selected.append(
                {
                    "bvid": c.bvid,
                    "rank": len(selected),
                    "chosen_prob": float(probs[pick_idx] / total_w),
                    "vw_prob": float(vw_probs[pick_idx]),
                }
            )

    _sample_pass(enforce_domain=True)
    if len(selected) < req.limit:
        _sample_pass(enforce_domain=False)

    return {
        "ok": True,
        "selected": selected,
        "examples_trained": examples_trained,
    }


@app.post("/learn")
def learn(req: LearnRequest) -> dict[str, Any]:
    uid = _safe_uid(req.user_id)
    if not req.examples:
        state = _get_user_state(uid)
        return {"ok": True, "trained_now": 0, "examples_trained": int(state["examples_trained"])}

    trained_now = 0
    accepted_ids: list[int] = []
    with _get_user_lock(uid):
        state = _get_user_state(uid)
        ws = state["ws"]
        now = int(time.time())
        events = {eid: stamp for eid, stamp in state["accepted_events"].items() if stamp >= now - 31 * 86400}
        try:
            for ex in req.examples:
                if ex.event_id is not None and ex.event_id in events:
                    accepted_ids.append(ex.event_id)
                    continue
                if not 0 <= ex.chosen_idx < len(ex.candidates_features):
                    continue
                ws.learn(_build_adf_lines(
                    ex.shared_features,
                    ex.candidates_features,
                    chosen_idx=ex.chosen_idx,
                    cost=ex.cost,
                    probability=ex.probability,
                ))
                trained_now += 1
                if ex.event_id is not None:
                    events[ex.event_id] = now
                    accepted_ids.append(ex.event_id)
            if trained_now:
                state["examples_trained"] += trained_now
                state["accepted_events"] = events
                _persist_user_state(uid, state)
        except Exception:
            _user_states.pop(uid, None)
            ws.finish()
            raise
        return {
            "ok": True,
            "trained_now": trained_now,
            "accepted_event_ids": accepted_ids,
            "examples_trained": state["examples_trained"],
        }


@app.post("/reset/{user_id}")
def reset_user(user_id: str) -> dict[str, Any]:
    uid = _safe_uid(user_id)
    lock = _get_user_lock(uid)
    with lock:
        old = _user_states.pop(uid, None)
        if old is not None:
            try:
                old["ws"].finish()
            except Exception:
                pass
        for p in (_model_path(uid), _meta_path(uid), _checkpoint_path(uid)):
            if p.exists():
                p.unlink()
    return {"ok": True, "user_id": uid}


@app.get("/stats/{user_id}")
def user_stats(user_id: str) -> dict[str, Any]:
    uid = _safe_uid(user_id)
    lock = _get_user_lock(uid)
    with lock:
        state = _get_user_state(uid)
        ws = state["ws"]
        domains = [
            "tech_digital",
            "anime_acg",
            "game",
            "knowledge",
            "life",
            "cinephile",
            "music",
            "food",
            "animal",
            "sports",
            "car",
            "ent",
            "news",
        ]
        cands = [{"domain": d, "views_b": "5w_20w", "age_b": "1_3d"} for d in domains]
        lines = _build_adf_lines({"cold": 0}, cands)
        probs = list(ws.predict(lines))
        domain_probs = {d: round(float(p), 4) for d, p in zip(domains, probs, strict=True)}
        mpath = _checkpoint_path(uid) if _checkpoint_path(uid).exists() else _model_path(uid)
        return {
            "ok": True,
            "user_id": uid,
            "examples_trained": int(state["examples_trained"]),
            "model_bytes": mpath.stat().st_size if mpath.exists() else 0,
            "domain_probs": domain_probs,
        }
