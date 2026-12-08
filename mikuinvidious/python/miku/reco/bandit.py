"""Bandit slate, impression, and training-event persistence."""

from __future__ import annotations

import json
import sqlite3
import time
from typing import Any

from .db import WATCH_TIME_START_SEC, _get_conn, _lock, watch_interest_weight


def log_bandit_slate(
    *,
    user_id: int,
    slate_id: str,
    shared_features: dict[str, Any],
    candidates_features: list[dict[str, Any]],
    selected_records: list[dict[str, Any]],
    summary: dict[str, Any] | None = None,
) -> dict[str, int]:
    """Persist a generated batch and return its card event IDs."""
    with _lock:
        conn = _get_conn()
        with conn:
            return write_bandit_slate(
                conn,
                user_id=user_id,
                slate_id=slate_id,
                shared_features=shared_features,
                candidates_features=candidates_features,
                selected_records=selected_records,
                summary=summary,
            )


def write_bandit_slate(
    conn: sqlite3.Connection,
    *,
    user_id: int,
    slate_id: str,
    shared_features: dict[str, Any],
    candidates_features: list[dict[str, Any]],
    selected_records: list[dict[str, Any]],
    summary: dict[str, Any] | None = None,
) -> dict[str, int]:
    if not selected_records:
        return {}
    uid = int(user_id or 1)
    now = int(time.time())
    shared_json = json.dumps({**shared_features, "_slate_summary": summary or {}}, ensure_ascii=False, separators=(",", ":"))
    cands_json = json.dumps(candidates_features, ensure_ascii=False, separators=(",", ":"))
    event_map: dict[str, int] = {}
    conn.execute(
        """
        INSERT OR REPLACE INTO bandit_slates (slate_id, user_id, shared_json, candidates_json, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (slate_id, uid, shared_json, cands_json, now),
    )
    for rec in selected_records:
        cur = conn.execute(
            """
            INSERT INTO bandit_events (
                user_id, slate_id, bvid, domain, tname, views, pubdate,
                slate_idx, action_json, chosen_prob, slate_pos, served_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                uid,
                slate_id,
                rec["bvid"],
                rec["domain"],
                rec.get("tname") or "",
                int(rec.get("views") or 0),
                int(rec.get("pubdate") or 0),
                int(rec["slate_idx"]),
                json.dumps({**rec["features"], "_interested": rec.get("interested", False), "_eligible": rec.get("eligible_indices", [])}, ensure_ascii=False, separators=(",", ":")),
                float(rec["chosen_prob"]),
                int(rec["slate_pos"]),
                now,
            ),
        )
        event_map[rec["bvid"]] = int(cur.lastrowid)
    return event_map


def mark_bandit_visible(*, user_id: int, event_ids: list[int]) -> int:
    """Mark homepage cards as genuinely visible in viewport and update impressions cooldown."""
    from .store import _update_arm_locked

    clean_ids = [int(eid) for eid in event_ids if int(eid or 0) > 0]
    if not clean_ids:
        return 0
    uid = int(user_id or 1)
    now = int(time.time())
    updated = 0
    with _lock:
        conn = _get_conn()
        placeholders = ",".join("?" for _ in clean_ids)
        rows = conn.execute(
            f"""
            SELECT event_id, bvid, domain, tname, visible_at
            FROM bandit_events
            WHERE user_id = ? AND event_id IN ({placeholders})
            """,
            [uid, *clean_ids],
        ).fetchall()
        for r in rows:
            if r["visible_at"] is None:
                conn.execute(
                    "UPDATE bandit_events SET visible_at = ? WHERE event_id = ? AND user_id = ?",
                    (now, int(r["event_id"]), uid),
                )
                conn.execute(
                    """
                    INSERT INTO impressions (user_id, bvid, first_shown_at, last_shown_at, shown_count, clicked, last_reason)
                    VALUES (?, ?, ?, ?, 1, 0, ?)
                    ON CONFLICT(user_id, bvid) DO UPDATE SET
                        last_shown_at = excluded.last_shown_at,
                        shown_count = impressions.shown_count + 1,
                        last_reason = excluded.last_reason
                    """,
                    (uid, r["bvid"], now, now, r["domain"] or ""),
                )
                _update_arm_locked(conn, uid, r["tname"] or r["domain"], pos=0.0, neg=0.06, now=now)
                updated += 1
        conn.commit()
    return updated


