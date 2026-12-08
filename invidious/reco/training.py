"""Settle recommendation feedback and acknowledge it after model persistence."""

from __future__ import annotations

import threading

from store import mark_bandit_training_success, read_ready_bandit_training_batch
from vw_client import learn_batch

_train_lock = threading.Lock()


def train_ready_events(*, user_id: str, limit: int = 16) -> int:
    if not _train_lock.acquire(blocking=False):
        return 0
    try:
        examples = read_ready_bandit_training_batch(user_id=user_id, settle_sec=600, limit=limit)
        if not examples:
            return 0
        result = learn_batch(user_id=user_id, examples=examples)
        accepted = set((result or {}).get("accepted_event_ids", []))
        saved = [example for example in examples if example["event_id"] in accepted]
        if saved:
            mark_bandit_training_success(user_id=user_id, events=saved)
        return len(saved)
    finally:
        _train_lock.release()
