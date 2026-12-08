"""Shared bounded runtime caches for the recommendation HTTP service."""
from __future__ import annotations

import threading
import time
from collections import OrderedDict
from typing import Any


class TTLCache:
    """Thread-safe bounded LRU cache with per-entry TTL."""
    def __init__(self, max_items: int = 250, ttl_sec: float = 900.0) -> None:
        self._max = max_items
        self._ttl = ttl_sec
        self._lock = threading.Lock()
        self._data: OrderedDict[str, tuple[float, Any]] = OrderedDict()

    def get(self, key: str) -> Any | None:
        now = time.monotonic()
        with self._lock:
            entry = self._data.get(key)
            if entry is None:
                return None
            ts, value = entry
            if now - ts > self._ttl:
                self._data.pop(key, None)
                return None
            self._data.move_to_end(key)
            return value

    def set(self, key: str, value: Any) -> None:
        with self._lock:
            self._data[key] = (time.monotonic(), value)
            self._data.move_to_end(key)
            while len(self._data) > self._max:
                self._data.popitem(last=False)


video_cache = TTLCache(250, 1500.0)
comments_cache = TTLCache(250, 1200.0)
search_cache = TTLCache(250, 900.0)
