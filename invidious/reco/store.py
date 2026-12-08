"""SQLite WAL multi-user store for YouTube/Invidious NAS-local recommendation engine."""

from __future__ import annotations

import json
import math
import os
import sqlite3
import threading
import time
from array import array
from operator import mul
from pathlib import Path
from typing import Any

from db import (
    GLOBAL_USER,
    LEGACY_OWNER,
    MAX_HOME_AGE_SEC,
    MIN_VIEWS_FLOOR,
    TOPIC_MIN_WATCH_WEIGHT,
    watch_interest_weight,
    _conn,
    _get_conn,
    _lock,
    _parse_int,
    _purge_stale_candidates_locked,
    _record_nas_history_locked,
    _touch_channel_watch_locked,
    _upsert_video_locked,
    dot_vec,
    pack_vec,
    unpack_vec,
    upsert_candidates_batch,
)

from store_identity import normalize_user
from head_order import HEAD_HISTORY_PAGES, HEAD_SLOTS
from topic_focus import BLOCK_HOME_GAME_PREF, TOPIC_FOCUS_PREF

def record_watch_open(
    user_id: str,
    video_id: str,
    vinfo: dict[str, Any] | None,
    *,
    is_seed: bool = False,
) -> None:
    """Record opening a video page for `user_id`."""
    uid = normalize_user(user_id)
    if not video_id or not isinstance(vinfo, dict):
        return
    now = int(time.time())
    payload = dict(vinfo)
    payload["videoId"] = video_id
    author_id = str(payload.get("authorId") or payload.get("author_id") or "").strip()
    author_name = str(payload.get("author") or payload.get("author_name") or "").strip()
    genre = str(payload.get("genre") or "").strip()
    with _lock:
        conn = _get_conn()
        if not _upsert_video_locked(conn, payload, now):
            return
        row = conn.execute(
            "SELECT watch_count, signal_weight, dwell_sec FROM watch_events WHERE user_id = ? AND video_id = ?",
            (uid, video_id),
        ).fetchone()
        if row is None:
            init_weight = 0.75 if is_seed else 0.0
            init_dwell = 30 if is_seed else 0
            conn.execute(
                """
                INSERT INTO watch_events
                (user_id, video_id, author_id, author_name, genre, first_watched_at, last_watched_at,
                 watch_count, dwell_sec, max_progress, signal_weight)
                VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?)
                """,
                (
                    uid,
                    video_id,
                    author_id,
                    author_name,
                    genre,
                    now - (3600 if is_seed else 0),
                    now - (3600 if is_seed else 0),
                    init_dwell,
                    0.5 if is_seed else 0.0,
                    init_weight,
                ),
            )
        elif not is_seed:
            conn.execute(
                """
                UPDATE watch_events
                SET last_watched_at = ?, watch_count = watch_count + 1,
                    author_id = COALESCE(NULLIF(?, ''), author_id),
                    author_name = COALESCE(NULLIF(?, ''), author_name),
                    genre = COALESCE(NULLIF(?, ''), genre)
                WHERE user_id = ? AND video_id = ?
                """,
                (now, author_id, author_name, genre, uid, video_id),
            )
        if not is_seed:
            _touch_channel_watch_locked(conn, uid, author_id, author_name, video_id, 0.35, now)
            _record_nas_history_locked(conn, uid, payload, video_id, now)
            conn.execute(
                "UPDATE impressions SET clicked = 1 WHERE user_id = ? AND video_id = ?",
                (uid, video_id),
            )
            conn.execute(
                """
                UPDATE bandit_events
                SET clicked_at = COALESCE(clicked_at, ?)
                WHERE event_id = (
                    SELECT event_id FROM bandit_events
                    WHERE user_id = ? AND video_id = ? AND served_at >= ?
                    ORDER BY served_at DESC LIMIT 1
                )
                """,
                (now, uid, video_id, now - 86400),
            )
        elif author_id:
            cnt = conn.execute(
                "SELECT COUNT(*) FROM channel_watches WHERE user_id = ? AND author_id = ?",
                (uid, author_id),
            ).fetchone()[0]
            if cnt == 0:
                _touch_channel_watch_locked(conn, uid, author_id, author_name, video_id, 0.25, now - 3600)
        conn.commit()


