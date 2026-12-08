"""Persist and render per-account recommendation batches (aligned with MikuInvidious)."""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
from typing import Any

from bandit import write_bandit_slate
from db import _get_conn, _lock
from feedback import build_feedback_sets
from filters import filter_videos
from ranker import get_home_recommendations
from store import fetch_feedback_rows, get_pinned_creators, get_pref, normalize_user
from taxonomy import resolve_domain
from topic_focus import BLOCK_HOME_GAME_PREF, allows_home_partition


def _state(conn: sqlite3.Connection, user_id: str) -> tuple[int, str | None, str | None]:
    row = conn.execute(
        "SELECT revision, current_id, previous_id FROM home_feed_state WHERE user_id = ?",
        (user_id,),
    ).fetchone()
    return (int(row[0]), row[1], row[2]) if row else (0, None, None)


def invalidate_home_feed_locked(conn: sqlite3.Connection, user_id: str) -> None:
    uid = normalize_user(user_id)
    conn.execute(
        """
        UPDATE home_feed_state SET revision = revision + 1, current_id = NULL, previous_id = NULL
        WHERE user_id = ?
        """,
        (uid,),
    )
    conn.execute("DELETE FROM home_feed_batches WHERE user_id = ?", (uid,))


def _operation_result(
    conn: sqlite3.Connection, user_id: str, operation_id: str, action: str, expected: int
) -> tuple[str, int] | None:
    row = conn.execute(
        """
        SELECT action, expected_revision, result_revision FROM home_feed_operations
        WHERE user_id = ? AND operation_id = ?
        """,
        (user_id, operation_id),
    ).fetchone()
    if row is None:
        return None
    if (row["action"], int(row["expected_revision"])) != (action, expected):
        return "conflict", _state(conn, user_id)[0]
    return "ok", int(row["result_revision"])


def change_home_feed(
    user_id: str, action: str, operation_id: str, expected: int, *, limit: int = 36
) -> tuple[str, int]:
    uid = normalize_user(user_id)
    with _lock:
        conn = _get_conn()
        result = _operation_result(conn, uid, operation_id, action, expected)
        if result:
            return result
        revision, current, _ = _state(conn, uid)
        if revision != expected or (action == "initialize" and current is not None):
            return "stale", revision
        row = conn.execute(
            "SELECT payload_json FROM home_feed_batches WHERE user_id = ? AND batch_id = ?",
            (uid, current),
        ).fetchone()
        previous_head = json.loads(row["payload_json"])["cards"][:2] if row else []

    pending: dict[str, Any] = {}
    cards: list[dict[str, Any]] = []
    meta: dict[str, Any] = {}
    if action != "restore":
        def capture_slate(**slate: Any) -> dict[str, int]:
            pending.update(slate)
            return {}

        cards, meta = get_home_recommendations(
            uid,
            limit=limit,
            persist_slate=capture_slate,
            previous_head=previous_head,
        )

    with _lock:
        conn = _get_conn()
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            result = _operation_result(conn, uid, operation_id, action, expected)
            if result:
                return result

            revision, current, previous = _state(conn, uid)
            if revision != expected or (action == "initialize" and current is not None):
                return "stale", revision

            if action == "restore":
                if previous is None:
                    return "empty", revision
                current, previous = previous, None
            else:
                if not cards and current is not None:
                    payload = conn.execute(
                        "SELECT payload_json FROM home_feed_batches WHERE user_id = ? AND batch_id = ?",
                        (uid, current),
                    ).fetchone()
                    if payload and not json.loads(payload["payload_json"])["cards"]:
                        return "empty_pool", revision
                if action == "initialize" and not cards:
                    return "empty_pool", revision
                conn.executemany(
                    "INSERT OR IGNORE INTO home_feed_delivered (user_id, video_id) VALUES (?, ?)",
                    [(uid, card["videoId"]) for card in cards],
                )
                batch_id = pending.get("slate_id") or uuid.uuid4().hex
                event_ids = write_bandit_slate(conn, **pending) if pending else {}
                for card in cards:
                    card["recoEventId"] = event_ids.get(card["videoId"], 0)
                conn.execute(
                    "INSERT INTO home_feed_batches VALUES (?, ?, ?)",
                    (uid, batch_id, json.dumps({"cards": cards, "meta": meta}, ensure_ascii=False)),
                )
                current, previous = batch_id, current

            revision += 1
            conn.execute(
                """
                INSERT INTO home_feed_state (user_id, revision, current_id, previous_id)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET revision = excluded.revision,
                    current_id = excluded.current_id, previous_id = excluded.previous_id
                """,
                (uid, revision, current, previous),
            )
            conn.execute(
                "INSERT INTO home_feed_operations VALUES (?, ?, ?, ?, ?)",
                (uid, operation_id, action, expected, revision),
            )
            conn.execute(
                """
                DELETE FROM home_feed_batches WHERE user_id = ? AND batch_id != ? AND batch_id IS NOT ?
                """,
                (uid, current, previous),
            )
            conn.execute(
                "DELETE FROM home_feed_operations WHERE user_id = ? AND result_revision < ?",
                (uid, revision - 128),
            )
            return "ok", revision


