"""Bandit slate, impression, and training-event persistence (aligned with MikuInvidious)."""

from __future__ import annotations

import json
import sqlite3
import time
from typing import Any

from db import WATCH_TIME_START_SEC, _get_conn, _lock, watch_interest_weight
from store_identity import normalize_user


def log_bandit_slate(
    *,
    user_id: str,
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
    user_id: str,
    slate_id: str,
    shared_features: dict[str, Any],
    candidates_features: list[dict[str, Any]],
    selected_records: list[dict[str, Any]],
    summary: dict[str, Any] | None = None,
) -> dict[str, int]:
    if not selected_records:
        return {}
    uid = normalize_user(user_id)
    now = int(time.time())
    shared_json = json.dumps(
        {**shared_features, "_slate_summary": summary or {}},
        ensure_ascii=False,
        separators=(",", ":"),
    )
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
                user_id, slate_id, video_id, domain, genre, views, published,
                slate_idx, action_json, chosen_prob, slate_pos, served_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                uid,
                slate_id,
                rec["video_id"],
                rec["domain"],
                rec.get("genre") or "",
                int(rec.get("views") or 0),
                int(rec.get("published") or 0),
                int(rec["slate_idx"]),
                json.dumps(
                    {
                        **rec["features"],
                        "_interested": rec.get("interested", False),
                        "_eligible": rec.get("eligible_indices", [int(rec["slate_idx"])]),
                    },
                    ensure_ascii=False,
                    separators=(",", ":"),
                ),
                float(rec["chosen_prob"]),
                int(rec["slate_pos"]),
                now,
            ),
        )
        event_map[rec["video_id"]] = int(cur.lastrowid)
    return event_map


def mark_bandit_visible(*, user_id: str, event_ids: list[int]) -> int:
    from store import _update_arm_locked

    clean_ids = [int(eid) for eid in event_ids if int(eid or 0) > 0]
    if not clean_ids:
        return 0
    uid = normalize_user(user_id)
    now = int(time.time())
    updated = 0
    with _lock:
        conn = _get_conn()
        placeholders = ",".join("?" for _ in clean_ids)
        rows = conn.execute(
            f"""
            SELECT event_id, video_id, domain, genre, visible_at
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
                    INSERT INTO impressions (user_id, video_id, first_shown_at, last_shown_at, shown_count, clicked, last_reason)
                    VALUES (?, ?, ?, ?, 1, 0, ?)
                    ON CONFLICT(user_id, video_id) DO UPDATE SET
                        last_shown_at = excluded.last_shown_at,
                        shown_count = impressions.shown_count + 1,
                        last_reason = excluded.last_reason
                    """,
                    (uid, r["video_id"], now, now, r["domain"] or ""),
                )
                _update_arm_locked(conn, uid, r["genre"] or r["domain"], pos=0.0, neg=0.06, now=now)
                updated += 1
        conn.commit()
    return updated


def record_bandit_feedback(
    *,
    user_id: str,
    video_id: str = "",
    action: str,
    event_id: int | None = None,
) -> bool:
    uid = normalize_user(user_id)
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
        if video_id:
            cur = conn.execute(
                """
                UPDATE bandit_events
                SET feedback_action = ?, visible_at = COALESCE(visible_at, ?)
                WHERE event_id = (
                    SELECT event_id FROM bandit_events
                    WHERE user_id = ? AND video_id = ? AND served_at >= ?
                    ORDER BY served_at DESC LIMIT 1
                )
                """,
                (action, now, uid, video_id, now - 7 * 86400),
            )
            conn.commit()
            return cur.rowcount > 0
    return False


def read_ready_bandit_training_batch(
    *,
    user_id: str,
    settle_sec: int = 600,
    limit: int = 128,
) -> list[dict[str, Any]]:
    """Read settled feedback, leaving acknowledgement to the training caller."""
    uid = normalize_user(user_id)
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
            LEFT JOIN videos v ON v.video_id = e.video_id
            WHERE e.user_id = ? AND e.trained_at IS NULL
              AND e.served_at <= ?
              AND json_extract(s.shared_json, '$.interest_policy') IN ('uac_mmr_v1', 'yt_two_track_cluster_v1')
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
                shared_feats.pop("_slate_summary", None)
                all_features = json.loads(r["candidates_json"])
                action_meta = json.loads(r["action_json"])
                slate_idx = int(r["slate_idx"])
                eligible = action_meta.get("_eligible")
                if isinstance(eligible, list) and slate_idx in eligible:
                    chosen = eligible.index(slate_idx)
                    cands_feats = [all_features[idx] for idx in eligible]
                else:
                    chosen = slate_idx
                    cands_feats = all_features
            except Exception:
                continue

            ready.append(
                {
                    "event_id": int(r["event_id"]),
                    "shared_features": shared_feats,
                    "candidates_features": cands_feats,
                    "chosen_idx": chosen,
                    "cost": float(cost),
                    "probability": float(r["chosen_prob"]),
                }
            )
        return ready


def mark_bandit_training_success(*, user_id: str, events: list[dict[str, Any]]) -> None:
    uid = normalize_user(user_id)
    now = int(time.time())
    with _lock:
        conn = _get_conn()
        conn.executemany(
            "UPDATE bandit_events SET cost = ?, trained_at = ? WHERE user_id = ? AND event_id = ? AND trained_at IS NULL",
            [(event["cost"], now, uid, event["event_id"]) for event in events],
        )
        conn.commit()
