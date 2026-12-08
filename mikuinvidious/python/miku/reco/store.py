# Copyright (c) 2023-2026 MikuInvidious Team
# SPDX-License-Identifier: AGPL-3.0-or-later
"""SQLite WAL store for NAS-local recommendation engine (/app/data/recsys.db)."""

from __future__ import annotations

import hmac
import json
import math
import os
import re
import sqlite3
import threading
import time
from array import array
from pathlib import Path
from typing import Any

from werkzeug.security import check_password_hash, generate_password_hash

from .db import (
    CREATOR_FRESH_SEC,
    MIN_VIEWS_FLOOR,
    TOPIC_MIN_WATCH_WEIGHT,
    _LEGACY_SEEN_RCMD,
    _LEGACY_WATCH_HISTORY,
    _conn,
    _get_conn,
    _lock,
    _parse_duration,
    _purge_stale_candidates_locked,
    _upsert_video_locked,
    dot_vec,
    pack_vec,
    unpack_vec,
    upsert_candidates_batch,
    watch_interest_weight,
)
from .head_order import HEAD_HISTORY_PAGES, HEAD_SLOTS
from .topic_focus import BLOCK_HOME_GAME_PREF, TOPIC_FOCUS_PREF

_USERNAME_RE = re.compile(r"^[A-Za-z0-9_\u4e00-\u9fff-]{2,24}$")


def register_user(username: str, password: str, display_name: str = "") -> tuple[dict[str, Any] | None, str]:
    """Create a new isolated family account in SQLite."""
    uname = (username or "").strip()
    if not uname or len(uname) > 24 or any(ch.isspace() for ch in uname):
        return None, "请输入 1～24 位不含空格的用户名"
    if not password:
        return None, "请输入密码"
    dname = (display_name or uname).strip()[:24]
    now = int(time.time())
    pw_hash = generate_password_hash(password)
    with _lock:
        conn = _get_conn()
        existing = conn.execute("SELECT id FROM users WHERE username = ? COLLATE NOCASE", (uname,)).fetchone()
        if existing is not None:
            return None, "该用户名已被注册，请换一个"
        cur = conn.execute(
            """
            INSERT INTO users (username, display_name, password_hash, is_admin, created_at)
            VALUES (?, ?, ?, 0, ?)
            """,
            (uname, dname, pw_hash, now),
        )
        uid = int(cur.lastrowid)
        conn.commit()
        return {"id": uid, "username": uname, "display_name": dname, "is_admin": False}, ""


def authenticate_user(username: str, password: str) -> dict[str, Any] | None:
    """Authenticate by username+password, or legacy site password alone (-> user_id=1)."""
    uname = (username or "").strip()
    pw = password or ""
    if not pw:
        return None
    with _lock:
        conn = _get_conn()
        if uname:
            row = conn.execute(
                "SELECT id, username, display_name, password_hash, is_admin FROM users WHERE username = ? COLLATE NOCASE",
                (uname,),
            ).fetchone()
            if row is not None and check_password_hash(row["password_hash"], pw):
                return {
                    "id": int(row["id"]),
                    "username": str(row["username"]),
                    "display_name": str(row["display_name"] or row["username"]),
                    "is_admin": bool(row["is_admin"]),
                }
            return None

        # Password-only legacy login fallback -> owner account (id=1)
        site_pw = os.environ.get("SITE_ACCESS_PASSWORD", "")
        if site_pw and hmac.compare_digest(pw, site_pw):
            row = conn.execute(
                "SELECT id, username, display_name, is_admin FROM users WHERE id = 1"
            ).fetchone()
            if row is not None:
                return {
                    "id": int(row["id"]),
                    "username": str(row["username"]),
                    "display_name": str(row["display_name"] or row["username"]),
                    "is_admin": bool(row["is_admin"]),
                }
        return None


_USER_DATA_TABLES = (
    "candidate_pool",
    "fav_items",
    "fav_folders",
    "user_followings",
    "watch_events",
    "impressions",
    "feedback",
    "arm_stats",
    "user_prefs",
    "bandit_events",
    "bandit_slates",
    "home_feedback_events",
    "home_feed_operations",
    "home_feed_batches",
    "home_feed_delivered",
    "home_feed_state",
)


def change_password(user_id: int, old_password: str, new_password: str) -> tuple[bool, str]:
    """Verify the old password then set a new one for user_id."""
    if not new_password:
        return False, "请输入新密码"
    with _lock:
        conn = _get_conn()
        row = conn.execute("SELECT password_hash FROM users WHERE id = ?", (int(user_id),)).fetchone()
        if row is None:
            return False, "账号不存在"
        if not check_password_hash(row["password_hash"], old_password or ""):
            return False, "当前密码不正确"
        conn.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (generate_password_hash(new_password), int(user_id)),
        )
        conn.commit()
    return True, ""


def clear_user_data(user_id: int) -> None:
    """Wipe all personal data of user_id (history, impressions, feedback, prefs) but keep the account."""
    from .vw_client import reset_user_model

    uid = int(user_id)
    with _lock:
        conn = _get_conn()
        for tbl in _USER_DATA_TABLES:
            conn.execute(f"DELETE FROM {tbl} WHERE user_id = ?", (uid,))
        conn.commit()
    reset_user_model(uid)


def delete_user_account(user_id: int, password: str) -> tuple[bool, str]:
    """Delete the account and all its personal data after verifying the password. Owner (id=1) is protected."""
    from .vw_client import reset_user_model

    uid = int(user_id)
    if uid == 1:
        return False, "主账号不能注销，可使用「清除我的数据」"
    with _lock:
        conn = _get_conn()
        row = conn.execute("SELECT password_hash FROM users WHERE id = ?", (uid,)).fetchone()
        if row is None:
            return False, "账号不存在"
        if not check_password_hash(row["password_hash"], password or ""):
            return False, "密码不正确，未注销"
        for tbl in _USER_DATA_TABLES:
            conn.execute(f"DELETE FROM {tbl} WHERE user_id = ?", (uid,))
        conn.execute("DELETE FROM users WHERE id = ?", (uid,))
        conn.commit()
    reset_user_model(uid)
    return True, ""


def get_user_by_id(user_id: int) -> dict[str, Any] | None:
    with _lock:
        conn = _get_conn()
        row = conn.execute(
            "SELECT id, username, display_name, is_admin FROM users WHERE id = ?",
            (int(user_id),),
        ).fetchone()
        if row is None:
            return None
        return {
            "id": int(row["id"]),
            "username": str(row["username"]),
            "display_name": str(row["display_name"] or row["username"]),
            "is_admin": bool(row["is_admin"]),
        }