def update_watch_ping(
    user_id: str,
    video_id: str,
    played_sec: float,
    progress: float,
    *,
    current_sec: float | None = None,
) -> float | None:
    """Update real playback dwell seconds, signal weight (>15s), and resume progress_sec."""
    uid = normalize_user(user_id)
    if not video_id or len(video_id) < 6:
        return None
    now = int(time.time())
    dwell = max(0, int(played_sec))
    prog = max(0.0, min(1.0, float(progress or 0.0)))
    cur_sec = max(0, int(current_sec)) if current_sec is not None else None
    with _lock:
        conn = _get_conn()
        vrow = conn.execute(
            "SELECT title, author, author_id, genre, duration, views, published, thumbnail FROM videos WHERE video_id = ?",
            (video_id,),
        ).fetchone()
        author_id = str(vrow["author_id"]) if vrow else ""
        author_name = str(vrow["author"]) if vrow else ""
        genre = str(vrow["genre"]) if vrow else ""
        duration = int(vrow["duration"] or 0) if vrow else 0
        if duration:
            dwell = min(dwell, duration)
        weight = watch_interest_weight(prog, dwell)
        completed_at = now if duration > 0 and prog >= 0.95 and dwell >= duration * 0.95 else 0

        row = conn.execute(
            "SELECT dwell_sec, max_progress, signal_weight FROM watch_events WHERE user_id = ? AND video_id = ?",
            (uid, video_id),
        ).fetchone()
        if row is None:
            conn.execute(
                """
                INSERT INTO watch_events
                (user_id, video_id, author_id, author_name, genre, first_watched_at, last_watched_at,
                 watch_count, dwell_sec, max_progress, signal_weight, completed_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?)
                """,
                (uid, video_id, author_id, author_name, genre, now, now, dwell, prog, weight, completed_at),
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
                SET last_watched_at = ?, dwell_sec = ?, max_progress = ?,
                    signal_weight = ?, completed_at = MAX(completed_at, ?)
                WHERE user_id = ? AND video_id = ?
                """,
                (now, new_dwell, new_prog, new_weight, completed_at, uid, video_id),
            )
            weight = new_weight

        conn.execute(
            """
            UPDATE bandit_events
            SET dwell_sec = MAX(dwell_sec, ?),
                max_progress = MAX(max_progress, ?)
            WHERE event_id = (
                SELECT event_id FROM bandit_events
                WHERE user_id = ? AND video_id = ? AND served_at >= ?
                ORDER BY served_at DESC LIMIT 1
            )
            """,
            (dwell, prog, uid, video_id, now - 86400),
        )
        if cur_sec is not None:
            cur_res = conn.execute(
                "UPDATE nas_history SET progress_sec = ?, watched_at = ? WHERE user_id = ? AND video_id = ?",
                (cur_sec, now, uid, video_id),
            )
            if cur_res.rowcount == 0 and vrow is not None:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO nas_history
                    (user_id, video_id, title, author, author_id, duration, views, published, thumbnail, watched_at, progress_sec)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        uid,
                        video_id,
                        str(vrow["title"] or video_id),
                        author_name,
                        author_id,
                        int(vrow["duration"] or 0),
                        int(vrow["views"] or 0),
                        int(vrow["published"] or 0),
                        str(vrow["thumbnail"] or f"/vi/{video_id}/hqdefault.jpg"),
                        now,
                        cur_sec,
                    ),
                )

        if weight >= TOPIC_MIN_WATCH_WEIGHT and author_id:
            ch_w = 1.3 if weight >= 0.75 else 1.0
            _touch_channel_watch_locked(conn, uid, author_id, author_name, video_id, ch_w, now)

        if weight > prev_weight and genre:
            _update_arm_locked(conn, uid, genre, pos=weight - prev_weight, neg=0.0, now=now)
        conn.commit()
    return weight


def record_history_confirm(user_id: str, video_id: str) -> None:
    """Confirm playback from Invidious POST /api/v1/auth/history/{id}."""
    if video_id:
        update_watch_ping(user_id, video_id, played_sec=45.0, progress=0.5)


def mark_video_watched(user_id: str, video_id: str, *, event_id: int | None = None) -> bool:
    """Explicitly mark a recommended YouTube video as watched (full completion, positive interest, hidden from future reco)."""
    vid = (video_id or "").strip()
    if not vid:
        return False
    uid = normalize_user(user_id)
    now = int(time.time())
    with _lock:
        conn = _get_conn()
        vrow = conn.execute(
            "SELECT title, author, author_id, genre, duration, views, published, thumbnail FROM videos WHERE video_id = ?",
            (vid,),
        ).fetchone()
        author_id = str(vrow["author_id"]) if vrow else ""
        author_name = str(vrow["author"]) if vrow else ""
        genre = str(vrow["genre"]) if vrow else ""
        duration = int(vrow["duration"] or 0) if vrow else 0
        dwell = max(duration, 180)
        prog = 1.0
        weight = 1.0

        conn.execute(
            """
            INSERT INTO watch_events
            (user_id, video_id, author_id, author_name, genre, first_watched_at, last_watched_at,
             watch_count, dwell_sec, max_progress, signal_weight, completed_at, muted_from_recsys)
            VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, 0)
            ON CONFLICT(user_id, video_id) DO UPDATE SET
                last_watched_at = excluded.last_watched_at,
                watch_count = watch_events.watch_count + 1,
                dwell_sec = MAX(watch_events.dwell_sec, excluded.dwell_sec),
                max_progress = 1.0,
                signal_weight = MAX(watch_events.signal_weight, 1.0),
                completed_at = MAX(watch_events.completed_at, excluded.completed_at),
                muted_from_recsys = 0
            """,
            (uid, vid, author_id, author_name, genre, now, now, dwell, prog, weight, now),
        )
        conn.execute(
            "UPDATE impressions SET clicked = 1 WHERE user_id = ? AND video_id = ?",
            (uid, vid),
        )
        if author_id:
            _touch_channel_watch_locked(conn, uid, author_id, author_name, vid, 1.3, now)
        if genre:
            _update_arm_locked(conn, uid, genre, pos=1.0, neg=0.0, now=now)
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
                    WHERE user_id = ? AND video_id = ? AND served_at >= ?
                    ORDER BY served_at DESC LIMIT 1
                )
                """,
                (now, now, dwell, uid, vid, now - 7 * 86400),
            )
        conn.commit()
    return True


def get_channel_watch_scores(user_id: str) -> dict[str, tuple[float, int]]:
    """Return {author_id: (decayed_freq_score, last_watched_at)} with 14-day half-life for `user_id`."""
    uid = normalize_user(user_id)
    now = int(time.time())
    half_life_sec = 14.0 * 86400.0
    scores: dict[str, list[float]] = {}
    with _lock:
        conn = _get_conn()
        rows = conn.execute(
            """
            SELECT author_id, weight, watched_at
            FROM channel_watches
            WHERE user_id = ? AND watched_at >= ?
            """,
            (uid, now - 90 * 86400),
        ).fetchall()
    for r in rows:
        aid = str(r["author_id"] or "")
        if not aid:
            continue
        ts = int(r["watched_at"] or 0)
        age = max(0.0, float(now - ts))
        decayed = float(r["weight"] or 0.0) * math.exp(-math.log(2.0) * age / half_life_sec)
        cur = scores.get(aid)
        if cur is None:
            scores[aid] = [decayed, float(ts)]
        else:
            cur[0] += decayed
            if ts > cur[1]:
                cur[1] = float(ts)
    return {k: (v[0], int(v[1])) for k, v in scores.items()}


def get_top_watched_authors(user_id: str, limit: int = 12) -> list[dict[str, Any]]:
    uid = normalize_user(user_id)
    now = int(time.time())
    half_life_sec = 14.0 * 86400.0
    agg: dict[str, dict[str, Any]] = {}
    with _lock:
        conn = _get_conn()
        rows = conn.execute(
            """
            SELECT author_id, author_name, weight, watched_at
            FROM channel_watches
            WHERE user_id = ? AND watched_at >= ?
            """,
            (uid, now - 90 * 86400),
        ).fetchall()
    for r in rows:
        aid = str(r["author_id"] or "")
        if not aid:
            continue
        ts = int(r["watched_at"] or 0)
        decayed = float(r["weight"] or 0.0) * math.exp(-math.log(2.0) * max(0.0, float(now - ts)) / half_life_sec)
        entry = agg.setdefault(
            aid,
            {"authorId": aid, "author": str(r["author_name"] or ""), "score": 0.0, "watches": 0, "last_watched_at": 0},
        )
        entry["score"] += decayed
        entry["watches"] += 1
        if r["author_name"] and not entry["author"]:
            entry["author"] = str(r["author_name"])
        if ts > entry["last_watched_at"]:
            entry["last_watched_at"] = ts
    out = sorted(agg.values(), key=lambda x: (x["score"], x["last_watched_at"]), reverse=True)[:limit]
    for it in out:
        it["score"] = round(float(it["score"]), 3)
    return out


def list_nas_history(user_id: str, limit: int = 80) -> list[dict[str, Any]]:
    uid = normalize_user(user_id)
    with _lock:
        conn = _get_conn()
        rows = conn.execute(
            """
            SELECT video_id, title, author, author_id, duration, views, published, thumbnail, watched_at, progress_sec
            FROM nas_history
            WHERE user_id = ?
            ORDER BY watched_at DESC
            LIMIT ?
            """,
            (uid, limit),
        ).fetchall()
        return [dict(r) for r in rows]


def get_nas_history_item(user_id: str, video_id: str) -> dict[str, Any] | None:
    uid = normalize_user(user_id)
    vid = (video_id or "").strip()
    if not vid:
        return None
    with _lock:
        conn = _get_conn()
        row = conn.execute(
            """
            SELECT video_id, title, author, author_id, duration, views, published, thumbnail, watched_at, progress_sec
            FROM nas_history
            WHERE user_id = ? AND video_id = ?
            LIMIT 1
            """,
            (uid, vid),
        ).fetchone()
        return dict(row) if row else None


