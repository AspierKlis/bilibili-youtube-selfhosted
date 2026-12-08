# Copyright (c) 2023-2026 MikuInvidious Team
# SPDX-License-Identifier: AGPL-3.0-or-later
"""NAS-persisted set of previously recommended homepage BVids (/app/data/seen_rcmd.json)."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterable
from pathlib import Path

_SEEN_FILE = Path("/app/data/seen_rcmd.json")
_lock = threading.Lock()
_loaded = False
_seen_order: list[str] = []
_seen_set: set[str] = set()


def _ensure_loaded_locked() -> None:
    global _loaded, _seen_order, _seen_set
    if _loaded:
        return
    _loaded = True
    if not _SEEN_FILE.exists():
        return
    try:
        data = json.loads(_SEEN_FILE.read_text(encoding="utf-8"))
        if isinstance(data, list):
            _seen_order = [x for x in data if isinstance(x, str) and x]
            _seen_set = set(_seen_order)
    except Exception:
        _seen_order = []
        _seen_set = set()


def _write_locked() -> None:
    _SEEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = _SEEN_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(_seen_order, ensure_ascii=False), encoding="utf-8")
    tmp.replace(_SEEN_FILE)


def get_seen_bvids() -> set[str]:
    """Return a snapshot set of all previously recommended BVids."""
    with _lock:
        _ensure_loaded_locked()
        return set(_seen_set)


def record_seen_bvids(bvids: Iterable[str]) -> None:
    """Persist newly recommended BVids so they are excluded from future refreshes."""
    with _lock:
        _ensure_loaded_locked()
        changed = False
        for bv in bvids:
            if isinstance(bv, str) and bv and bv not in _seen_set:
                _seen_order.append(bv)
                _seen_set.add(bv)
                changed = True
        if not changed:
            return
        try:
            _write_locked()
        except Exception:
            pass