def read_home_feed(user_id: str, *, limit: int = 36) -> tuple[list[dict[str, Any]], dict[str, Any], bool, int]:
    uid = normalize_user(user_id)
    with _lock:
        conn = _get_conn()
        revision, current, _ = _state(conn, uid)

    if current is None:
        change_home_feed(uid, "initialize", f"initialize:{revision}", revision, limit=limit)

    with _lock:
        conn = _get_conn()
        revision, current, previous = _state(conn, uid)
        row = conn.execute(
            "SELECT payload_json FROM home_feed_batches WHERE user_id = ? AND batch_id = ?",
            (uid, current),
        ).fetchone()
        if row is None:
            return [], {}, False, revision

        payload = json.loads(row["payload_json"])
        cards = payload["cards"]
        now = int(time.time())
        feedback = fetch_feedback_rows(uid)
        blocked = build_feedback_sets(feedback, now=now)
        blocked_topics = {
            str(fb_row["target_key"]).strip()
            for fb_row in feedback
            if fb_row["target_type"] in ("genre", "tname") and fb_row["action"] == "block"
        }
        if get_pref(uid, BLOCK_HOME_GAME_PREF) == "1":
            subscriptions = get_pinned_creators(uid) | {
                str(r["channel_id"])
                for r in conn.execute("SELECT channel_id FROM user_favourites WHERE user_id = ?", (uid,))
            }
            cards = [
                card
                for card in cards
                if allows_home_partition(
                    card.get("recoDomain") or resolve_domain(card.get("genre"), card.get("title") or ""),
                    str(card.get("authorId") or ""),
                    int(card.get("published") or 0),
                    subscriptions,
                    now,
                )
            ]
        vids = [card["videoId"] for card in cards]
        if vids:
            marks = ",".join("?" for _ in vids)
            blocked["vids"].update(
                r["video_id"]
                for r in conn.execute(
                    f"SELECT video_id FROM watch_events WHERE user_id = ? AND video_id IN ({marks})",
                    (uid, *vids),
                )
            )
        if current:
            reduced = {
                r["video_id"]
                for r in conn.execute(
                    """
                    SELECT e.video_id FROM bandit_events e
                    JOIN home_feedback_events h USING (user_id, event_id)
                    JOIN feedback f ON f.user_id = h.user_id AND f.id = h.feedback_id
                    WHERE e.user_id = ? AND e.slate_id = ? AND f.action = 'reduce'
                        AND (f.expires_at IS NULL OR f.expires_at > ?)
                    """,
                    (uid, current, now),
                )
            }
        else:
            reduced = set()

    visible_cards = [
        card
        for card in cards
        if card["videoId"] not in blocked["vids"]
        and card["videoId"] not in reduced
        and card.get("authorId") not in blocked["authors"]
        and card.get("genre") not in blocked_topics
        and card.get("recoZone") not in blocked_topics
    ]
    return filter_videos(uid, visible_cards), payload["meta"], previous is not None, revision