def record_bandit_feedback(
    *,
    user_id: int,
    bvid: str = "",
    action: str,
    event_id: int | None = None,
) -> bool:
    """Attach explicit negative or favorite feedback to the matching bandit_events row."""
    uid = int(user_id or 1)
    now = int(time.time())
    with _lock:
        conn = _get_conn()
        if event_id and int(event_id) > 0:
            cur = conn.execute(
                """
                UPDATE bandit_events
                SET feedback_action = ?, visible_at = COALESCE(visible_at, ?)
                WHERE event_id = ? AND user_id = ?
                """,
                (action, now, int(event_id), uid),
            )
            conn.commit()
            return cur.rowcount > 0
        if bvid:
            cur = conn.execute(
                """
                UPDATE bandit_events
                SET feedback_action = ?, visible_at = COALESCE(visible_at, ?)
                WHERE event_id = (
                    SELECT event_id FROM bandit_events
                    WHERE user_id = ? AND bvid = ? AND served_at >= ?
                    ORDER BY served_at DESC LIMIT 1
                )
                """,
                (action, now, uid, bvid, now - 7 * 86400),
            )
            conn.commit()
            return cur.rowcount > 0
    return False


def read_ready_bandit_training_batch(
    *,
    user_id: int,
    settle_sec: int = 600,
    limit: int = 128,
) -> list[dict[str, Any]]:
    """Read settled feedback, leaving acknowledgement to the training caller."""
    uid = int(user_id or 1)
    now = int(time.time())
    settle_cutoff = now - max(0, int(settle_sec))

    with _lock:
        conn = _get_conn()
        rows = conn.execute(
            """
            SELECT e.event_id, e.slate_idx, e.chosen_prob, e.action_json,
                   e.visible_at, e.clicked_at, e.max_progress,
                   MIN(e.dwell_sec, COALESCE(NULLIF(v.duration, 0), e.dwell_sec)) AS played_sec,
                   e.feedback_action, e.served_at,
                   s.shared_json, s.candidates_json
            FROM bandit_events e
            JOIN bandit_slates s ON s.slate_id = e.slate_id
            LEFT JOIN videos v ON v.bvid = e.bvid
            WHERE e.user_id = ? AND e.trained_at IS NULL
              AND e.served_at <= ?
              AND json_extract(s.shared_json, '$.interest_policy') = 'creator_topic_v2'
              AND (
                  e.feedback_action != ''
                  OR e.max_progress > 0.5
                  OR MIN(e.dwell_sec, COALESCE(NULLIF(v.duration, 0), e.dwell_sec)) > ?
                  OR (e.visible_at IS NOT NULL AND e.clicked_at IS NULL AND e.visible_at <= ?)
              )
            ORDER BY e.event_id ASC
            LIMIT ?
            """,
            (uid, settle_cutoff, WATCH_TIME_START_SEC, settle_cutoff, int(limit)),
        ).fetchall()

        ready: list[dict[str, Any]] = []
        for r in rows:
            if len(ready) >= limit:
                break
            fb = r["feedback_action"] or ""
            prog = float(r["max_progress"] or 0.0)
            weight = watch_interest_weight(prog, int(r["played_sec"] or 0))
            visible_at = r["visible_at"]
            clicked_at = r["clicked_at"]

            cost: float | None = None
            if fb in ("dislike", "reduce", "block"):
                cost = 1.0
            elif fb == "fav":
                cost = -1.0
            elif weight:
                cost = -weight
            elif visible_at is not None and clicked_at is None and fb == "" and int(visible_at) <= settle_cutoff:
                cost = 0.05

            if cost is None:
                continue

            try:
                shared_feats = json.loads(r["shared_json"])
                if not shared_feats.pop("_slate_summary", None):
                    continue
                all_features = json.loads(r["candidates_json"])
                eligible = json.loads(r["action_json"])["_eligible"]
                chosen = eligible.index(int(r["slate_idx"]))
                cands_feats = [all_features[idx] for idx in eligible]
            except Exception:
                continue

            ready.append({
                "event_id": int(r["event_id"]),
                "shared_features": shared_feats,
                "candidates_features": cands_feats,
                "chosen_idx": chosen,
                "cost": cost,
                "probability": float(r["chosen_prob"]),
            })
        return ready


def mark_bandit_training_success(*, user_id: int, events: list[dict[str, Any]]) -> None:
    with _lock:
        conn = _get_conn()
        conn.executemany(
            "UPDATE bandit_events SET cost = ?, trained_at = ? WHERE user_id = ? AND event_id = ? AND trained_at IS NULL",
            [(event["cost"], int(time.time()), user_id, event["event_id"]) for event in events],
        )
        conn.commit()
