"""Validated recommendation event processing and training orchestration."""

from __future__ import annotations

from typing import Any

from .store import update_watch_ping
from .training import train_ready_events as _train_ready_events


def validate_watch_ping(data: Any) -> tuple[str, float, float, int] | None:
    if not isinstance(data, dict):
        return None
    bvid = str(data.get("bvid") or "").strip()
    if not bvid.startswith("BV") or len(bvid) < 6:
        return None
    try:
        played_sec = float(data.get("played_sec") or 0.0)
        progress = float(data.get("progress") or 0.0)
        current_sec = int(float(data.get("current_sec") or 0.0))
    except (TypeError, ValueError, OverflowError):
        return None
    if not (0.0 <= played_sec <= 7 * 24 * 3600):
        return None
    if not (0.0 <= progress <= 1.0):
        return None
    return bvid, played_sec, progress, max(0, current_sec)


def process_watch_ping(*, user_id: int, data: Any) -> float | None:
    parsed = validate_watch_ping(data)
    if parsed is None:
        return None
    bvid, played_sec, progress, current_sec = parsed
    try:
        page = max(1, int(data.get("p") or 1))
    except (TypeError, ValueError, OverflowError):
        page = 1
    episode_duration = data.get("episode_duration")
    if type(episode_duration) is not int or not 1 <= episode_duration <= 7 * 86400:
        episode_duration = None
    return update_watch_ping(
        bvid,
        played_sec,
        progress,
        current_sec=current_sec,
        completed=data.get("completed") is True,
        page=page,
        ep_completed=data.get("ep_completed") is True,
        episode_duration=episode_duration,
        user_id=user_id,
    )


def train_ready_events(*, user_id: int, limit: int = 16) -> int:
    return _train_ready_events(user_id=user_id, limit=limit)
