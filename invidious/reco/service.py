"""Application services for recommendation HTTP handlers."""

from __future__ import annotations

import time

from db import _get_conn, _lock
from store import normalize_user, write_feedback
from training import train_ready_events


def apply_feedback(
    *,
    user_id: str,
    target_type: str,
    target_key: str,
    action: str,
    target_label: str = "",
    ttl_days: int | None = None,
    video_id: str = "",
    event_id: int | None = None,
) -> int:
    uid = normalize_user(user_id)
    now = int(time.time())
    with _lock:
        conn = _get_conn()
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            feedback_id = write_feedback(
                conn,
                user_id=uid,
                target_type=target_type,
                target_key=target_key,
                action=action,
                target_label=target_label,
                ttl_days=ttl_days,
            )
            card_id = video_id or (target_key if target_type == "video" else "")
            if card_id and event_id and int(event_id) > 0:
                cur = conn.execute(
                    """
                    UPDATE bandit_events
                    SET feedback_action = ?, visible_at = COALESCE(visible_at, ?)
                    WHERE user_id = ? AND event_id = ? AND video_id = ?
                    """,
                    (action, now, uid, int(event_id), card_id),
                )
                if cur.rowcount:
                    conn.execute(
                        "INSERT OR IGNORE INTO home_feedback_events VALUES (?, ?, ?)",
                        (uid, feedback_id, int(event_id)),
                    )
            elif card_id:
                conn.execute(
                    """
                    UPDATE bandit_events
                    SET feedback_action = ?, visible_at = COALESCE(visible_at, ?)
                    WHERE event_id = (
                        SELECT event_id FROM bandit_events
                        WHERE user_id = ? AND video_id = ? AND served_at >= ?
                        ORDER BY served_at DESC LIMIT 1
                    )
                    """,
                    (action, now, uid, card_id, now - 7 * 86400),
                )
    train_ready_events(user_id=uid, limit=16)
    return feedback_id
