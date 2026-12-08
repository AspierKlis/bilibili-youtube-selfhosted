"""Homepage topic preferences."""

from __future__ import annotations

from .db import CREATOR_FRESH_SEC

BLOCK_HOME_GAME_PREF = "block_home_game"
TOPIC_FOCUS_PREF = "topic_focus"
PERSONAL_TOPIC_FOCUS = "personal"


def personal_focus_enabled(value: str) -> bool:
    return value in (PERSONAL_TOPIC_FOCUS, "minecraft")


def allows_home_partition(domain: str, author_id: int, published: int, subscriptions: set[int], now: int) -> bool:
    return domain != "game" or (
        author_id in subscriptions and now - CREATOR_FRESH_SEC <= published <= now + 600
    )
