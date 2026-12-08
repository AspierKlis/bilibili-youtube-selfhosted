"""Application services for recommendation HTTP handlers."""

from __future__ import annotations

from .db import _get_conn, _lock
from .store import write_feedback
from .training import train_ready_events


def apply_feedback(
    *,
    user_id: int,
    target_type: str,
    target_key: str,
    action: str,
    target_label: str = "",
    ttl_days: int | None = None,
    bvid: str = "",
    event_id: int | None = None,
) -> int:
    with _lock:
        conn = _get_conn()
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            feedback_id = write_feedback(
                conn, user_id=user_id, target_type=target_type, target_key=target_key,
                action=action, target_label=target_label, ttl_days=ttl_days,
            )
            card_id = bvid or (target_key if target_type == "video" else "")
            if card_id and event_id:
                cur = conn.execute(
                    """
                    UPDATE bandit_events SET feedback_action = ?
                    WHERE user_id = ? AND event_id = ? AND bvid = ?
                    """,
                    (action, user_id, event_id, card_id),
                )
                if cur.rowcount:
                    conn.execute(
                        "INSERT OR IGNORE INTO home_feedback_events VALUES (?, ?, ?)",
                        (user_id, feedback_id, event_id),
                    )
    train_ready_events(user_id=user_id, limit=16)
    return feedback_id
