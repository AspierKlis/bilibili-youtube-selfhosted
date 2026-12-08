"""Validated recommendation event processing and training orchestration."""

from __future__ import annotations

from typing import Any

from store import update_watch_ping
from training import train_ready_events as _train_ready_events


def validate_watch_ping(data: Any) -> tuple[str, float, float, float | None] | None:
    if not isinstance(data, dict):
        return None
    video_id = str(data.get("videoId") or data.get("video_id") or data.get("bvid") or "").strip()
    if len(video_id) < 6:
        return None
    try:
        played_sec = float(data.get("played_sec") or 0.0)
        progress = float(data.get("progress") or 0.0)
        raw_current = data.get("current_sec")
        current_sec = float(raw_current) if raw_current is not None else None
    except (TypeError, ValueError):
        return None
    if not (0.0 <= played_sec <= 7 * 24 * 3600):
        return None
    if not (0.0 <= progress <= 1.0):
        return None
    if current_sec is not None and not (0.0 <= current_sec <= 7 * 24 * 3600):
        return None
    return video_id, played_sec, progress, current_sec


def process_watch_ping(*, user_id: str, data: Any) -> float | None:
    parsed = validate_watch_ping(data)
    if parsed is None:
        return None
    video_id, played_sec, progress, current_sec = parsed
    return update_watch_ping(
        user_id,
        video_id,
        played_sec,
        progress,
        current_sec=current_sec,
    )


def train_ready_events(*, user_id: str, limit: int = 16) -> int:
    return _train_ready_events(user_id=user_id, limit=limit)