def record_watch_open(
    bvid: str,
    vinfo: dict[str, Any] | None,
    vtags: list[dict[str, Any]] | None = None,
    *,
    user_id: int = 1,
) -> None:
    """Record opening a video page for user_id."""
    if not bvid or not isinstance(vinfo, dict):
        return
    uid = int(user_id or 1)
    now = int(time.time())
    tag_names = [str(t.get("tag_name") or "").strip() for t in (vtags or []) if isinstance(t, dict)]
    payload = dict(vinfo)
    payload["bvid"] = bvid
    payload["tags"] = [t for t in tag_names if t]
    with _lock:
        conn = _get_conn()
        _upsert_video_locked(conn, payload, now)
        row = conn.execute(
            "SELECT watch_count, signal_weight FROM watch_events WHERE user_id = ? AND bvid = ?",
            (uid, bvid),
        ).fetchone()
        if row is None:
            conn.execute(
                """
                INSERT INTO watch_events
                (user_id, bvid, first_watched_at, last_watched_at, watch_count, dwell_sec, max_progress, signal_weight)
                VALUES (?, ?, ?, ?, 1, 0, 0.0, 0.0)
                """,
                (uid, bvid, now, now),
            )
        else:
            conn.execute(
                """
                UPDATE watch_events
                SET last_watched_at = ?, watch_count = watch_count + 1
                WHERE user_id = ? AND bvid = ?
                """,
                (now, uid, bvid),
            )
        conn.execute(
            "UPDATE impressions SET clicked = 1 WHERE user_id = ? AND bvid = ?",
            (uid, bvid),
        )
        conn.execute(
            """
            UPDATE bandit_events
            SET clicked_at = COALESCE(clicked_at, ?)
            WHERE event_id = (
                SELECT event_id FROM bandit_events
                WHERE user_id = ? AND bvid = ? AND served_at >= ?
                ORDER BY served_at DESC LIMIT 1
            )
            """,
            (now, uid, bvid, now - 86400),
        )
        conn.commit()


