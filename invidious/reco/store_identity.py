"""Stable user identifier normalization shared by storage modules."""

from __future__ import annotations

GLOBAL_USER = "__global__"

def normalize_user(user_id: str | None) -> str:
    value = (user_id or "").strip()
    return value or GLOBAL_USER
