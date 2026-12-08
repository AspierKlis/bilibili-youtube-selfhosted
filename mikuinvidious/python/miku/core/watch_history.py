# Copyright (c) 2023-2026 MikuInvidious Team
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Shared NAS-persisted local watch history (/app/data/watch_history.json)."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

_HISTORY_FILE = Path("/app/data/watch_history.json")
_MAX_ITEMS = 80
_lock = threading.Lock()


def _read_items_locked() -> list[dict]:
    if not _HISTORY_FILE.exists():
        return []
    try:
        data = json.loads(_HISTORY_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _write_items_locked(items: list[dict]) -> None:
    _HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = _HISTORY_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(items[:_MAX_ITEMS], ensure_ascii=False), encoding="utf-8")
    tmp.replace(_HISTORY_FILE)


def record_watch(bvid: str, vinfo: dict | None = None) -> None:
    if not bvid:
        return
    owner = (vinfo or {}).get("owner") or {}
    stat = (vinfo or {}).get("stat") or {}
    entry = {
        "bvid": bvid,
        "title": (vinfo or {}).get("title") or bvid,
        "pic": (vinfo or {}).get("pic") or "",
        "duration": (vinfo or {}).get("duration") or 0,
        "author": owner.get("name") or "",
        "author_id": owner.get("mid") or 0,
        "views": stat.get("view") or 0,
        "published": (vinfo or {}).get("pubdate") or 0,
        "watched_at": int(time.time()),
    }
    with _lock:
        items = [x for x in _read_items_locked() if isinstance(x, dict) and x.get("bvid") != bvid]
        items.insert(0, entry)
        _write_items_locked(items)


def list_watch_history() -> list[dict]:
    with _lock:
        return _read_items_locked()


def clear_watch_history() -> None:
    with _lock:
        _write_items_locked([])