def delete_nas_history_items(user_id: str, video_ids: list[str]) -> int:
    uid = normalize_user(user_id)
    clean_ids = [str(v).strip() for v in (video_ids or []) if str(v).strip()]
    if not clean_ids:
        return 0
    with _lock:
        conn = _get_conn()
        placeholders = ",".join("?" for _ in clean_ids)
        cur = conn.execute(
            f"DELETE FROM nas_history WHERE user_id = ? AND video_id IN ({placeholders})",
            [uid, *clean_ids],
        )
        conn.commit()
        return int(cur.rowcount or 0)


def clear_nas_history(user_id: str) -> None:
    uid = normalize_user(user_id)
    with _lock:
        conn = _get_conn()
        conn.execute("DELETE FROM nas_history WHERE user_id = ?", (uid,))
        conn.commit()


def list_nas_history_by_ids(user_id: str, video_ids: list[str]) -> list[dict[str, Any]]:
    uid = normalize_user(user_id)
    clean_ids = [str(v).strip() for v in (video_ids or []) if str(v).strip()][:200]
    if not clean_ids:
        return []
    with _lock:
        conn = _get_conn()
        placeholders = ",".join("?" for _ in clean_ids)
        rows = conn.execute(
            f"""
            SELECT video_id, title, author, author_id, duration, views, published, thumbnail, watched_at, progress_sec
            FROM nas_history
            WHERE user_id = ? AND video_id IN ({placeholders})
            ORDER BY watched_at DESC
            """,
            [uid, *clean_ids],
        ).fetchall()
        return [dict(r) for r in rows]


def upsert_nas_history_item(
    user_id: str,
    video_id: str,
    *,
    title: str = "",
    author: str = "",
    author_id: str = "",
    thumbnail: str = "",
    duration: int = 0,
    views: int = 0,
    published: int = 0,
    progress_sec: int | None = None,
) -> None:
    uid = normalize_user(user_id)
    vid = (video_id or "").strip()
    if not vid:
        return
    now = int(time.time())
    prog = max(0, int(progress_sec)) if progress_sec is not None else 0
    thumb = (thumbnail or "").strip() or f"/vi/{vid}/hqdefault.jpg"
    with _lock:
        conn = _get_conn()
        conn.execute(
            """
            INSERT INTO nas_history
            (user_id, video_id, title, author, author_id, duration, views, published, thumbnail, watched_at, progress_sec)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id, video_id) DO UPDATE SET
                title = COALESCE(NULLIF(excluded.title, ''), nas_history.title),
                author = COALESCE(NULLIF(excluded.author, ''), nas_history.author),
                author_id = COALESCE(NULLIF(excluded.author_id, ''), nas_history.author_id),
                duration = CASE WHEN excluded.duration > 0 THEN excluded.duration ELSE nas_history.duration END,
                views = CASE WHEN excluded.views > 0 THEN excluded.views ELSE nas_history.views END,
                published = CASE WHEN excluded.published > 0 THEN excluded.published ELSE nas_history.published END,
                thumbnail = COALESCE(NULLIF(excluded.thumbnail, ''), nas_history.thumbnail),
                watched_at = excluded.watched_at,
                progress_sec = CASE WHEN ? IS NOT NULL THEN ? ELSE nas_history.progress_sec END
            """,
            (
                uid,
                vid,
                (title or "").strip() or vid,
                (author or "").strip(),
                (author_id or "").strip(),
                max(0, int(duration or 0)),
                max(0, int(views or 0)),
                max(0, int(published or 0)),
                thumb,
                now,
                prog,
                progress_sec,
                prog,
            ),
        )
        conn.commit()


def get_user_kv(user_id: str) -> dict[str, str]:
    uid = normalize_user(user_id)
    with _lock:
        conn = _get_conn()
        rows = conn.execute(
            "SELECT k, v FROM user_kv WHERE user_id = ?",
            (uid,),
        ).fetchall()
        return {str(r["k"]): str(r["v"]) for r in rows}


def patch_user_kv(
    user_id: str,
    *,
    set_map: dict[str, Any] | None = None,
    remove_keys: list[str] | None = None,
    clear: bool = False,
) -> None:
    uid = normalize_user(user_id)
    now = int(time.time())
    with _lock:
        conn = _get_conn()
        if clear:
            conn.execute("DELETE FROM user_kv WHERE user_id = ?", (uid,))
        if remove_keys:
            clean_rm = [str(k).strip() for k in remove_keys if str(k).strip()]
            if clean_rm:
                placeholders = ",".join("?" for _ in clean_rm)
                conn.execute(
                    f"DELETE FROM user_kv WHERE user_id = ? AND k IN ({placeholders})",
                    [uid, *clean_rm],
                )
        if set_map:
            existing_cnt = int(
                conn.execute("SELECT COUNT(*) FROM user_kv WHERE user_id = ?", (uid,)).fetchone()[0]
            )
            for raw_k, raw_v in set_map.items():
                k = str(raw_k or "").strip()[:128]
                if not k:
                    continue
                v = str(raw_v if raw_v is not None else "")
                if len(v) > 65536:
                    v = v[:65536]
                exists = conn.execute(
                    "SELECT 1 FROM user_kv WHERE user_id = ? AND k = ?",
                    (uid, k),
                ).fetchone()
                if exists is None and existing_cnt >= 200:
                    continue
                if exists is None:
                    existing_cnt += 1
                conn.execute(
                    """
                    INSERT INTO user_kv(user_id, k, v, updated_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(user_id, k) DO UPDATE SET v = excluded.v, updated_at = excluded.updated_at
                    """,
                    (uid, k, v, now),
                )
        conn.commit()


def list_user_favourites(user_id: str) -> list[str]:
    uid = normalize_user(user_id)
    with _lock:
        conn = _get_conn()
        rows = conn.execute(
            "SELECT channel_id FROM user_favourites WHERE user_id = ? ORDER BY created_at DESC",
            (uid,),
        ).fetchall()
        return [str(r["channel_id"]) for r in rows]


def set_user_favourite(user_id: str, channel_id: str, fav: bool) -> None:
    uid = normalize_user(user_id)
    cid = (channel_id or "").strip()
    if not cid:
        return
    now = int(time.time())
    with _lock:
        conn = _get_conn()
        if fav:
            conn.execute(
                """
                INSERT INTO user_favourites(user_id, channel_id, created_at)
                VALUES (?, ?, ?)
                ON CONFLICT(user_id, channel_id) DO UPDATE SET created_at = excluded.created_at
                """,
                (uid, cid, now),
            )
        else:
            conn.execute(
                "DELETE FROM user_favourites WHERE user_id = ? AND channel_id = ?",
                (uid, cid),
            )
        conn.commit()


_USER_ISOLATED_TABLES = (
    "watch_events",
    "channel_watches",
    "nas_history",
    "impressions",
    "feedback",
    "candidate_pool",
    "arm_stats",
    "user_prefs",
    "user_keywords",
    "user_kv",
    "user_favourites",
    "fav_items",
    "fav_folders",
    "bandit_events",
    "bandit_slates",
    "home_feedback_events",
    "home_feed_operations",
    "home_feed_batches",
    "home_feed_delivered",
    "home_feed_state",
)


