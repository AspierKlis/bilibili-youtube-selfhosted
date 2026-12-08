"""Persist and render per-account recommendation batches."""

from __future__ import annotations

import json
import sqlite3
import time
import uuid

from miku.core.keyword_filter import filter_videos

from .bandit import write_bandit_slate
from .db import _get_conn, _lock
from .feedback import build_feedback_sets
from .ranker import get_home_recommendations
from .store import fetch_feedback_rows, get_pinned_creators, get_pref
from .taxonomy import resolve_domain
from .topic_focus import BLOCK_HOME_GAME_PREF, allows_home_partition


def _state(conn, user_id):
    row = conn.execute(
        "SELECT revision, current_id, previous_id FROM home_feed_state WHERE user_id = ?",
        (user_id,),
    ).fetchone()
    return tuple(row) if row else (0, None, None)


def invalidate_home_feed_locked(conn: sqlite3.Connection, user_id: int) -> None:
    conn.execute(
        """
        UPDATE home_feed_state SET revision = revision + 1, current_id = NULL, previous_id = NULL
        WHERE user_id = ?
        """,
        (user_id,),
    )
    conn.execute("DELETE FROM home_feed_batches WHERE user_id = ?", (user_id,))


def _operation_result(conn, user_id, operation_id, action, expected):
    row = conn.execute(
        """
        SELECT action, expected_revision, result_revision FROM home_feed_operations
        WHERE user_id = ? AND operation_id = ?
        """,
        (user_id, operation_id),
    ).fetchone()
    if row is None:
        return None
    if (row["action"], row["expected_revision"]) != (action, expected):
        return "conflict", _state(conn, user_id)[0]
    return "ok", row["result_revision"]


def change_home_feed(user_id: int, action: str, operation_id: str, expected: int) -> tuple[str, int]:
    with _lock:
        conn = _get_conn()
        result = _operation_result(conn, user_id, operation_id, action, expected)
        if result:
            return result
        revision, current, _ = _state(conn, user_id)
        if revision != expected or (action == "initialize" and current is not None):
            return "stale", revision
        row = conn.execute(
            "SELECT payload_json FROM home_feed_batches WHERE user_id = ? AND batch_id = ?",
            (user_id, current),
        ).fetchone()
        previous_head = json.loads(row["payload_json"])["cards"][:2] if row else []

    pending = {}
    if action != "restore":
        def capture_slate(**slate):
            pending.update(slate)
            return {}

        cards, meta = get_home_recommendations(
            28, user_id=user_id, persist_slate=capture_slate, previous_head=previous_head,
        )

    with _lock:
        conn = _get_conn()
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            result = _operation_result(conn, user_id, operation_id, action, expected)
            if result:
                return result

            revision, current, previous = _state(conn, user_id)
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
                        (user_id, current),
                    ).fetchone()
                    if payload and not json.loads(payload["payload_json"])["cards"]:
                        return "empty_pool", revision
                conn.executemany(
                    "INSERT INTO home_feed_delivered (user_id, bvid) VALUES (?, ?)",
                    [(user_id, card["bvid"]) for card in cards],
                )
                batch_id = pending.get("slate_id") or uuid.uuid4().hex
                event_ids = write_bandit_slate(conn, **pending) if pending else {}
                for card in cards:
                    card["reco_event_id"] = event_ids.get(card["bvid"], 0)
                conn.execute(
                    "INSERT INTO home_feed_batches VALUES (?, ?, ?)",
                    (user_id, batch_id, json.dumps({"cards": cards, "meta": meta}, ensure_ascii=False)),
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
                (user_id, revision, current, previous),
            )
            conn.execute(
                "INSERT INTO home_feed_operations VALUES (?, ?, ?, ?, ?)",
                (user_id, operation_id, action, expected, revision),
            )
            conn.execute(
                """
                DELETE FROM home_feed_batches WHERE user_id = ? AND batch_id != ? AND batch_id IS NOT ?
                """,
                (user_id, current, previous),
            )
            conn.execute(
                "DELETE FROM home_feed_operations WHERE user_id = ? AND result_revision < ?",
                (user_id, revision - 128),
            )
            return "ok", revision


def read_home_feed(user_id: int) -> tuple[list[dict], dict, bool, int]:
    with _lock:
        conn = _get_conn()
        revision, current, _ = _state(conn, user_id)

    if current is None:
        change_home_feed(user_id, "initialize", f"initialize:{revision}", revision)

    with _lock:
        conn = _get_conn()
        revision, current, previous = _state(conn, user_id)
        row = conn.execute(
            "SELECT payload_json FROM home_feed_batches WHERE user_id = ? AND batch_id = ?",
            (user_id, current),
        ).fetchone()
        if row is None:
            return [], {}, False, revision

        payload = json.loads(row["payload_json"])
        cards = payload["cards"]
        now = int(time.time())
        feedback = fetch_feedback_rows(user_id=user_id)
        blocked = build_feedback_sets(feedback, now=now)
        blocked_topics = {
            str(row["target_key"]).strip()
            for row in feedback
            if row["target_type"] == "tname" and row["action"] == "block"
        }
        if get_pref(BLOCK_HOME_GAME_PREF, user_id=user_id) == "1":
            subscriptions = get_pinned_creators(user_id=user_id) | {
                row["mid"]
                for row in conn.execute("SELECT mid FROM user_followings WHERE user_id = ?", (user_id,))
            }
            cards = [
                card for card in cards if allows_home_partition(
                    card.get("reco_domain") or resolve_domain(None, card.get("tname")),
                    int(card.get("author_id") or 0),
                    int(card.get("published") or 0),
                    subscriptions,
                    now,
                )
            ]
        bvids = [card["bvid"] for card in cards]
        if bvids:
            marks = ",".join("?" for _ in bvids)
            blocked["bvids"].update(
                row["bvid"] for row in conn.execute(
                    f"SELECT bvid FROM watch_events WHERE user_id = ? AND bvid IN ({marks})",
                    (user_id, *bvids),
                )
            )
        if current:
            reduced = {
                row["bvid"] for row in conn.execute(
                    """
                    SELECT e.bvid FROM bandit_events e
                    JOIN home_feedback_events h USING (user_id, event_id)
                    JOIN feedback f ON f.user_id = h.user_id AND f.id = h.feedback_id
                    WHERE e.user_id = ? AND e.slate_id = ? AND f.action = 'reduce'
                        AND (f.expires_at IS NULL OR f.expires_at > ?)
                    """,
                    (user_id, current, now),
                )
            }
        else:
            reduced = set()

    visible_cards = [
        card for card in cards if card["bvid"] not in blocked["bvids"]
        and card["bvid"] not in reduced
        and card.get("author_id") not in blocked["authors"]
        and card.get("tname") not in blocked_topics
    ]
    return filter_videos(visible_cards, user_id=user_id), payload["meta"], previous is not None, revision