def update_watch_ping(bvid: str, played_sec: float, progress: float, *, current_sec: int = 0, completed: bool = False, page: int = 1, ep_completed: bool = False, episode_duration: int | None = None, user_id: int = 1) -> float | None:
    """Update real playback dwell seconds, per-page resume_sec, and signal weight for user_id."""
    if not bvid or not bvid.startswith("BV"):
        return None
    uid = int(user_id or 1)
    pg = max(1, int(page or 1))
    now = int(time.time())
    dwell = max(0, int(played_sec))
    prog = max(0.0, min(1.0, float(progress or 0.0)))
    cur_sec = max(0, int(current_sec or 0))
    page_resume_sec = 0 if (completed or ep_completed) else cur_sec
    with _lock:
        conn = _get_conn()
        duration_row = conn.execute("SELECT duration FROM videos WHERE bvid = ?", (bvid,)).fetchone()
        duration = int(duration_row["duration"] or 0) if duration_row else 0
        completion_time = now if completed and duration > 0 and prog >= 0.98 and dwell + 1 >= duration * 0.95 else 0
        progress_duration = min(duration, episode_duration) if duration and episode_duration else (episode_duration or duration)
        prog = min(prog, dwell / progress_duration) if progress_duration > 0 else 0.0
        if duration > 0:
            dwell = min(dwell, duration)
        weight = watch_interest_weight(prog, dwell)
        if weight or completion_time:
            conn.execute(
                """
                INSERT INTO watch_interest_days (user_id, bvid, day, played_at, weight, completed_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id, bvid, day) DO UPDATE SET
                    played_at = CASE WHEN excluded.weight >= weight THEN excluded.played_at ELSE played_at END,
                    weight = MAX(weight, excluded.weight),
                    completed_at = MAX(completed_at, excluded.completed_at)
                """,
                (uid, bvid, (now + 28800) // 86400, now, weight, completion_time),
            )
        row = conn.execute(
            "SELECT dwell_sec, max_progress, signal_weight FROM watch_events WHERE user_id = ? AND bvid = ?",
            (uid, bvid),
        ).fetchone()
        if row is None:
            conn.execute(
                """
                INSERT INTO watch_events
                (user_id, bvid, first_watched_at, last_watched_at, watch_count, dwell_sec, max_progress, signal_weight, resume_sec)
                VALUES (?, ?, ?, ?, 1, ?, ?, ?, ?)
                """,
                (uid, bvid, now, now, dwell, prog, weight, cur_sec),
            )
            prev_weight = 0.0
        else:
            prev_weight = float(row["signal_weight"] or 0.0)
            new_dwell = max(int(row["dwell_sec"] or 0), dwell)
            new_prog = max(float(row["max_progress"] or 0.0), prog)
            new_weight = max(prev_weight, weight)
            conn.execute(
                """
                UPDATE watch_events
                SET last_watched_at = ?, dwell_sec = ?, max_progress = ?, signal_weight = ?, resume_sec = ?
                WHERE user_id = ? AND bvid = ?
                """,
                (now, new_dwell, new_prog, new_weight, cur_sec, uid, bvid),
            )
            weight = new_weight

        if weight > prev_weight:
            vrow = conn.execute(
                "SELECT COALESCE(NULLIF(tname_v2, ''), tname) AS tname FROM videos WHERE bvid = ?",
                (bvid,),
            ).fetchone()
            if vrow and vrow["tname"]:
                _update_arm_locked(conn, uid, vrow["tname"], pos=weight - prev_weight, neg=0.0, now=now)
        conn.execute(
            """
            UPDATE bandit_events
            SET dwell_sec = MAX(dwell_sec, ?),
                max_progress = MAX(max_progress, ?)
            WHERE event_id = (
                SELECT event_id FROM bandit_events
                WHERE user_id = ? AND bvid = ? AND served_at >= ?
                ORDER BY served_at DESC LIMIT 1
            )
            """,
            (dwell, prog, uid, bvid, now - 86400),
        )
        conn.execute(
            """
            INSERT INTO watch_page_resume (user_id, bvid, page, resume_sec, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(user_id, bvid, page) DO UPDATE SET
                resume_sec = excluded.resume_sec,
                updated_at = excluded.updated_at
            """,
            (uid, bvid, pg, page_resume_sec, now),
        )
        conn.commit()
    return weight


def mark_video_watched(bvid: str, *, user_id: int = 1, event_id: int | None = None) -> bool:
    """Explicitly mark a recommended video as watched (full completion, positive interest, no longer recommended)."""
    clean_bvid = (bvid or "").strip()
    if not clean_bvid or not clean_bvid.startswith("BV"):
        return False
    uid = int(user_id or 1)
    now = int(time.time())
    with _lock:
        conn = _get_conn()
        vrow = conn.execute(
            "SELECT duration, COALESCE(NULLIF(tname_v2, ''), tname) AS tname FROM videos WHERE bvid = ?",
            (clean_bvid,),
        ).fetchone()
        duration = int(vrow["duration"] or 0) if vrow else 0
        tname = str(vrow["tname"] or "") if vrow else ""
        dwell = max(duration, 180)
        prog = 1.0
        weight = 1.0

        conn.execute(
            """
            INSERT INTO watch_events
            (user_id, bvid, first_watched_at, last_watched_at, watch_count, dwell_sec, max_progress, signal_weight, muted_from_recsys, resume_sec)
            VALUES (?, ?, ?, ?, 1, ?, ?, ?, 0, ?)
            ON CONFLICT(user_id, bvid) DO UPDATE SET
                last_watched_at = excluded.last_watched_at,
                watch_count = watch_events.watch_count + 1,
                dwell_sec = MAX(watch_events.dwell_sec, excluded.dwell_sec),
                max_progress = 1.0,
                signal_weight = MAX(watch_events.signal_weight, 1.0),
                muted_from_recsys = 0
            """,
            (uid, clean_bvid, now, now, dwell, prog, weight, duration),
        )
        conn.execute(
            """
            INSERT INTO watch_interest_days (user_id, bvid, day, played_at, weight, completed_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id, bvid, day) DO UPDATE SET
                played_at = excluded.played_at,
                weight = MAX(weight, 1.0),
                completed_at = MAX(completed_at, excluded.completed_at)
            """,
            (uid, clean_bvid, (now + 28800) // 86400, now, weight, now),
        )
        conn.execute(
            "UPDATE impressions SET clicked = 1 WHERE user_id = ? AND bvid = ?",
            (uid, clean_bvid),
        )
        if tname:
            _update_arm_locked(conn, uid, tname, pos=1.0, neg=0.0, now=now)
        if event_id and int(event_id) > 0:
            conn.execute(
                """
                UPDATE bandit_events
                SET clicked_at = COALESCE(clicked_at, ?),
                    visible_at = COALESCE(visible_at, ?),
                    dwell_sec = MAX(dwell_sec, ?),
                    max_progress = 1.0
                WHERE event_id = ? AND user_id = ?
                """,
                (now, now, dwell, int(event_id), uid),
            )
        else:
            conn.execute(
                """
                UPDATE bandit_events
                SET clicked_at = COALESCE(clicked_at, ?),
                    visible_at = COALESCE(visible_at, ?),
                    dwell_sec = MAX(dwell_sec, ?),
                    max_progress = 1.0
                WHERE event_id = (
                    SELECT event_id FROM bandit_events
                    WHERE user_id = ? AND bvid = ? AND served_at >= ?
                    ORDER BY served_at DESC LIMIT 1
                )
                """,
                (now, now, dwell, uid, clean_bvid, now - 7 * 86400),
            )
        conn.commit()
    return True


def _update_arm_locked(conn: sqlite3.Connection, user_id: int, arm_key: str, *, pos: float, neg: float, now: int) -> None:
    if not arm_key:
        return
    uid = int(user_id or 1)
    gamma = 0.96
    row = conn.execute(
        "SELECT alpha, beta FROM arm_stats WHERE user_id = ? AND arm_key = ?",
        (uid, arm_key),
    ).fetchone()
    if row is None:
        alpha = 1.5 + pos
        beta = 1.5 + neg
    else:
        alpha = max(0.5, float(row["alpha"]) * gamma + pos)
        beta = max(0.5, float(row["beta"]) * gamma + neg)
    conn.execute(
        """
        INSERT INTO arm_stats (user_id, arm_key, alpha, beta, updated_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(user_id, arm_key) DO UPDATE SET alpha = excluded.alpha, beta = excluded.beta, updated_at = excluded.updated_at
        """,
        (uid, arm_key, alpha, beta, now),
    )


def record_impressions(entries: list[tuple[str, str, str]], *, user_id: int = 1) -> None:
    """Record homepage impressions for user_id: list of (bvid, reason_label, tname)."""
    if not entries:
        return
    uid = int(user_id or 1)
    now = int(time.time())
    with _lock:
        conn = _get_conn()
        for bvid, reason, tname in entries:
            if not bvid:
                continue
            conn.execute(
                """
                INSERT INTO impressions (user_id, bvid, first_shown_at, last_shown_at, shown_count, clicked, last_reason)
                VALUES (?, ?, ?, ?, 1, 0, ?)
                ON CONFLICT(user_id, bvid) DO UPDATE SET
                    last_shown_at = excluded.last_shown_at,
                    shown_count = impressions.shown_count + 1,
                    last_reason = excluded.last_reason
                """,
                (uid, bvid, now, now, reason),
            )
            if tname:
                _update_arm_locked(conn, uid, tname, pos=0.0, neg=0.08, now=now)
        conn.commit()


def add_feedback(
    *,
    target_type: str,
    target_key: str,
    action: str,
    target_label: str = "",
    ttl_days: int | None = None,
    user_id: int = 1,
) -> int:
    with _lock:
        conn = _get_conn()
        with conn:
            return write_feedback(
                conn, user_id=user_id, target_type=target_type, target_key=target_key,
                action=action, target_label=target_label, ttl_days=ttl_days,
            )


def write_feedback(
    conn: sqlite3.Connection,
    *,
    target_type: str,
    target_key: str,
    action: str,
    target_label: str = "",
    ttl_days: int | None = None,
    user_id: int = 1,
) -> int:
    uid = int(user_id or 1)
    now = int(time.time())
    expires_at = (now + ttl_days * 86400) if ttl_days else None
    conn.execute(
        """
        INSERT INTO feedback (user_id, target_type, target_key, target_label, action, strength, created_at, expires_at)
        VALUES (?, ?, ?, ?, ?, 1.0, ?, ?)
        ON CONFLICT(user_id, target_type, target_key, action) DO UPDATE SET
            target_label = COALESCE(NULLIF(excluded.target_label, ''), feedback.target_label),
            created_at = excluded.created_at,
            expires_at = excluded.expires_at
        """,
        (uid, target_type, str(target_key), target_label, action, now, expires_at),
    )
    row = conn.execute(
        "SELECT id FROM feedback WHERE user_id = ? AND target_type = ? AND target_key = ? AND action = ?",
        (uid, target_type, str(target_key), action),
    ).fetchone()
    return int(row["id"]) if row else 0


def remove_feedback(feedback_id: int, *, user_id: int = 1) -> None:
    uid = int(user_id or 1)
    with _lock:
        conn = _get_conn()
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            affected = conn.execute(
                """
                SELECT event_id FROM home_feedback_events
                WHERE user_id = ? AND feedback_id = ?
                """,
                (uid, feedback_id),
            ).fetchall()
            conn.execute("DELETE FROM feedback WHERE id = ? AND user_id = ?", (feedback_id, uid))
            conn.execute(
                "DELETE FROM home_feedback_events WHERE user_id = ? AND feedback_id = ?",
                (uid, feedback_id),
            )
            for row in affected:
                event_id = row["event_id"]
                previous = conn.execute(
                    """
                    SELECT f.action FROM home_feedback_events h
                    JOIN feedback f ON f.id = h.feedback_id AND f.user_id = h.user_id
                    WHERE h.user_id = ? AND h.event_id = ?
                        AND (f.expires_at IS NULL OR f.expires_at > ?)
                    ORDER BY f.created_at DESC, f.id DESC LIMIT 1
                    """,
                    (uid, event_id, int(time.time())),
                ).fetchone()
                conn.execute(
                    "UPDATE bandit_events SET feedback_action = ? WHERE user_id = ? AND event_id = ?",
                    (previous["action"] if previous else "", uid, event_id),
                )


def list_feedback(*, user_id: int = 1) -> list[dict[str, Any]]:
    uid = int(user_id or 1)
    now = int(time.time())
    with _lock:
        conn = _get_conn()
        rows = conn.execute(
            """
            SELECT id, target_type, target_key, target_label, action, created_at, expires_at
            FROM feedback
            WHERE user_id = ? AND (expires_at IS NULL OR expires_at > ?)
            ORDER BY created_at DESC
            LIMIT 200
            """,
            (uid, now),
        ).fetchall()
        return [dict(r) for r in rows]


def fetch_feedback_rows(*, user_id: int = 1) -> list[dict[str, Any]]:
    """未过期的反馈行，视频反馈额外解析出 UP 主 id（供视频页相关推荐过滤）。"""
    uid = int(user_id or 1)
    now = int(time.time())
    with _lock:
        conn = _get_conn()
        rows = conn.execute(
            """
            SELECT f.target_type, f.target_key, f.action, f.created_at,
                   v.author_id AS fb_author_id
            FROM feedback f
            LEFT JOIN videos v ON (f.target_type = 'video' AND v.bvid = f.target_key)
            WHERE f.user_id = ? AND (f.expires_at IS NULL OR f.expires_at > ?)
            """,
            (uid, now),
        ).fetchall()
        return [dict(r) for r in rows]


def mute_watch_from_recsys(bvid: str, muted: bool = True, *, user_id: int = 1) -> None:
    uid = int(user_id or 1)
    with _lock:
        conn = _get_conn()
        conn.execute(
            "UPDATE watch_events SET muted_from_recsys = ? WHERE user_id = ? AND bvid = ?",
            (1 if muted else 0, uid, bvid),
        )
        conn.commit()


def list_recent_profile_watches(limit: int = 12, *, user_id: int = 1) -> list[dict[str, Any]]:
    uid = int(user_id or 1)
    with _lock:
        conn = _get_conn()
        rows = conn.execute(
            """
            SELECT w.bvid, w.last_watched_at, w.dwell_sec, w.signal_weight, w.muted_from_recsys,
                   v.title, v.author_name, COALESCE(NULLIF(v.tname_v2, ''), v.tname) AS tname
            FROM watch_events w
            JOIN videos v ON v.bvid = w.bvid
            WHERE w.user_id = ? AND w.signal_weight > 0 AND w.muted_from_recsys = 0
            ORDER BY w.last_watched_at DESC
            LIMIT ?
            """,
            (uid, limit),
        ).fetchall()
        return [dict(r) for r in rows]


def list_user_watch_history(limit: int = 80, *, user_id: int = 1) -> list[dict[str, Any]]:
    """Return user's isolated watch history ordered newest-first."""
    uid = int(user_id or 1)
    with _lock:
        conn = _get_conn()
        rows = conn.execute(
            """
            SELECT w.bvid, w.last_watched_at, v.title, v.pic, v.duration,
                   v.author_id, v.author_name, v.views, v.pubdate
            FROM watch_events w
            JOIN videos v ON v.bvid = w.bvid
            WHERE w.user_id = ?
            ORDER BY w.last_watched_at DESC
            LIMIT ?
            """,
            (uid, limit),
        ).fetchall()
        return [
            {
                "bvid": r["bvid"],
                "title": r["title"] or r["bvid"],
                "pic": r["pic"] or "",
                "duration": int(r["duration"] or 0),
                "author": r["author_name"] or "",
                "author_id": int(r["author_id"] or 0),
                "views": int(r["views"] or 0),
                "published": int(r["pubdate"] or 0),
                "watched_at": int(r["last_watched_at"] or 0),
            }
            for r in rows
        ]


def clear_user_watch_history(*, user_id: int = 1) -> None:
    uid = int(user_id or 1)
    with _lock:
        conn = _get_conn()
        conn.execute("DELETE FROM watch_events WHERE user_id = ?", (uid,))
        conn.commit()


def get_pref(key: str, default: str = "", *, user_id: int = 1) -> str:
    uid = int(user_id or 1)
    with _lock:
        conn = _get_conn()
        row = conn.execute("SELECT value FROM user_prefs WHERE user_id = ? AND key = ?", (uid, key)).fetchone()
        return str(row["value"]) if row else default


def get_pinned_creators(*, user_id: int) -> set[int]:
    try:
        raw = json.loads(get_pref("pinned_creators", "[]", user_id=user_id) or "[]")
        return {int(value) for value in raw} if isinstance(raw, list) else set()
    except (TypeError, ValueError):
        return set()


def set_pref(key: str, value: str, *, user_id: int = 1) -> None:
    uid = int(user_id or 1)
    now = int(time.time())
    with _lock:
        conn = _get_conn()
        conn.execute(
            """
            INSERT INTO user_prefs (user_id, key, value, updated_at) VALUES (?, ?, ?, ?)
            ON CONFLICT(user_id, key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
            """,
            (uid, key, str(value), now),
        )
        if key in ("intervention_level", TOPIC_FOCUS_PREF):
            from .home_feed import invalidate_home_feed_locked

            invalidate_home_feed_locked(conn, uid)
        conn.commit()


def get_source_state(source_key: str) -> dict[str, int]:
    with _lock:
        conn = _get_conn()
        row = conn.execute(
            "SELECT last_fetched_at, next_allowed_at, error_streak, circuit_open_until FROM source_state WHERE source_key = ?",
            (source_key,),
        ).fetchone()
        if row is None:
            return {"last_fetched_at": 0, "next_allowed_at": 0, "error_streak": 0, "circuit_open_until": 0}
        return dict(row)


def mark_source_ok(source_key: str, cooldown_sec: int) -> None:
    now = int(time.time())
    with _lock:
        conn = _get_conn()
        conn.execute(
            """
            INSERT INTO source_state (source_key, last_fetched_at, next_allowed_at, error_streak, circuit_open_until)
            VALUES (?, ?, ?, 0, 0)
            ON CONFLICT(source_key) DO UPDATE SET
                last_fetched_at = excluded.last_fetched_at,
                next_allowed_at = excluded.next_allowed_at,
                error_streak = 0,
                circuit_open_until = 0
            """,
            (source_key, now, now + cooldown_sec),
        )
        conn.commit()


def mark_source_error(source_key: str, *, is_risk: bool = False) -> None:
    now = int(time.time())
    with _lock:
        conn = _get_conn()
        cur = get_source_state(source_key)
        streak = cur["error_streak"] + 1
        backoff = (900 * (2 ** min(4, streak - 1))) if is_risk else min(1800, 120 * streak)
        conn.execute(
            """
            INSERT INTO source_state (source_key, last_fetched_at, next_allowed_at, error_streak, circuit_open_until)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(source_key) DO UPDATE SET
                next_allowed_at = excluded.next_allowed_at,
                error_streak = excluded.error_streak,
                circuit_open_until = excluded.circuit_open_until
            """,
            (source_key, cur["last_fetched_at"], now + backoff, streak, now + backoff),
        )
        conn.commit()


def get_unembedded_videos(limit: int = 64) -> list[tuple[str, str]]:
    """Return (bvid, text_to_embed) prioritizing watch_events, feedback, and eligible candidates."""
    now = int(time.time())
    with _lock:
        conn = _get_conn()
        rows = conn.execute(
            """
            SELECT v.bvid, v.title, COALESCE(NULLIF(v.tname_v2, ''), v.tname) AS effective_tname, v.tags_json,
                   CASE
                     WHEN EXISTS (SELECT 1 FROM watch_events w WHERE w.bvid = v.bvid) THEN 0
                     WHEN EXISTS (SELECT 1 FROM feedback f WHERE f.target_type='video' AND f.target_key=v.bvid) THEN 1
                     WHEN EXISTS (
                         SELECT 1 FROM candidate_pool c
                         WHERE c.bvid = v.bvid AND c.expires_at > ?
                           AND (v.views >= ? OR c.source_bucket IN ('creator_update', 'related'))
                     ) THEN 2
                     ELSE 3
                   END AS prio
            FROM videos v
            WHERE v.embedding IS NULL AND v.title != ''
            ORDER BY prio ASC, v.updated_at DESC
            LIMIT ?
            """,
            (now, MIN_VIEWS_FLOOR, limit),
        ).fetchall()
        out: list[tuple[str, str]] = []
        for r in rows:
            parts = [r["title"]]
            if r["effective_tname"]:
                parts.append(f"分区:{r['effective_tname']}")
            try:
                tags = json.loads(r["tags_json"] or "[]")
                if isinstance(tags, list) and tags:
                    parts.append("标签:" + ",".join(str(t) for t in tags[:6]))
            except Exception:
                pass
            out.append((r["bvid"], " | ".join(parts)))
        return out


def save_embeddings(updates: list[tuple[str, bytes]], model_name: str) -> None:
    if not updates:
        return
    with _lock:
        conn = _get_conn()
        conn.executemany(
            "UPDATE videos SET embedding = ?, embed_model = ? WHERE bvid = ?",
            [(blob, model_name, bvid) for bvid, blob in updates],
        )
        conn.commit()


def get_top_watched_seeds(limit_tids: int = 3) -> tuple[list[int], list[str]]:
    """Return top recent watched leaf tids and recent watched bvids."""
    with _lock:
        conn = _get_conn()
        tid_rows = conn.execute(
            """
            SELECT v.tid, SUM(w.signal_weight) AS sw, MAX(w.last_watched_at) AS recency
            FROM watch_events w
            JOIN videos v ON v.bvid = w.bvid
            WHERE w.signal_weight > 0 AND w.muted_from_recsys = 0 AND v.tid > 0
            GROUP BY v.tid
            ORDER BY recency DESC, sw DESC
            LIMIT ?
            """,
            (limit_tids,),
        ).fetchall()
        bvid_rows = conn.execute(
            """
            SELECT bvid FROM watch_events
            WHERE signal_weight > 0 AND muted_from_recsys = 0
            ORDER BY last_watched_at DESC
            LIMIT 8
            """
        ).fetchall()
        return [int(r["tid"]) for r in tid_rows], [str(r["bvid"]) for r in bvid_rows]


def cleanup_expired() -> None:
    now = int(time.time())
    with _lock:
        conn = _get_conn()
        conn.execute("DELETE FROM candidate_pool WHERE expires_at < ?", (now,))
        _purge_stale_candidates_locked(conn, now)
        conn.execute("DELETE FROM feedback WHERE expires_at IS NOT NULL AND expires_at < ?", (now,))
        conn.execute(
            "DELETE FROM home_feedback_events WHERE feedback_id NOT IN (SELECT id FROM feedback)"
        )
        conn.execute("DELETE FROM watch_interest_days WHERE played_at < ?", (now - 90 * 86400,))
        conn.execute("DELETE FROM impressions WHERE last_shown_at < ?", (now - 45 * 86400,))
        conn.execute("DELETE FROM bandit_slates WHERE created_at < ?", (now - 30 * 86400,))
        conn.execute(
            """
            DELETE FROM videos
            WHERE bvid NOT IN (SELECT bvid FROM candidate_pool)
              AND bvid NOT IN (SELECT bvid FROM watch_events)
              AND bvid NOT IN (SELECT target_key FROM feedback WHERE target_type='video')
              AND updated_at < ?
            """,
            (now - 30 * 86400,),
        )
        conn.commit()


def reset_reco_memory(*, user_id: int = 1) -> None:
    """Reset learned recommendation weights/impressions/feedback/VW model for user_id while preserving watch_events."""
    from .home_feed import invalidate_home_feed_locked
    from .vw_client import reset_user_model

    uid = int(user_id or 1)
    with _lock:
        conn = _get_conn()
        conn.execute("DELETE FROM candidate_pool WHERE user_id = ?", (uid,))
        conn.execute("DELETE FROM impressions WHERE user_id = ?", (uid,))
        conn.execute("DELETE FROM arm_stats WHERE user_id = ?", (uid,))
        conn.execute("DELETE FROM feedback WHERE user_id = ? AND target_type != 'author'", (uid,))
        conn.execute("DELETE FROM bandit_events WHERE user_id = ?", (uid,))
        conn.execute("DELETE FROM home_feedback_events WHERE user_id = ?", (uid,))
        conn.execute("DELETE FROM bandit_slates WHERE user_id = ?", (uid,))
        conn.execute("UPDATE watch_events SET muted_from_recsys = 0 WHERE user_id = ?", (uid,))
        conn.execute("DELETE FROM home_feed_delivered WHERE user_id = ?", (uid,))
        invalidate_home_feed_locked(conn, uid)
        conn.commit()
    reset_user_model(uid)


def get_reco_stats(*, user_id: int = 1) -> dict[str, Any]:
    uid = int(user_id or 1)
    now = int(time.time())
    with _lock:
        conn = _get_conn()
        pool_cnt = conn.execute(
            "SELECT COUNT(DISTINCT bvid) FROM candidate_pool WHERE user_id IN (0, ?) AND expires_at > ?",
            (uid, now),
        ).fetchone()[0]
        v2_tagged_pool_cnt = conn.execute(
            """
            SELECT COUNT(DISTINCT c.bvid)
            FROM candidate_pool c
            JOIN videos v ON v.bvid = c.bvid
            WHERE c.user_id IN (0, ?) AND c.expires_at > ? AND v.tid_v2 > 0
            """,
            (uid, now),
        ).fetchone()[0]
        v2_catalog_cnt = conn.execute("SELECT COUNT(*) FROM partition_v2_catalog").fetchone()[0]
        related_cnt = conn.execute(
            "SELECT COUNT(*) FROM candidate_pool WHERE user_id = ? AND source_bucket = 'related' AND expires_at > ?",
            (uid, now),
        ).fetchone()[0]
        embedded_cnt = conn.execute("SELECT COUNT(*) FROM videos WHERE embedding IS NOT NULL").fetchone()[0]
        total_videos = conn.execute("SELECT COUNT(*) FROM videos").fetchone()[0]
        watch_cnt = conn.execute(
            "SELECT COUNT(*) FROM watch_events WHERE user_id = ? AND signal_weight > 0",
            (uid,),
        ).fetchone()[0]
        imp_cnt = conn.execute(
            "SELECT COUNT(*) FROM impressions WHERE user_id = ?",
            (uid,),
        ).fetchone()[0]
        fb_cnt = conn.execute(
            "SELECT COUNT(*) FROM feedback WHERE user_id = ? AND (expires_at IS NULL OR expires_at > ?)",
            (uid, now),
        ).fetchone()[0]
        level = get_pref("intervention_level", "balanced", user_id=uid)
        return {
            "user_id": uid,
            "pool_count": int(pool_cnt),
            "v2_tagged_pool_count": int(v2_tagged_pool_cnt),
            "v2_catalog_count": int(v2_catalog_cnt),
            "related_pool_count": int(related_cnt),
            "embedded_count": int(embedded_cnt),
            "total_videos": int(total_videos),
            "effective_watches": int(watch_cnt),
            "impressions_count": int(imp_cnt),
            "feedback_count": int(fb_cnt),
            "intervention_level": level,
        }


def fetch_ranker_snapshot(*, user_id: int = 1) -> dict[str, Any]:
    """Fetch all data needed for in-memory scoring & MMR selection scoped to user_id."""
    uid = int(user_id or 1)
    now = int(time.time())
    with _lock:
        conn = _get_conn()
        candidates = conn.execute(
            """
            SELECT c.bvid, c.source_bucket, c.fetched_at, c.seed_bvid,
                   seed.title AS seed_title, seed.tags_json AS seed_tags_json,
                   v.title, v.pic, v.duration, v.author_id, v.author_name, v.tid, v.tname,
                   v.pid_v2, v.pid_name_v2, v.tid_v2, v.tname_v2,
                   v.tags_json, v.views, v.danmaku, v.pubdate,
                   v.embedding,
                   i.last_shown_at, i.shown_count, i.clicked
            FROM candidate_pool c
            JOIN videos v ON v.bvid = c.bvid
            LEFT JOIN videos seed ON seed.bvid = c.seed_bvid
            LEFT JOIN impressions i ON (i.bvid = c.bvid AND i.user_id = ?)
            WHERE c.user_id IN (0, ?) AND c.expires_at > ? AND v.pubdate > 0
              AND (v.views >= ? OR v.pubdate >= ?)
              AND (c.user_id != 0 OR NOT EXISTS (
                  SELECT 1 FROM candidate_pool p
                  WHERE p.user_id = ? AND p.bvid = c.bvid AND p.expires_at > ?
              ))
            """,
            (uid, uid, now, MIN_VIEWS_FLOOR, now - CREATOR_FRESH_SEC, uid, now),
        ).fetchall()

        watches = conn.execute(
            """
            SELECT w.bvid, w.first_watched_at, w.last_watched_at, w.signal_weight, w.watch_count, w.dwell_sec, w.max_progress,
                   v.title, v.author_id, v.tid, v.tname,
                   v.pid_v2, v.pid_name_v2, v.tid_v2, v.tname_v2, v.pubdate, v.embedding
            FROM watch_events w
            JOIN videos v ON v.bvid = w.bvid
            WHERE w.user_id = ? AND w.signal_weight > 0 AND w.muted_from_recsys = 0
            ORDER BY w.last_watched_at DESC
            LIMIT 1000
            """,
            (uid,),
        ).fetchall()

        daily_watches = conn.execute(
            """
            SELECT d.bvid, d.played_at AS last_watched_at, d.weight AS signal_weight, d.completed_at,
                   v.author_id, v.title, v.tags_json, v.tid, v.tname, v.pid_v2, v.pid_name_v2, v.tid_v2, v.tname_v2
            FROM watch_interest_days d
            JOIN watch_events w USING (user_id, bvid)
            JOIN videos v USING (bvid)
            WHERE d.user_id = ? AND w.muted_from_recsys = 0
              AND (d.completed_at >= ? OR (d.played_at >= ? AND d.weight >= ?))
            ORDER BY MAX(d.played_at, d.completed_at) DESC
            LIMIT 1000
            """,
            (uid, now - 90 * 86400, now - 90 * 86400, TOPIC_MIN_WATCH_WEIGHT),
        ).fetchall()

        effective_watches = conn.execute(
            """
            SELECT w.bvid, w.first_watched_at, w.last_watched_at, w.signal_weight, w.watch_count, w.dwell_sec, w.max_progress,
                   v.title, v.author_id, v.author_name, v.tid, v.tname,
                   v.pid_v2, v.pid_name_v2, v.tid_v2, v.tname_v2, v.pubdate, v.embedding
            FROM watch_events w
            JOIN videos v ON v.bvid = w.bvid
            WHERE w.user_id = ? AND w.muted_from_recsys = 0
              AND (w.max_progress >= 0.35 OR w.dwell_sec >= 120 OR w.signal_weight >= 0.3)
            ORDER BY w.last_watched_at DESC
            LIMIT 1000
            """,
            (uid,),
        ).fetchall()

        # Regular creators require 60d window, >=3 effective watches, >=2 distinct days, >7d span (or explicit follow).
        reg_rows = conn.execute(
            """
            SELECT v.author_id
            FROM watch_events w
            JOIN videos v ON v.bvid = w.bvid
            WHERE w.user_id = ? AND w.last_watched_at >= ? AND w.muted_from_recsys = 0
              AND (w.max_progress >= 0.35 OR w.dwell_sec >= 120) AND v.author_id > 0
            GROUP BY v.author_id
            HAVING COUNT(*) >= 3
               AND COUNT(DISTINCT (w.last_watched_at + 28800) / 86400) >= 2
               AND (MAX(w.last_watched_at) - MIN(w.first_watched_at)) > ?
            """,
            (uid, now - 60 * 86400, 7 * 86400),
        ).fetchall()

        author_latest_rows = conn.execute(
            """
            SELECT v.author_id, MAX(v.pubdate) AS max_pubdate
            FROM watch_events w
            JOIN videos v ON v.bvid = w.bvid
            WHERE w.user_id = ? AND w.signal_weight >= ? AND w.muted_from_recsys = 0 AND v.author_id > 0 AND v.pubdate > 0
            GROUP BY v.author_id
            """,
            (uid, TOPIC_MIN_WATCH_WEIGHT),
        ).fetchall()

        recent_served_rows = conn.execute(
            """
            SELECT bvid, MAX(visible_at) AS last_served_at
            FROM bandit_events
            WHERE user_id = ? AND visible_at >= ?
            GROUP BY bvid
            """,
            (uid, now - 6 * 3600),
        ).fetchall()

        # 3 天窗口曝光次数：按 bvid 汇总（author 由 ranker 侧按 author_id 再汇总）
        served_3d_rows = conn.execute(
            """
            SELECT e.bvid, v.author_id, COUNT(*) AS c
            FROM bandit_events e
            JOIN videos v ON v.bvid = e.bvid
            WHERE e.user_id = ? AND e.visible_at >= ?
            GROUP BY e.bvid
            """,
            (uid, now - 3 * 86400),
        ).fetchall()

        # 最近若干条已推条目的向量：用于跨页“同一角色”降权（取最近 6 页 ≈ 168 条）
        recent_served_vec_rows = conn.execute(
            """
            SELECT e.bvid, e.visible_at AS served_at, COALESCE(NULLIF(v.tname_v2, ''), v.tname) AS l3, v.embedding
            FROM bandit_events e
            JOIN videos v ON v.bvid = e.bvid
            WHERE e.user_id = ? AND e.visible_at >= ? AND v.embedding IS NOT NULL
            ORDER BY e.visible_at DESC
            LIMIT 200
            """,
            (uid, now - 7 * 86400),
        ).fetchall()

        fav_watches = conn.execute(
            """
            SELECT f.bvid, f.added_at AS last_watched_at, 2.2 AS signal_weight, 1 AS watch_count,
                   COALESCE(v.title, f.title) AS title,
                   COALESCE(v.author_id, f.author_id) AS author_id,
                   COALESCE(v.tid, 0) AS tid,
                   COALESCE(v.tname, '') AS tname,
                   COALESCE(v.pid_v2, 0) AS pid_v2,
                   COALESCE(v.pid_name_v2, '') AS pid_name_v2,
                   COALESCE(v.tid_v2, 0) AS tid_v2,
                   COALESCE(v.tname_v2, '') AS tname_v2,
                   COALESCE(v.tags_json, '[]') AS tags_json,
                   v.embedding
            FROM fav_items f
            LEFT JOIN videos v ON v.bvid = f.bvid
            WHERE f.user_id = ?
            ORDER BY f.added_at DESC
            LIMIT 200
            """,
            (uid,),
        ).fetchall()

        followed_authors = {
            int(r["mid"])
            for r in conn.execute("SELECT mid FROM user_followings WHERE user_id = ?", (uid,)).fetchall()
        }

        all_watched_bvids = {
            r["bvid"]
            for r in conn.execute("SELECT bvid FROM watch_events WHERE user_id = ?", (uid,)).fetchall()
        }

        fb_rows = conn.execute(
            """
            SELECT f.target_type, f.target_key, f.target_label, f.action, f.created_at,
                   v.embedding, v.title AS fb_title, v.tname AS fb_tname,
                   v.tags_json AS fb_tags, v.author_id AS fb_author_id
            FROM feedback f
            LEFT JOIN videos v ON (f.target_type = 'video' AND v.bvid = f.target_key)
            WHERE f.user_id = ? AND (f.expires_at IS NULL OR f.expires_at > ?)
            """,
            (uid, now),
        ).fetchall()

        arms = {
            r["arm_key"]: (float(r["alpha"]), float(r["beta"]))
            for r in conn.execute("SELECT arm_key, alpha, beta FROM arm_stats WHERE user_id = ?", (uid,)).fetchall()
        }
        recent_impressions = conn.execute(
            """
            SELECT i.bvid, i.shown_count, i.clicked, i.last_shown_at,
                   v.title, v.tname, v.tags_json, v.embedding
            FROM impressions i
            JOIN videos v ON v.bvid = i.bvid
            WHERE i.user_id = ? AND i.last_shown_at > ?
            ORDER BY i.last_shown_at DESC
            LIMIT 300
            """,
            (uid, now - 7 * 86400),
        ).fetchall()
        recent_heads = conn.execute(
            """
            SELECT slate_pos, domain, tname FROM bandit_events
            WHERE user_id = ? AND slate_pos < 2
            ORDER BY event_id DESC
            LIMIT ?
            """,
            (uid, HEAD_HISTORY_PAGES * HEAD_SLOTS),
        ).fetchall()
        level = get_pref("intervention_level", "balanced", user_id=uid)
        try:
            raw_seen_before = json.loads(get_pref("creator_seen_before", "{}", user_id=uid) or "{}")
            creator_seen_before = {int(k): int(v) for k, v in raw_seen_before.items()} if isinstance(raw_seen_before, dict) else {}
        except Exception:
            creator_seen_before = {}
        pinned_creators = get_pinned_creators(user_id=uid)

        fast_followed_rows = conn.execute(
            """
            SELECT DISTINCT v.author_id
            FROM watch_events w
            JOIN videos v ON v.bvid = w.bvid
            JOIN user_followings f ON f.user_id = w.user_id AND f.mid = v.author_id
            WHERE w.user_id = ? AND w.muted_from_recsys = 0
              AND (w.max_progress >= 0.35 OR w.dwell_sec >= 120)
              AND v.pubdate > 0 AND w.first_watched_at >= v.pubdate
              AND (w.first_watched_at - v.pubdate) <= 70 * 3600
            """,
            (uid,),
        ).fetchall()

        regular_authors = (
            {int(r["author_id"]) for r in reg_rows}
            | {int(r["author_id"]) for r in fast_followed_rows}
            | set(pinned_creators)
        )
        watched_author_latest_pubdate = {
            int(r["author_id"]): int(r["max_pubdate"] or 0) for r in author_latest_rows
        }
        recent_served = {str(r["bvid"]): int(r["last_served_at"] or 0) for r in recent_served_rows}

        return {
            "now": now,
            "user_id": uid,
            "candidates": [dict(r) for r in candidates],
            "watches": [dict(r) for r in watches],
            "effective_watches": [dict(r) for r in effective_watches],
            "fav_watches": [dict(r) for r in fav_watches],
            "daily_watches": [dict(r) for r in daily_watches],
            "followed_authors": followed_authors,
            "regular_authors": regular_authors,
            "creator_seen_before": creator_seen_before,
            "pinned_creators": pinned_creators,
            "watched_author_latest_pubdate": watched_author_latest_pubdate,
            "recent_served": recent_served,
            "served_3d": [
                (str(r["bvid"]), int(r["author_id"] or 0), int(r["c"] or 0))
                for r in served_3d_rows
            ],
            "recent_served_vecs": [dict(r) for r in recent_served_vec_rows],
            "delivered_bvids": {
                row["bvid"]
                for row in conn.execute("SELECT bvid FROM home_feed_delivered WHERE user_id = ?", (uid,))
            },
            "all_watched_bvids": all_watched_bvids,
            "feedback": [dict(r) for r in fb_rows],
            "arms": arms,
            "recent_impressions": [dict(r) for r in recent_impressions],
            "recent_heads": [dict(r) for r in recent_heads],
            "intervention_level": level,
            TOPIC_FOCUS_PREF: get_pref(TOPIC_FOCUS_PREF, user_id=uid),
            BLOCK_HOME_GAME_PREF: get_pref(BLOCK_HOME_GAME_PREF, user_id=uid) == "1",
        }


def get_regular_creator_accounts(limit: int = -1) -> dict[int, list[int]]:
    """Select creators to poll and the accounts eligible for their uploads."""
    with _lock:
        rows = _get_conn().execute(
            """
            WITH subscriptions AS (
                SELECT user_id, mid, created_at AS last_active, 1 AS followed
                FROM user_followings WHERE mid > 0
                UNION ALL
                SELECT w.user_id, v.author_id, MAX(w.last_watched_at), 0
                FROM watch_events w JOIN videos v USING (bvid)
                WHERE w.last_watched_at >= ? AND (w.max_progress >= 0.35 OR w.dwell_sec >= 120)
                  AND w.muted_from_recsys = 0 AND v.author_id > 0
                GROUP BY w.user_id, v.author_id
                HAVING COUNT(*) >= 3
                   AND COUNT(DISTINCT (w.last_watched_at + 28800) / 86400) >= 2
                   AND (MAX(w.last_watched_at) - MIN(w.first_watched_at)) > ?
            ), selected AS (
                SELECT mid, MAX(followed) AS followed, MAX(last_active) AS last_active
                FROM subscriptions
                GROUP BY mid ORDER BY followed DESC, last_active DESC, mid LIMIT ?
            )
            SELECT DISTINCT s.mid, s.user_id, p.followed, p.last_active
            FROM subscriptions s JOIN selected p USING (mid)
            ORDER BY p.followed DESC, p.last_active DESC, s.mid, s.user_id
            """,
            (int(time.time()) - 60 * 86400, 7 * 86400, limit),
        ).fetchall()
        creators: dict[int, list[int]] = {}
        for row in rows:
            creators.setdefault(row["mid"], []).append(row["user_id"])
        return creators


def get_stable_l3_partition_gaps(min_candidates: int = 40, min_authors: int = 3) -> list[dict[str, Any]]:
    """Return stable (>= min_authors distinct creators) L3 partitions whose eligible pool is below min_candidates."""
    now = int(time.time())
    cutoff = now - 90 * 86400
    with _lock:
        conn = _get_conn()
        rows = conn.execute(
            """
            WITH eff AS (
                SELECT w.user_id,
                       COALESCE(NULLIF(v.tname_v2, ''), v.tname) AS l3_label,
                       COALESCE(NULLIF(v.tid_v2, 0), v.tid) AS l3_tid,
                       v.author_id
                FROM watch_events w
                JOIN videos v ON v.bvid = w.bvid
                WHERE w.last_watched_at >= ?
                  AND w.muted_from_recsys = 0
                  AND (w.max_progress >= 0.35 OR w.dwell_sec >= 120 OR w.signal_weight >= 0.3)
                  AND v.author_id > 0
            ),
            stable AS (
                SELECT user_id, l3_label, MAX(l3_tid) AS l3_tid,
                       COUNT(DISTINCT author_id) AS author_cnt,
                       COUNT(*) AS watch_cnt
                FROM eff
                WHERE l3_label NOT IN ('', '综合', '其他')
                GROUP BY user_id, l3_label
                HAVING author_cnt >= ? OR watch_cnt >= 5
            )
            SELECT s.user_id, s.l3_label, s.l3_tid, s.author_cnt,
                   (
                       SELECT COUNT(DISTINCT c.bvid)
                       FROM candidate_pool c
                       JOIN videos v ON v.bvid = c.bvid
                       WHERE c.user_id IN (0, s.user_id)
                         AND c.expires_at > ?
                         AND v.views >= ?
                         AND COALESCE(NULLIF(v.tname_v2, ''), v.tname) = s.l3_label
                         AND c.bvid NOT IN (SELECT bvid FROM watch_events WHERE user_id = s.user_id)
                   ) AS pool_cnt
            FROM stable s
            WHERE pool_cnt < ?
            ORDER BY pool_cnt ASC, s.author_cnt DESC
            """,
            (cutoff, min_authors, now, MIN_VIEWS_FLOOR, min_candidates),
        ).fetchall()
        return [dict(r) for r in rows]


def get_videos_missing_tags(limit: int = 12, tried: set[str] | None = None) -> list[str]:
    """Return bvids whose tags_json is empty and not in tried."""
    lim = max(1, int(limit or 12))
    tried_set = tried or set()
    with _lock:
        conn = _get_conn()
        rows = conn.execute(
            """
            SELECT bvid FROM videos
            WHERE tags_json IS NULL OR tags_json = '' OR tags_json = '[]'
            ORDER BY updated_at DESC
            LIMIT ?
            """,
            (lim + len(tried_set),),
        ).fetchall()
    out: list[str] = []
    for r in rows:
        bv = str(r["bvid"] or "")
        if bv and bv not in tried_set:
            out.append(bv)
            if len(out) >= lim:
                break
    return out


def save_video_tags(updates: list[tuple[str, str]]) -> int:
    """Persist fetched tags_json for a batch of (bvid, tags_json)."""
    if not updates:
        return 0
    with _lock:
        conn = _get_conn()
        conn.executemany(
            "UPDATE videos SET tags_json = ? WHERE bvid = ?",
            [(tags_json, bv) for bv, tags_json in updates],
        )
        conn.commit()
    return len(updates)


from .bandit import (
    log_bandit_slate,
    mark_bandit_training_success,
    mark_bandit_visible,
    read_ready_bandit_training_batch,
    record_bandit_feedback,
)

from .user_store import (
    create_user_fav_folder,
    deal_user_fav_resource,
    delete_user_watch_history_item,
    get_author_watch_scores,
    get_watch_resume,
    is_user_following,
    list_user_fav_folders,
    list_user_fav_items,
    list_user_followings,
    toggle_user_following,
)