def get_account_summary(user_id: str) -> dict[str, int]:
    """Return strictly per-user counts for the /account overview card."""
    uid = normalize_user(user_id)
    with _lock:
        conn = _get_conn()
        hist_cnt = conn.execute("SELECT COUNT(*) FROM nas_history WHERE user_id = ?", (uid,)).fetchone()[0]
        eff_cnt = conn.execute(
            "SELECT COUNT(*) FROM watch_events WHERE user_id = ? AND (dwell_sec >= 15 OR signal_weight >= 0.5)",
            (uid,),
        ).fetchone()[0]
        fav_cnt = conn.execute("SELECT COUNT(*) FROM user_favourites WHERE user_id = ?", (uid,)).fetchone()[0]
        kw_cnt = conn.execute("SELECT COUNT(*) FROM user_keywords WHERE user_id = ?", (uid,)).fetchone()[0]
        fb_cnt = conn.execute("SELECT COUNT(*) FROM feedback WHERE user_id = ?", (uid,)).fetchone()[0]
        return {
            "history_count": int(hist_cnt),
            "effective_watch_count": int(eff_cnt),
            "favourites_count": int(fav_cnt),
            "keyword_count": int(kw_cnt),
            "feedback_count": int(fb_cnt),
        }


def clear_user_data(user_id: str) -> None:
    """Delete all personal data for `user_id` without touching `videos` or any other user."""
    from vw_client import reset_user_model

    uid = normalize_user(user_id)
    with _lock:
        conn = _get_conn()
        for tbl in _USER_ISOLATED_TABLES:
            conn.execute(f"DELETE FROM {tbl} WHERE user_id = ?", (uid,))
        conn.commit()
    reset_user_model(uid)


def _ensure_default_fav_folder_locked(conn: sqlite3.Connection, uid: str, now: int) -> int:
    row = conn.execute(
        "SELECT id FROM fav_folders WHERE user_id = ? ORDER BY is_default DESC, id ASC LIMIT 1",
        (uid,),
    ).fetchone()
    if row is not None:
        return int(row["id"])
    cur = conn.execute(
        "INSERT INTO fav_folders (user_id, title, is_default, created_at) VALUES (?, ?, 1, ?)",
        (uid, "默认收藏夹", now),
    )
    return int(cur.lastrowid)


def list_user_fav_folders(user_id: str, *, video_id: str | None = None) -> list[dict[str, Any]]:
    uid = normalize_user(user_id)
    now = int(time.time())
    with _lock:
        conn = _get_conn()
        _ensure_default_fav_folder_locked(conn, uid, now)
        conn.commit()
        rows = conn.execute(
            """
            SELECT f.id, f.title, f.is_default,
                   (SELECT COUNT(*) FROM fav_items i WHERE i.user_id = f.user_id AND i.folder_id = f.id) AS media_count
            FROM fav_folders f
            WHERE f.user_id = ?
            ORDER BY f.is_default DESC, f.id ASC
            """,
            (uid,),
        ).fetchall()
        checked_ids: set[int] = set()
        if video_id:
            checked_ids = {
                int(r["folder_id"])
                for r in conn.execute(
                    "SELECT folder_id FROM fav_items WHERE user_id = ? AND video_id = ?",
                    (uid, video_id.strip()),
                ).fetchall()
            }
        return [
            {
                "id": int(r["id"]),
                "title": str(r["title"]),
                "is_default": int(r["is_default"] or 0),
                "media_count": int(r["media_count"] or 0),
                "fav_state": 1 if int(r["id"]) in checked_ids else 0,
            }
            for r in rows
        ]


def create_user_fav_folder(user_id: str, title: str) -> dict[str, Any]:
    uid = normalize_user(user_id)
    clean_title = (title or "").strip()[:40]
    if not clean_title:
        raise ValueError("收藏夹名称不能为空")
    now = int(time.time())
    with _lock:
        conn = _get_conn()
        _ensure_default_fav_folder_locked(conn, uid, now)
        existing = conn.execute(
            "SELECT id, title FROM fav_folders WHERE user_id = ? AND title = ?",
            (uid, clean_title),
        ).fetchone()
        if existing is not None:
            cnt = conn.execute(
                "SELECT COUNT(*) FROM fav_items WHERE user_id = ? AND folder_id = ?",
                (uid, int(existing["id"])),
            ).fetchone()[0]
            conn.commit()
            return {"id": int(existing["id"]), "title": str(existing["title"]), "media_count": int(cnt or 0)}
        cur = conn.execute(
            "INSERT INTO fav_folders (user_id, title, is_default, created_at) VALUES (?, ?, 0, ?)",
            (uid, clean_title, now),
        )
        conn.commit()
        return {"id": int(cur.lastrowid), "title": clean_title, "media_count": 0}


def delete_user_fav_folder(user_id: str, folder_id: int) -> bool:
    uid = normalize_user(user_id)
    fid = int(folder_id)
    with _lock:
        conn = _get_conn()
        row = conn.execute(
            "SELECT is_default FROM fav_folders WHERE user_id = ? AND id = ?",
            (uid, fid),
        ).fetchone()
        if row is None or int(row["is_default"] or 0) == 1:
            return False
        conn.execute("DELETE FROM fav_items WHERE user_id = ? AND folder_id = ?", (uid, fid))
        conn.execute("DELETE FROM fav_folders WHERE user_id = ? AND id = ?", (uid, fid))
        conn.commit()
        return True


def deal_user_fav_resource(
    user_id: str,
    video_id: str,
    video_meta: dict[str, Any] | None = None,
    *,
    add_ids: list[int] | None = None,
    del_ids: list[int] | None = None,
) -> None:
    uid = normalize_user(user_id)
    vid = (video_id or "").strip()
    if not vid:
        return
    now = int(time.time())
    with _lock:
        conn = _get_conn()
        _ensure_default_fav_folder_locked(conn, uid, now)
        owned = {
            int(r["id"])
            for r in conn.execute("SELECT id FROM fav_folders WHERE user_id = ?", (uid,)).fetchall()
        }
        meta = dict(video_meta or {})
        if not meta.get("title"):
            vrow = conn.execute(
                "SELECT title, thumbnail, duration, author, author_id, views, published FROM videos WHERE video_id = ?",
                (vid,),
            ).fetchone()
            if vrow is not None:
                meta = {
                    "title": vrow["title"] or "",
                    "thumbnail": vrow["thumbnail"] or "",
                    "duration": int(vrow["duration"] or 0),
                    "author": vrow["author"] or "",
                    "author_id": vrow["author_id"] or "",
                    "views": int(vrow["views"] or 0),
                    "published": int(vrow["published"] or 0),
                }
        thumb = str(meta.get("thumbnail") or "").strip() or f"/vi/{vid}/mqdefault.jpg"
        for fid in add_ids or []:
            fid_int = int(fid)
            if fid_int not in owned:
                continue
            conn.execute(
                """
                INSERT INTO fav_items
                (user_id, folder_id, video_id, title, thumbnail, duration, author, author_id, views, published, added_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id, folder_id, video_id) DO UPDATE SET
                    title = COALESCE(NULLIF(excluded.title, ''), fav_items.title),
                    thumbnail = COALESCE(NULLIF(excluded.thumbnail, ''), fav_items.thumbnail),
                    added_at = excluded.added_at
                """,
                (
                    uid,
                    fid_int,
                    vid,
                    str(meta.get("title") or vid),
                    thumb,
                    max(0, int(meta.get("duration") or 0)),
                    str(meta.get("author") or ""),
                    str(meta.get("author_id") or meta.get("authorId") or ""),
                    max(0, int(meta.get("views") or 0)),
                    max(0, int(meta.get("published") or 0)),
                    now,
                ),
            )
        for fid in del_ids or []:
            conn.execute(
                "DELETE FROM fav_items WHERE user_id = ? AND folder_id = ? AND video_id = ?",
                (uid, int(fid), vid),
            )
        conn.commit()
    if add_ids:
        record_bandit_feedback(user_id=uid, video_id=vid, action="fav")


def list_user_fav_items(user_id: str, folder_id: int | None = None, limit: int = 120) -> list[dict[str, Any]]:
    uid = normalize_user(user_id)
    now = int(time.time())
    with _lock:
        conn = _get_conn()
        fid = int(folder_id) if folder_id else _ensure_default_fav_folder_locked(conn, uid, now)
        rows = conn.execute(
            """
            SELECT folder_id, video_id, title, thumbnail, duration, author, author_id, views, published, added_at
            FROM fav_items
            WHERE user_id = ? AND folder_id = ?
            ORDER BY added_at DESC
            LIMIT ?
            """,
            (uid, fid, limit),
        ).fetchall()
        return [dict(r) for r in rows]


def _update_arm_locked(conn: sqlite3.Connection, uid: str, arm_key: str, *, pos: float, neg: float, now: int) -> None:
    if not arm_key:
        return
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


def record_impressions(user_id: str, entries: list[tuple[str, str, str]]) -> None:
    """Record homepage impressions for `user_id`: list of (video_id, reason_label, genre)."""
    uid = normalize_user(user_id)
    if not entries:
        return
    now = int(time.time())
    with _lock:
        conn = _get_conn()
        for video_id, reason, genre in entries:
            if not video_id:
                continue
            conn.execute(
                """
                INSERT INTO impressions (user_id, video_id, first_shown_at, last_shown_at, shown_count, clicked, last_reason)
                VALUES (?, ?, ?, ?, 1, 0, ?)
                ON CONFLICT(user_id, video_id) DO UPDATE SET
                    last_shown_at = excluded.last_shown_at,
                    shown_count = impressions.shown_count + 1,
                    last_reason = excluded.last_reason
                """,
                (uid, video_id, now, now, reason),
            )
            if genre:
                _update_arm_locked(conn, uid, genre, pos=0.0, neg=0.08, now=now)
        conn.commit()


def write_feedback(
    conn: sqlite3.Connection,
    *,
    user_id: str,
    target_type: str,
    target_key: str,
    action: str,
    target_label: str = "",
    ttl_days: int | None = None,
) -> int:
    uid = normalize_user(user_id)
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


def add_feedback(
    user_id: str,
    *,
    target_type: str,
    target_key: str,
    action: str,
    target_label: str = "",
    ttl_days: int | None = None,
) -> int:
    with _lock:
        conn = _get_conn()
        with conn:
            return write_feedback(
                conn,
                user_id=user_id,
                target_type=target_type,
                target_key=target_key,
                action=action,
                target_label=target_label,
                ttl_days=ttl_days,
            )


def remove_feedback(user_id: str, feedback_id: int) -> None:
    uid = normalize_user(user_id)
    fid = int(feedback_id)
    with _lock:
        conn = _get_conn()
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            affected = conn.execute(
                """
                SELECT event_id FROM home_feedback_events
                WHERE user_id = ? AND feedback_id = ?
                """,
                (uid, fid),
            ).fetchall()
            conn.execute("DELETE FROM feedback WHERE id = ? AND user_id = ?", (fid, uid))
            conn.execute(
                "DELETE FROM home_feedback_events WHERE user_id = ? AND feedback_id = ?",
                (uid, fid),
            )
            now = int(time.time())
            for row in affected:
                event_id = int(row["event_id"])
                previous = conn.execute(
                    """
                    SELECT f.action FROM home_feedback_events h
                    JOIN feedback f ON f.id = h.feedback_id AND f.user_id = h.user_id
                    WHERE h.user_id = ? AND h.event_id = ?
                        AND (f.expires_at IS NULL OR f.expires_at > ?)
                    ORDER BY f.created_at DESC, f.id DESC LIMIT 1
                    """,
                    (uid, event_id, now),
                ).fetchone()
                conn.execute(
                    "UPDATE bandit_events SET feedback_action = ? WHERE user_id = ? AND event_id = ?",
                    (previous["action"] if previous else "", uid, event_id),
                )


def fetch_feedback_rows(user_id: str) -> list[dict[str, Any]]:
    uid = normalize_user(user_id)
    now = int(time.time())
    with _lock:
        conn = _get_conn()
        rows = conn.execute(
            """
            SELECT f.target_type, f.target_key, f.action, f.created_at,
                   v.author_id AS fb_author_id
            FROM feedback f
            LEFT JOIN videos v ON (f.target_type = 'video' AND v.video_id = f.target_key)
            WHERE f.user_id = ? AND (f.expires_at IS NULL OR f.expires_at > ?)
            """,
            (uid, now),
        ).fetchall()
        return [dict(r) for r in rows]


def list_feedback(user_id: str) -> list[dict[str, Any]]:
    uid = normalize_user(user_id)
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


def is_author_blocked(user_id: str, author_id: str) -> bool:
    if not author_id or not user_id:
        return False
    uid = normalize_user(user_id)
    now = int(time.time())
    with _lock:
        conn = _get_conn()
        row = conn.execute(
            """
            SELECT 1 FROM feedback
            WHERE user_id = ? AND target_type = 'author' AND target_key = ? AND action = 'block'
              AND (expires_at IS NULL OR expires_at > ?)
            LIMIT 1
            """,
            (uid, str(author_id), now),
        ).fetchone()
        return row is not None


def mute_watch_from_recsys(user_id: str, video_id: str, muted: bool = True) -> None:
    uid = normalize_user(user_id)
    with _lock:
        conn = _get_conn()
        conn.execute(
            "UPDATE watch_events SET muted_from_recsys = ? WHERE user_id = ? AND video_id = ?",
            (1 if muted else 0, uid, video_id),
        )
        conn.commit()


def list_recent_profile_watches(user_id: str, limit: int = 12) -> list[dict[str, Any]]:
    uid = normalize_user(user_id)
    with _lock:
        conn = _get_conn()
        rows = conn.execute(
            """
            SELECT w.video_id, w.last_watched_at, w.dwell_sec, w.signal_weight, w.muted_from_recsys,
                   v.title, v.author, v.author_id, v.genre, v.thumbnail
            FROM watch_events w
            JOIN videos v ON v.video_id = w.video_id
            WHERE w.user_id = ? AND (w.dwell_sec >= 15 OR w.signal_weight >= 0.5) AND w.muted_from_recsys = 0
            ORDER BY w.last_watched_at DESC
            LIMIT ?
            """,
            (uid, limit),
        ).fetchall()
        return [dict(r) for r in rows]


def get_pref(user_id: str, key: str, default: str = "") -> str:
    uid = normalize_user(user_id)
    with _lock:
        conn = _get_conn()
        row = conn.execute(
            "SELECT value FROM user_prefs WHERE user_id = ? AND key = ?",
            (uid, key),
        ).fetchone()
        return str(row["value"]) if row else default


def get_pinned_creators(user_id: str) -> set[str]:
    try:
        raw = json.loads(get_pref(user_id, "pinned_creators", "[]") or "[]")
        return {str(x) for x in raw if str(x)} if isinstance(raw, list) else set()
    except (TypeError, ValueError):
        return set()


def set_pref(user_id: str, key: str, value: str) -> None:
    uid = normalize_user(user_id)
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
            from home_feed import invalidate_home_feed_locked

            invalidate_home_feed_locked(conn, uid)
        conn.commit()


def list_user_keywords(user_id: str) -> list[str]:
    uid = normalize_user(user_id)
    with _lock:
        conn = _get_conn()
        rows = conn.execute(
            "SELECT keyword FROM user_keywords WHERE user_id = ? ORDER BY created_at ASC, keyword ASC",
            (uid,),
        ).fetchall()
        return [str(r["keyword"]) for r in rows if str(r["keyword"]).strip()]


def add_user_keyword(user_id: str, keyword: str) -> list[str]:
    uid = normalize_user(user_id)
    kw = (keyword or "").strip()
    if not kw:
        return list_user_keywords(uid)
    now = int(time.time())
    with _lock:
        conn = _get_conn()
        existing = conn.execute(
            "SELECT keyword FROM user_keywords WHERE user_id = ? AND lower(keyword) = lower(?)",
            (uid, kw),
        ).fetchone()
        if existing is None:
            conn.execute(
                "INSERT INTO user_keywords (user_id, keyword, created_at) VALUES (?, ?, ?)",
                (uid, kw, now),
            )
            conn.commit()
    return list_user_keywords(uid)


def remove_user_keyword(user_id: str, keyword: str) -> list[str]:
    uid = normalize_user(user_id)
    kw = (keyword or "").strip()
    if kw:
        with _lock:
            conn = _get_conn()
            conn.execute(
                "DELETE FROM user_keywords WHERE user_id = ? AND lower(keyword) = lower(?)",
                (uid, kw),
            )
            conn.commit()
    return list_user_keywords(uid)


def clear_user_keywords(user_id: str) -> list[str]:
    uid = normalize_user(user_id)
    with _lock:
        conn = _get_conn()
        conn.execute("DELETE FROM user_keywords WHERE user_id = ?", (uid,))
        conn.commit()
    return []


def get_unembedded_videos(limit: int = 16) -> list[tuple[str, str]]:
    """Return (video_id, text_to_embed) prioritizing watched/disliked items, then candidates."""
    with _lock:
        conn = _get_conn()
        rows = conn.execute(
            """
            SELECT v.video_id, v.title, v.author, v.genre, v.keywords_json,
                   CASE
                     WHEN EXISTS (SELECT 1 FROM watch_events w WHERE w.video_id = v.video_id) THEN 0
                     WHEN EXISTS (SELECT 1 FROM feedback f WHERE f.target_type='video' AND f.target_key=v.video_id) THEN 1
                     WHEN EXISTS (SELECT 1 FROM candidate_pool c WHERE c.video_id = v.video_id AND c.source_bucket='related') THEN 2
                     ELSE 3
                   END AS prio
            FROM videos v
            WHERE v.embedding IS NULL AND v.title != ''
            ORDER BY prio ASC, v.updated_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        out: list[tuple[str, str]] = []
        for r in rows:
            parts = [r["title"]]
            if r["author"]:
                parts.append(f"作者:{r['author']}")
            if r["genre"]:
                parts.append(f"分类:{r['genre']}")
            try:
                kws = json.loads(r["keywords_json"] or "[]")
                if isinstance(kws, list) and kws:
                    parts.append("标签:" + ",".join(str(k) for k in kws[:6]))
            except Exception:
                pass
            out.append((r["video_id"], " | ".join(parts)))
        return out


def save_embeddings(updates: list[tuple[str, bytes]], model_name: str) -> None:
    if not updates:
        return
    with _lock:
        conn = _get_conn()
        conn.executemany(
            "UPDATE videos SET embedding = ?, embed_model = ? WHERE video_id = ?",
            [(blob, model_name, vid) for vid, blob in updates],
        )
        conn.commit()


def cleanup_expired() -> None:
    now = int(time.time())
    with _lock:
        conn = _get_conn()
        conn.execute("DELETE FROM candidate_pool WHERE expires_at < ?", (now,))
        _purge_stale_candidates_locked(conn, now)
        conn.execute("DELETE FROM feedback WHERE expires_at IS NOT NULL AND expires_at < ?", (now,))
        conn.execute("DELETE FROM impressions WHERE last_shown_at < ?", (now - 45 * 86400,))
        conn.execute("DELETE FROM bandit_slates WHERE created_at < ?", (now - 30 * 86400,))
        conn.execute(
            """
            DELETE FROM videos
            WHERE video_id NOT IN (SELECT video_id FROM candidate_pool)
              AND video_id NOT IN (SELECT video_id FROM watch_events)
              AND video_id NOT IN (SELECT video_id FROM nas_history)
              AND video_id NOT IN (SELECT target_key FROM feedback WHERE target_type='video')
              AND updated_at < ?
            """,
            (now - 30 * 86400,),
        )
        conn.commit()


def reset_reco_memory(user_id: str) -> None:
    """Reset learned recommendation weights/impressions/feedback/VW model ONLY for `user_id`."""
    from vw_client import reset_user_model

    uid = normalize_user(user_id)
    with _lock:
        conn = _get_conn()
        conn.execute("DELETE FROM impressions WHERE user_id = ?", (uid,))
        conn.execute("DELETE FROM arm_stats WHERE user_id = ?", (uid,))
        conn.execute("DELETE FROM feedback WHERE user_id = ? AND target_type != 'author'", (uid,))
        conn.execute("DELETE FROM bandit_events WHERE user_id = ?", (uid,))
        conn.execute("DELETE FROM bandit_slates WHERE user_id = ?", (uid,))
        conn.execute("DELETE FROM home_feedback_events WHERE user_id = ?", (uid,))
        conn.execute("DELETE FROM home_feed_operations WHERE user_id = ?", (uid,))
        conn.execute("DELETE FROM home_feed_batches WHERE user_id = ?", (uid,))
        conn.execute("DELETE FROM home_feed_delivered WHERE user_id = ?", (uid,))
        conn.execute("DELETE FROM home_feed_state WHERE user_id = ?", (uid,))
        conn.execute("UPDATE watch_events SET muted_from_recsys = 0 WHERE user_id = ?", (uid,))
        conn.commit()
    reset_user_model(uid)


def get_reco_stats(user_id: str) -> dict[str, Any]:
    uid = normalize_user(user_id)
    now = int(time.time())
    with _lock:
        conn = _get_conn()
        pool_cnt = conn.execute(
            "SELECT COUNT(*) FROM candidate_pool WHERE (user_id = ? OR user_id = ?) AND expires_at > ?",
            (uid, GLOBAL_USER, now),
        ).fetchone()[0]
        bucket_rows = conn.execute(
            """
            SELECT source_bucket, COUNT(*) AS cnt
            FROM candidate_pool
            WHERE (user_id = ? OR user_id = ?) AND expires_at > ?
            GROUP BY source_bucket
            """,
            (uid, GLOBAL_USER, now),
        ).fetchall()
        buckets = {str(r["source_bucket"]): int(r["cnt"]) for r in bucket_rows}
        embedded_cnt = conn.execute("SELECT COUNT(*) FROM videos WHERE embedding IS NOT NULL").fetchone()[0]
        total_videos = conn.execute("SELECT COUNT(*) FROM videos").fetchone()[0]
        watched_cnt = conn.execute("SELECT COUNT(*) FROM watch_events WHERE user_id = ?", (uid,)).fetchone()[0]
        eff_watch_cnt = conn.execute(
            """
            SELECT COUNT(*) FROM watch_events
            WHERE user_id = ? AND (dwell_sec >= 15 OR signal_weight >= 0.5) AND muted_from_recsys = 0
            """,
            (uid,),
        ).fetchone()[0]
        imp_cnt = conn.execute("SELECT COUNT(*) FROM impressions WHERE user_id = ?", (uid,)).fetchone()[0]
        fb_cnt = conn.execute(
            "SELECT COUNT(*) FROM feedback WHERE user_id = ? AND (expires_at IS NULL OR expires_at > ?)",
            (uid, now),
        ).fetchone()[0]
        hist_cnt = conn.execute("SELECT COUNT(*) FROM nas_history WHERE user_id = ?", (uid,)).fetchone()[0]
        level = get_pref(uid, "intervention_level", "balanced")
        return {
            "pool_count": int(pool_cnt),
            "buckets": buckets,
            "embedded_count": int(embedded_cnt),
            "total_videos": int(total_videos),
            "watched_count": int(watched_cnt),
            "effective_watch_count": int(eff_watch_cnt),
            "impressions_count": int(imp_cnt),
            "feedback_count": int(fb_cnt),
            "nas_history_count": int(hist_cnt),
            "intervention_level": level,
        }


def fetch_ranker_snapshot(user_id: str) -> dict[str, Any]:
    """Fetch strictly per-user scoring & VW snapshot + fresh global explore pool."""
    uid = normalize_user(user_id)
    now = int(time.time())
    min_pub = now - MAX_HOME_AGE_SEC
    with _lock:
        conn = _get_conn()
        candidates = conn.execute(
            """
            SELECT * FROM (
                SELECT c.video_id, c.source_bucket, c.seed_video_id, c.seed_title, c.fetched_at,
                       v.title, v.author, v.author_id, v.genre, v.keywords_json, v.duration, v.views,
                       v.published, v.live_now, v.thumbnail, v.embedding,
                       i.last_shown_at, i.shown_count, i.clicked
                FROM candidate_pool c
                JOIN videos v ON v.video_id = c.video_id
                LEFT JOIN impressions i ON i.user_id = ? AND i.video_id = c.video_id
                WHERE c.user_id = ? AND c.expires_at > ? AND c.source_bucket IN ('subs', 'related')
                  AND v.published >= ? AND (v.views >= ? OR c.source_bucket = 'related')
                ORDER BY v.published DESC
                LIMIT 260
            )
            UNION ALL
            SELECT * FROM (
                SELECT c.video_id, c.source_bucket, c.seed_video_id, c.seed_title, c.fetched_at,
                       v.title, v.author, v.author_id, v.genre, v.keywords_json, v.duration, v.views,
                       v.published, v.live_now, v.thumbnail, v.embedding,
                       i.last_shown_at, i.shown_count, i.clicked
                FROM candidate_pool c
                JOIN videos v ON v.video_id = c.video_id
                LEFT JOIN impressions i ON i.user_id = ? AND i.video_id = c.video_id
                WHERE c.user_id = ? AND c.expires_at > ? AND c.source_bucket IN ('explore', 'related')
                  AND v.published >= ? AND (v.views >= ? OR c.source_bucket = 'related')
                ORDER BY v.published DESC, v.views DESC
                LIMIT 260
            )
            """,
            (uid, uid, now, min_pub, MIN_VIEWS_FLOOR, uid, GLOBAL_USER, now, min_pub, MIN_VIEWS_FLOOR),
        ).fetchall()

        watches = conn.execute(
            """
            SELECT w.video_id, w.last_watched_at, w.signal_weight, w.watch_count, w.dwell_sec, w.max_progress, w.completed_at,
                   v.title, v.author_id, v.genre, v.keywords_json, v.embedding
            FROM watch_events w
            JOIN videos v ON v.video_id = w.video_id
            WHERE w.user_id = ? AND w.signal_weight > 0 AND w.muted_from_recsys = 0
            ORDER BY w.last_watched_at DESC
            LIMIT 1000
            """,
            (uid,),
        ).fetchall()

        effective_watches = conn.execute(
            """
            SELECT w.video_id, w.first_watched_at, w.last_watched_at, w.signal_weight, w.watch_count, w.dwell_sec, w.max_progress,
                   v.title, v.author_id, v.genre, v.keywords_json, v.embedding
            FROM watch_events w
            JOIN videos v ON v.video_id = w.video_id
            WHERE w.user_id = ? AND w.muted_from_recsys = 0
              AND (w.max_progress >= 0.35 OR w.dwell_sec >= 120 OR w.signal_weight >= 0.3)
            ORDER BY w.last_watched_at DESC
            LIMIT 1000
            """,
            (uid,),
        ).fetchall()

        daily_watches = conn.execute(
            """
            SELECT w.video_id, w.last_watched_at, w.signal_weight, w.completed_at,
                   v.author_id, v.title, v.genre, v.keywords_json
            FROM watch_events w JOIN videos v USING (video_id)
            WHERE w.user_id = ? AND w.signal_weight >= ? AND w.muted_from_recsys = 0
              AND w.last_watched_at >= ?
            ORDER BY w.last_watched_at DESC
            LIMIT 1000
            """,
            (uid, TOPIC_MIN_WATCH_WEIGHT, now - 90 * 86400),
        ).fetchall()

        reg_rows = conn.execute(
            """
            SELECT v.author_id
            FROM watch_events w
            JOIN videos v ON v.video_id = w.video_id
            WHERE w.user_id = ? AND w.last_watched_at >= ? AND w.muted_from_recsys = 0
              AND (w.max_progress >= 0.35 OR w.dwell_sec >= 120) AND v.author_id != ''
            GROUP BY v.author_id
            HAVING COUNT(DISTINCT w.video_id) >= 3
               AND COUNT(DISTINCT (w.last_watched_at + 28800) / 86400) >= 2
               AND (MAX(w.last_watched_at) - MIN(w.first_watched_at)) > ?
            """,
            (uid, now - 60 * 86400, 7 * 86400),
        ).fetchall()

        fast_followed_rows = conn.execute(
            """
            SELECT DISTINCT v.author_id
            FROM watch_events w
            JOIN videos v ON v.video_id = w.video_id
            JOIN user_favourites f ON f.user_id = w.user_id AND f.channel_id = v.author_id
            WHERE w.user_id = ? AND w.muted_from_recsys = 0
              AND (w.max_progress >= 0.35 OR w.dwell_sec >= 120)
              AND v.published > 0 AND w.first_watched_at >= v.published
              AND (w.first_watched_at - v.published) <= 70 * 3600
            """,
            (uid,),
        ).fetchall()

        author_latest_rows = conn.execute(
            """
            SELECT v.author_id, MAX(v.published) AS max_pub
            FROM watch_events w
            JOIN videos v ON v.video_id = w.video_id
            WHERE w.user_id = ? AND v.author_id != '' AND v.published > 0
            GROUP BY v.author_id
            """,
            (uid,),
        ).fetchall()

        recent_served_rows = conn.execute(
            """
            SELECT video_id, MAX(visible_at) AS last_served_at
            FROM bandit_events
            WHERE user_id = ? AND visible_at >= ?
            GROUP BY video_id
            """,
            (uid, now - 6 * 3600),
        ).fetchall()

        served_history_rows = conn.execute(
            """
            SELECT video_id, MAX(served_at) AS last_served_at, COUNT(*) AS served_count,
                   MAX(CASE WHEN clicked_at IS NOT NULL THEN 1 ELSE 0 END) AS clicked
            FROM bandit_events
            WHERE user_id = ?
            GROUP BY video_id
            """,
            (uid,),
        ).fetchall()

        fav_watches = conn.execute(
            """
            SELECT f.video_id, f.added_at AS last_watched_at, 2.2 AS signal_weight, 1 AS watch_count,
                   COALESCE(v.title, f.title) AS title,
                   COALESCE(v.author_id, f.author_id) AS author_id,
                   COALESCE(v.genre, '') AS genre,
                   COALESCE(v.keywords_json, '[]') AS keywords_json,
                   v.embedding
            FROM fav_items f
            LEFT JOIN videos v ON v.video_id = f.video_id
            WHERE f.user_id = ?
            ORDER BY f.added_at DESC
            LIMIT 200
            """,
            (uid,),
        ).fetchall()

        followed_authors = {
            str(r["channel_id"])
            for r in conn.execute("SELECT channel_id FROM user_favourites WHERE user_id = ?", (uid,)).fetchall()
            if r["channel_id"]
        }

        all_watched_ids = {
            r["video_id"]
            for r in conn.execute("SELECT video_id FROM watch_events WHERE user_id = ?", (uid,)).fetchall()
        }

        fb_rows = conn.execute(
            """
            SELECT f.target_type, f.target_key, f.target_label, f.action, f.created_at,
                   v.embedding, v.title AS fb_title, v.genre AS fb_genre,
                   v.keywords_json AS fb_keywords, v.author_id AS fb_author_id
            FROM feedback f
            LEFT JOIN videos v ON (f.target_type = 'video' AND v.video_id = f.target_key)
            WHERE f.user_id = ? AND (f.expires_at IS NULL OR f.expires_at > ?)
            """,
            (uid, now),
        ).fetchall()

        arms = {
            r["arm_key"]: (float(r["alpha"]), float(r["beta"]))
            for r in conn.execute(
                "SELECT arm_key, alpha, beta FROM arm_stats WHERE user_id = ?",
                (uid,),
            ).fetchall()
        }
        recent_heads = conn.execute(
            """
            SELECT slate_pos, domain, genre FROM bandit_events
            WHERE user_id = ? AND slate_pos < 2
            ORDER BY event_id DESC
            LIMIT ?
            """,
            (uid, HEAD_HISTORY_PAGES * HEAD_SLOTS),
        ).fetchall()
        level = get_pref(uid, "intervention_level", "balanced")
        try:
            raw_seen = json.loads(get_pref(uid, "creator_seen_before", "{}") or "{}")
            creator_seen_before = {str(k): int(v) for k, v in raw_seen.items()} if isinstance(raw_seen, dict) else {}
        except Exception:
            creator_seen_before = {}
        pinned_creators = get_pinned_creators(uid)

        regular_authors = (
            {str(r["author_id"]) for r in reg_rows if r["author_id"]}
            | {str(r["author_id"]) for r in fast_followed_rows if r["author_id"]}
            | set(pinned_creators)
        )
        watched_author_latest_pubdate = {
            str(r["author_id"]): int(r["max_pub"] or 0) for r in author_latest_rows if r["author_id"]
        }
        recent_served = {str(r["video_id"]): int(r["last_served_at"] or 0) for r in recent_served_rows}
        served_history = {
            str(r["video_id"]): {
                "last": int(r["last_served_at"] or 0),
                "n": int(r["served_count"] or 0),
                "clicked": int(r["clicked"] or 0),
            }
            for r in served_history_rows
        }

        served_3d_rows = conn.execute(
            """
            SELECT e.video_id, v.author_id, COUNT(*) AS c
            FROM bandit_events e
            JOIN videos v ON v.video_id = e.video_id
            WHERE e.user_id = ? AND e.visible_at >= ?
            GROUP BY e.video_id
            """,
            (uid, now - 3 * 86400),
        ).fetchall()

        recent_served_vec_rows = conn.execute(
            """
            SELECT e.video_id, e.visible_at AS served_at, v.genre, v.title, v.embedding
            FROM bandit_events e
            JOIN videos v ON v.video_id = e.video_id
            WHERE e.user_id = ? AND e.visible_at >= ? AND v.embedding IS NOT NULL
            ORDER BY e.visible_at DESC
            LIMIT 200
            """,
            (uid, now - 7 * 86400),
        ).fetchall()

        unique_candidates = {}
        for candidate in candidates:
            unique_candidates.setdefault(candidate["video_id"], dict(candidate))

        return {
            "now": now,
            "user_id": uid,
            "candidates": list(unique_candidates.values()),
            "watches": [dict(r) for r in watches],
            "effective_watches": [dict(r) for r in effective_watches],
            "daily_watches": [dict(r) for r in daily_watches],
            "fav_watches": [dict(r) for r in fav_watches],
            "followed_authors": followed_authors,
            "regular_authors": regular_authors,
            "creator_seen_before": creator_seen_before,
            "pinned_creators": pinned_creators,
            "watched_author_latest_pubdate": watched_author_latest_pubdate,
            "recent_served": recent_served,
            "served_3d": [
                (str(r["video_id"]), str(r["author_id"] or ""), int(r["c"] or 0))
                for r in served_3d_rows
            ],
            "recent_served_vecs": [dict(r) for r in recent_served_vec_rows],
            "delivered_video_ids": {
                row["video_id"]
                for row in conn.execute("SELECT video_id FROM home_feed_delivered WHERE user_id = ?", (uid,))
            },
            "served_history": served_history,
            "all_watched_ids": all_watched_ids,
            "feedback": [dict(r) for r in fb_rows],
            "arms": arms,
            "recent_heads": [dict(r) for r in recent_heads],
            "intervention_level": level,
            TOPIC_FOCUS_PREF: get_pref(uid, TOPIC_FOCUS_PREF),
            BLOCK_HOME_GAME_PREF: get_pref(uid, BLOCK_HOME_GAME_PREF) == "1",
        }


from bandit import (
    log_bandit_slate,
    mark_bandit_training_success,
    mark_bandit_visible,
    read_ready_bandit_training_batch,
    record_bandit_feedback,
    write_bandit_slate,
)
