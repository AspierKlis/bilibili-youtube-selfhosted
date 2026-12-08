# Copyright (c) 2023-2026 MikuInvidious Team
# SPDX-License-Identifier: AGPL-3.0-or-later
"""SQLite connection, schema migration, and candidate repository."""

from __future__ import annotations

import json
import math
import os
import sqlite3
import threading
import time
from array import array
from pathlib import Path
from typing import Any

from werkzeug.security import generate_password_hash

from .taxonomy import TID_V2_BUILTIN

_DB_PATH = Path("/app/data/recsys.db")
_LEGACY_WATCH_HISTORY = Path("/app/data/watch_history.json")
_LEGACY_SEEN_RCMD = Path("/app/data/seen_rcmd.json")

CANDIDATE_TTL_SEC = 14 * 86400
MIN_VIEWS_FLOOR = 5000
CREATOR_FRESH_SEC = 7 * 86400
TOPIC_MIN_WATCH_WEIGHT = 0.5
WATCH_TIME_START_SEC = 5 * 60


def watch_interest_weight(progress: float, played_sec: int) -> float:
    progress_weight = max(0.0, min(1.0, (progress - 0.5) * 2))
    time_weight = (
        min(600, max(0, played_sec - WATCH_TIME_START_SEC)) / 1200
        + min(600, max(0, played_sec - 15 * 60)) / 2400
    )
    return max(progress_weight, time_weight)

_lock = threading.RLock()
_conn: sqlite3.Connection | None = None

_PERSONAL_CANDIDATE_SOURCES = frozenset({"related", "creator_update"})
_CANDIDATE_COLUMNS = "bvid, source_bucket, seed_bvid, seed_title, seed_count, fetched_at, expires_at"
_CANDIDATE_POOL_SCHEMA = """
CREATE TABLE IF NOT EXISTS candidate_pool (
    user_id       INTEGER NOT NULL,
    bvid          TEXT NOT NULL,
    source_bucket TEXT NOT NULL,
    seed_bvid     TEXT NOT NULL DEFAULT '',
    seed_title    TEXT NOT NULL DEFAULT '',
    seed_count    INTEGER NOT NULL DEFAULT 1,
    fetched_at    INTEGER NOT NULL,
    expires_at    INTEGER NOT NULL,
    PRIMARY KEY (user_id, bvid)
)
"""

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT NOT NULL UNIQUE COLLATE NOCASE,
    display_name  TEXT NOT NULL DEFAULT '',
    password_hash TEXT NOT NULL,
    is_admin      INTEGER NOT NULL DEFAULT 0,
    created_at    INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS videos (
    bvid          TEXT PRIMARY KEY,
    title         TEXT NOT NULL,
    pic           TEXT NOT NULL DEFAULT '',
    duration      INTEGER NOT NULL DEFAULT 0,
    author_id     INTEGER NOT NULL DEFAULT 0,
    author_name   TEXT NOT NULL DEFAULT '',
    tid           INTEGER NOT NULL DEFAULT 0,
    tname         TEXT NOT NULL DEFAULT '',
    pid_v2        INTEGER NOT NULL DEFAULT 0,
    pid_name_v2   TEXT NOT NULL DEFAULT '',
    tid_v2        INTEGER NOT NULL DEFAULT 0,
    tname_v2      TEXT NOT NULL DEFAULT '',
    tags_json     TEXT NOT NULL DEFAULT '[]',
    views         INTEGER NOT NULL DEFAULT 0,
    danmaku       INTEGER NOT NULL DEFAULT 0,
    pubdate       INTEGER NOT NULL DEFAULT 0,
    embedding     BLOB,
    embed_model   TEXT NOT NULL DEFAULT '',
    updated_at    INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_videos_author ON videos(author_id);
CREATE INDEX IF NOT EXISTS idx_videos_tid    ON videos(tid);
CREATE INDEX IF NOT EXISTS idx_videos_unembedded ON videos(updated_at DESC) WHERE embedding IS NULL;

CREATE TABLE IF NOT EXISTS partition_v2_catalog (
    tid_v2      INTEGER PRIMARY KEY,
    tname_v2    TEXT NOT NULL DEFAULT '',
    pid_v2      INTEGER NOT NULL DEFAULT 0,
    pid_name_v2 TEXT NOT NULL DEFAULT '',
    updated_at  INTEGER NOT NULL
);

""" + _CANDIDATE_POOL_SCHEMA + """;
CREATE TABLE IF NOT EXISTS source_state (
    source_key         TEXT PRIMARY KEY,
    last_fetched_at    INTEGER NOT NULL DEFAULT 0,
    next_allowed_at    INTEGER NOT NULL DEFAULT 0,
    error_streak       INTEGER NOT NULL DEFAULT 0,
    circuit_open_until INTEGER NOT NULL DEFAULT 0
);
"""

_MULTI_USER_TABLES_SQL = """
CREATE TABLE IF NOT EXISTS watch_events (
    user_id           INTEGER NOT NULL DEFAULT 1,
    bvid              TEXT NOT NULL,
    first_watched_at  INTEGER NOT NULL,
    last_watched_at   INTEGER NOT NULL,
    watch_count       INTEGER NOT NULL DEFAULT 1,
    dwell_sec         INTEGER NOT NULL DEFAULT 0,
    max_progress      REAL    NOT NULL DEFAULT 0.0,
    signal_weight     REAL    NOT NULL DEFAULT 0.0,
    muted_from_recsys INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, bvid)
);
CREATE INDEX IF NOT EXISTS idx_watch_user_recent ON watch_events(user_id, last_watched_at DESC);
CREATE TABLE IF NOT EXISTS watch_interest_days (
    user_id INTEGER NOT NULL,
    bvid TEXT NOT NULL,
    day INTEGER NOT NULL,
    played_at INTEGER NOT NULL,
    weight REAL NOT NULL,
    completed_at INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, bvid, day)
);
CREATE TRIGGER IF NOT EXISTS watch_interest_delete AFTER DELETE ON watch_events
BEGIN
    DELETE FROM watch_interest_days WHERE user_id = OLD.user_id AND bvid = OLD.bvid;
END;


CREATE TABLE IF NOT EXISTS impressions (
    user_id        INTEGER NOT NULL DEFAULT 1,
    bvid           TEXT NOT NULL,
    first_shown_at INTEGER NOT NULL,
    last_shown_at  INTEGER NOT NULL,
    shown_count    INTEGER NOT NULL DEFAULT 1,
    clicked        INTEGER NOT NULL DEFAULT 0,
    last_reason    TEXT    NOT NULL DEFAULT '',
    PRIMARY KEY (user_id, bvid)
);
CREATE INDEX IF NOT EXISTS idx_imp_user_shown ON impressions(user_id, last_shown_at);

CREATE TABLE IF NOT EXISTS feedback (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      INTEGER NOT NULL DEFAULT 1,
    target_type  TEXT NOT NULL,
    target_key   TEXT NOT NULL,
    target_label TEXT NOT NULL DEFAULT '',
    action       TEXT NOT NULL,
    strength     REAL NOT NULL DEFAULT 1.0,
    created_at   INTEGER NOT NULL,
    expires_at   INTEGER,
    UNIQUE(user_id, target_type, target_key, action)
);
CREATE INDEX IF NOT EXISTS idx_fb_user_lookup ON feedback(user_id, target_type, target_key);

CREATE TABLE IF NOT EXISTS arm_stats (
    user_id    INTEGER NOT NULL DEFAULT 1,
    arm_key    TEXT NOT NULL,
    alpha      REAL NOT NULL DEFAULT 1.5,
    beta       REAL NOT NULL DEFAULT 1.5,
    updated_at INTEGER NOT NULL,
    PRIMARY KEY (user_id, arm_key)
);

CREATE TABLE IF NOT EXISTS user_prefs (
    user_id    INTEGER NOT NULL DEFAULT 1,
    key        TEXT NOT NULL,
    value      TEXT NOT NULL,
    updated_at INTEGER NOT NULL,
    PRIMARY KEY (user_id, key)
);

CREATE TABLE IF NOT EXISTS fav_folders (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL DEFAULT 1,
    title      TEXT NOT NULL,
    is_default INTEGER NOT NULL DEFAULT 0,
    privacy    INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL,
    UNIQUE(user_id, title)
);
CREATE INDEX IF NOT EXISTS idx_fav_folders_user ON fav_folders(user_id, is_default DESC, id ASC);

CREATE TABLE IF NOT EXISTS fav_items (
    user_id    INTEGER NOT NULL DEFAULT 1,
    folder_id  INTEGER NOT NULL,
    bvid       TEXT NOT NULL,
    title      TEXT NOT NULL DEFAULT '',
    pic        TEXT NOT NULL DEFAULT '',
    duration   INTEGER NOT NULL DEFAULT 0,
    author     TEXT NOT NULL DEFAULT '',
    author_id  INTEGER NOT NULL DEFAULT 0,
    views      INTEGER NOT NULL DEFAULT 0,
    published  INTEGER NOT NULL DEFAULT 0,
    added_at   INTEGER NOT NULL,
    PRIMARY KEY (user_id, folder_id, bvid)
);
CREATE INDEX IF NOT EXISTS idx_fav_items_folder ON fav_items(user_id, folder_id, added_at DESC);

CREATE TABLE IF NOT EXISTS user_followings (
    user_id    INTEGER NOT NULL DEFAULT 1,
    mid        INTEGER NOT NULL,
    uname      TEXT NOT NULL DEFAULT '',
    face       TEXT NOT NULL DEFAULT '',
    sign       TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL,
    PRIMARY KEY (user_id, mid)
);
CREATE INDEX IF NOT EXISTS idx_ufol_user_ts ON user_followings(user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS home_feedback_events (
    user_id INTEGER NOT NULL,
    feedback_id INTEGER NOT NULL,
    event_id INTEGER NOT NULL,
    PRIMARY KEY (user_id, feedback_id, event_id)
);
CREATE INDEX IF NOT EXISTS idx_home_feedback_event ON home_feedback_events(user_id, event_id);

CREATE TABLE IF NOT EXISTS home_feed_state (
    user_id INTEGER PRIMARY KEY,
    revision INTEGER NOT NULL,
    current_id TEXT,
    previous_id TEXT
);
CREATE TABLE IF NOT EXISTS home_feed_batches (
    user_id INTEGER NOT NULL,
    batch_id TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    PRIMARY KEY (user_id, batch_id)
);
CREATE TABLE IF NOT EXISTS home_feed_delivered (
    user_id INTEGER NOT NULL,
    bvid TEXT NOT NULL,
    PRIMARY KEY (user_id, bvid)
);
CREATE TABLE IF NOT EXISTS home_feed_operations (
    user_id INTEGER NOT NULL,
    operation_id TEXT NOT NULL,
    action TEXT NOT NULL,
    expected_revision INTEGER NOT NULL,
    result_revision INTEGER NOT NULL,
    PRIMARY KEY (user_id, operation_id)
);

CREATE TABLE IF NOT EXISTS bandit_slates (
    slate_id        TEXT PRIMARY KEY,
    user_id         INTEGER NOT NULL,
    shared_json     TEXT NOT NULL,
    candidates_json TEXT NOT NULL,
    created_at      INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_bandit_slates_ts ON bandit_slates(created_at);

CREATE TABLE IF NOT EXISTS bandit_events (
    event_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER NOT NULL,
    slate_id        TEXT    NOT NULL,
    bvid            TEXT    NOT NULL,
    domain          TEXT    NOT NULL DEFAULT 'other',
    tname           TEXT    NOT NULL DEFAULT '',
    views           INTEGER NOT NULL DEFAULT 0,
    pubdate         INTEGER NOT NULL DEFAULT 0,
    slate_idx       INTEGER NOT NULL DEFAULT 0,
    action_json     TEXT    NOT NULL,
    chosen_prob     REAL    NOT NULL,
    slate_pos       INTEGER NOT NULL DEFAULT 0,
    served_at       INTEGER NOT NULL,
    visible_at      INTEGER,
    clicked_at      INTEGER,
    dwell_sec       INTEGER NOT NULL DEFAULT 0,
    max_progress    REAL    NOT NULL DEFAULT 0.0,
    feedback_action TEXT    NOT NULL DEFAULT '',
    cost            REAL,
    trained_at      INTEGER
);
CREATE INDEX IF NOT EXISTS idx_bandit_user_untrained ON bandit_events(user_id, trained_at, served_at);
CREATE INDEX IF NOT EXISTS idx_bandit_user_bvid ON bandit_events(user_id, bvid, served_at DESC);
CREATE INDEX IF NOT EXISTS idx_bandit_user_head ON bandit_events(user_id, event_id DESC) WHERE slate_pos < 2;
"""


def pack_vec(vec: list[float], dim: int = 256) -> bytes | None:
    """Truncate MRL prefix, L2-normalize, and pack into compact float32 bytes."""
    if not vec:
        return None
    sub = [float(x) for x in vec[:dim]]
    norm = math.sqrt(sum(x * x for x in sub))
    if norm <= 1e-12:
        return None
    inv = 1.0 / norm
    arr = array("f", (x * inv for x in sub))
    return arr.tobytes()


def unpack_vec(blob: bytes | None) -> array | None:
    """Unpack float32 embedding bytes."""
    if not blob:
        return None
    arr = array("f")
    arr.frombytes(blob)
    return arr


def dot_vec(a: array | None, b: array | None) -> float:
    """Cosine similarity for pre-normalized vectors (C-speed math.sumprod)."""
    if a is None or b is None or len(a) != len(b):
        return 0.0
    return float(math.sumprod(a, b))


def _parse_duration(val: Any) -> int:
    if isinstance(val, bool):
        return 0
    if isinstance(val, (int, float)):
        return max(0, int(val))
    if isinstance(val, str):
        s = val.strip()
        if s.isdigit():
            return int(s)
        parts = s.split(":")
        if len(parts) in (2, 3) and all(p.isdigit() for p in parts):
            total = 0
            for p in parts:
                total = total * 60 + int(p)
            return total
    return 0


def _has_column(conn: sqlite3.Connection, table: str, col: str) -> bool:
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return any(r["name"] == col for r in rows)


def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    row = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
    return row is not None


def _migrate_multi_user_locked(conn: sqlite3.Connection) -> None:
    """Non-destructively migrate v1 single-user tables to user_id-scoped tables (existing rows -> user_id=1)."""
    specs = (
        ("watch_events", "bvid, first_watched_at, last_watched_at, watch_count, dwell_sec, max_progress, signal_weight, muted_from_recsys"),
        ("impressions", "bvid, first_shown_at, last_shown_at, shown_count, clicked, last_reason"),
        ("feedback", "id, target_type, target_key, target_label, action, strength, created_at, expires_at"),
        ("arm_stats", "arm_key, alpha, beta, updated_at"),
        ("user_prefs", "key, value, updated_at"),
    )
    for tbl, cols in specs:
        if _table_exists(conn, tbl) and not _has_column(conn, tbl, "user_id"):
            conn.execute(f"ALTER TABLE {tbl} RENAME TO {tbl}_v1")

    seed_interest_days = not _table_exists(conn, "watch_interest_days")
    conn.executescript(_MULTI_USER_TABLES_SQL)

    for tbl, cols in specs:
        v1 = f"{tbl}_v1"
        if _table_exists(conn, v1):
            conn.execute(f"INSERT OR IGNORE INTO {tbl} (user_id, {cols}) SELECT 1, {cols} FROM {v1}")
            conn.execute(f"DROP TABLE {v1}")

    if seed_interest_days:
        conn.execute(
            """
            INSERT OR IGNORE INTO watch_interest_days (user_id, bvid, day, played_at, weight)
            SELECT user_id, bvid, (first_watched_at + 28800) / 86400, first_watched_at, signal_weight
            FROM watch_events
            WHERE signal_weight >= 0.3 AND first_watched_at >= ?
            """,
            (int(time.time()) - 90 * 86400,),
        )

    if not _has_column(conn, "watch_interest_days", "completed_at"):
        conn.execute("ALTER TABLE watch_interest_days ADD COLUMN completed_at INTEGER NOT NULL DEFAULT 0")

    if not _has_column(conn, "watch_events", "resume_sec"):
        conn.execute("ALTER TABLE watch_events ADD COLUMN resume_sec INTEGER NOT NULL DEFAULT 0")

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS watch_page_resume (
            user_id    INTEGER NOT NULL,
            bvid       TEXT    NOT NULL,
            page       INTEGER NOT NULL DEFAULT 1,
            resume_sec INTEGER NOT NULL DEFAULT 0,
            updated_at INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (user_id, bvid, page)
        )
        """
    )

    for col_name, col_def in (
        ("pid_v2", "INTEGER NOT NULL DEFAULT 0"),
        ("pid_name_v2", "TEXT NOT NULL DEFAULT ''"),
        ("tid_v2", "INTEGER NOT NULL DEFAULT 0"),
        ("tname_v2", "TEXT NOT NULL DEFAULT ''"),
    ):
        if not _has_column(conn, "videos", col_name):
            conn.execute(f"ALTER TABLE videos ADD COLUMN {col_name} {col_def}")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_videos_tid_v2 ON videos(tid_v2)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_videos_pid_v2 ON videos(pid_v2)")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS partition_v2_catalog (
            tid_v2      INTEGER PRIMARY KEY,
            tname_v2    TEXT NOT NULL DEFAULT '',
            pid_v2      INTEGER NOT NULL DEFAULT 0,
            pid_name_v2 TEXT NOT NULL DEFAULT '',
            updated_at  INTEGER NOT NULL
        )
        """
    )

    now = int(time.time())
    if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
        default_pw = os.environ.get("SITE_ACCESS_PASSWORD") or "changeme_access_password"
        conn.execute(
            """
            INSERT INTO users (id, username, display_name, password_hash, is_admin, created_at)
            VALUES (1, 'admin', '主账号', ?, 1, ?)
            """,
            (generate_password_hash(default_pw), now),
        )
    conn.commit()


def _migrate_candidate_pool_locked(conn: sqlite3.Connection) -> None:
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        if not _has_column(conn, "candidate_pool", "user_id"):
            conn.execute("ALTER TABLE candidate_pool RENAME TO candidate_pool_legacy")
            conn.execute(_CANDIDATE_POOL_SCHEMA)
            conn.execute(
                f"""
                INSERT INTO candidate_pool (user_id, {_CANDIDATE_COLUMNS})
                SELECT CASE
                    WHEN seed_bvid = '' AND source_bucket IN
                        ('popular', 'ranking', 'weekly', 'zone_new', 'explore') THEN 0
                    ELSE -1
                END, {_CANDIDATE_COLUMNS}
                FROM candidate_pool_legacy
                """
            )
            conn.execute("DROP TABLE candidate_pool_legacy")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_pool_user_expiry ON candidate_pool(user_id, expires_at)"
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_pool_expiry ON candidate_pool(expires_at)")


def _get_conn() -> sqlite3.Connection:
    global _conn
    with _lock:
        if _conn is not None:
            return _conn
        _DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(_DB_PATH), check_same_thread=False, timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA temp_store=MEMORY")
        conn.execute("PRAGMA cache_size=-4000")
        conn.executescript(_SCHEMA_SQL)
        _migrate_multi_user_locked(conn)
        _migrate_candidate_pool_locked(conn)
        _purge_stale_candidates_locked(conn, int(time.time()))
        _bootstrap_legacy_locked(conn)
        _migrate_watch_weights_locked(conn)
        _conn = conn
        return conn


def _migrate_watch_weights_locked(conn: sqlite3.Connection) -> None:
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version >= 2:
            return
        rows = conn.execute(
            """
            SELECT w.user_id, w.bvid, w.last_watched_at, w.max_progress, w.dwell_sec,
                   COALESCE(v.duration, 0) AS duration
            FROM watch_events w LEFT JOIN videos v USING (bvid)
            """
        ).fetchall()
        if version == 0:
            conn.execute("UPDATE watch_interest_days SET weight = 0")
        for row in rows:
            uid, bvid, watched_at, progress, dwell, duration = row
            verified = min(progress, dwell / duration) if duration > 0 else 0.0
            weight = watch_interest_weight(verified, min(dwell, duration) if duration > 0 else dwell)
            conn.execute(
                "UPDATE watch_events SET signal_weight = ? WHERE user_id = ? AND bvid = ?",
                (weight, uid, bvid),
            )
            if weight:
                conn.execute(
                    """
                    INSERT INTO watch_interest_days (user_id, bvid, day, played_at, weight, completed_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(user_id, bvid, day) DO UPDATE SET
                        weight = MAX(weight, excluded.weight),
                        played_at = MAX(played_at, excluded.played_at),
                        completed_at = MAX(completed_at, excluded.completed_at)
                    """,
                    (uid, bvid, (watched_at + 28800) // 86400, watched_at, weight,
                     watched_at if version == 0 and verified >= 0.95 else 0),
                )
        conn.execute("PRAGMA user_version = 2")


def _bootstrap_legacy_locked(conn: sqlite3.Connection) -> None:
    now = int(time.time())
    vid_cnt = conn.execute("SELECT COUNT(*) FROM videos").fetchone()[0]
    watch_cnt = conn.execute("SELECT COUNT(*) FROM watch_events").fetchone()[0]
    if vid_cnt == 0 and watch_cnt == 0:
        if _LEGACY_WATCH_HISTORY.exists():
            try:
                items = json.loads(_LEGACY_WATCH_HISTORY.read_text(encoding="utf-8"))
                if isinstance(items, list):
                    for it in items:
                        if not isinstance(it, dict) or not it.get("bvid"):
                            continue
                        bvid = str(it["bvid"])
                        ts = int(it.get("ts") or now)
                        conn.execute(
                            """
                            INSERT OR IGNORE INTO videos
                            (bvid, title, pic, duration, author_id, author_name, views, pubdate, updated_at)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                bvid,
                                str(it.get("title") or bvid),
                                str(it.get("pic") or ""),
                                _parse_duration(it.get("duration")),
                                int(it.get("author_id") or 0),
                                str(it.get("author") or ""),
                                int(it.get("views") or 0),
                                int(it.get("published") or 0),
                                ts,
                            ),
                        )
                        conn.execute(
                            """
                            INSERT OR IGNORE INTO watch_events
                            (bvid, first_watched_at, last_watched_at, watch_count, dwell_sec, max_progress, signal_weight)
                            VALUES (?, ?, ?, 1, 60, 0.5, 1.0)
                            """,
                            (bvid, ts, ts),
                        )
            except Exception:
                pass
        if _LEGACY_SEEN_RCMD.exists():
            try:
                seen = json.loads(_LEGACY_SEEN_RCMD.read_text(encoding="utf-8"))
                if isinstance(seen, list):
                    for bv in seen[-300:]:
                        if isinstance(bv, str) and bv:
                            conn.execute(
                                """
                                INSERT OR IGNORE INTO impressions
                                (bvid, first_shown_at, last_shown_at, shown_count, clicked, last_reason)
                                VALUES (?, ?, ?, 1, 0, 'legacy')
                                """,
                                (bv, now - 3600, now - 3600),
                            )
            except Exception:
                pass
        conn.commit()


def _upsert_video_locked(conn: sqlite3.Connection, item: dict[str, Any], now: int) -> str | None:
    bvid = item.get("bvid")
    if not isinstance(bvid, str) or not bvid.startswith("BV"):
        return None
    title = str(item.get("title") or "").strip()
    if not title:
        return None
    owner = item.get("owner") if isinstance(item.get("owner"), dict) else {}
    stat = item.get("stat") if isinstance(item.get("stat"), dict) else {}
    author_id = int(item.get("author_id") or owner.get("mid") or 0)
    author_name = str(item.get("author") or owner.get("name") or "")
    pic = str(item.get("pic") or "")
    duration = _parse_duration(item.get("duration"))
    tid = int(item.get("tid") or 0)
    tname = str(item.get("tname") or "").strip()
    pid_v2 = int(item.get("pid_v2") or item.get("pidv2") or 0)
    pid_name_v2 = str(item.get("pid_name_v2") or item.get("pidnamev2") or "").strip()
    tid_v2 = int(item.get("tid_v2") or item.get("tidv2") or 0)
    tname_v2 = str(item.get("tname_v2") or item.get("tnamev2") or "").strip()
    views = int(item.get("views") or stat.get("view") or 0)
    danmaku = int(item.get("danmaku") or stat.get("danmaku") or 0)
    pubdate = int(item.get("pubdate") or item.get("published") or 0)

    if tid_v2 > 0:
        if pid_v2 <= 0 or not pid_name_v2 or not tname_v2:
            cat = conn.execute(
                "SELECT tname_v2, pid_v2, pid_name_v2 FROM partition_v2_catalog WHERE tid_v2 = ?",
                (tid_v2,),
            ).fetchone()
            if cat is not None:
                if pid_v2 <= 0:
                    pid_v2 = int(cat["pid_v2"] or 0)
                if not pid_name_v2:
                    pid_name_v2 = str(cat["pid_name_v2"] or "")
                if not tname_v2:
                    tname_v2 = str(cat["tname_v2"] or "")
        if (pid_v2 <= 0 or not pid_name_v2 or not tname_v2) and tid_v2 in TID_V2_BUILTIN:
            b_pid, b_pname, b_tname = TID_V2_BUILTIN[tid_v2]
            if pid_v2 <= 0:
                pid_v2 = b_pid
            if not pid_name_v2:
                pid_name_v2 = b_pname
            if not tname_v2:
                tname_v2 = b_tname
        if tname_v2 or pid_v2 > 0:
            conn.execute(
                """
                INSERT INTO partition_v2_catalog (tid_v2, tname_v2, pid_v2, pid_name_v2, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(tid_v2) DO UPDATE SET
                    tname_v2 = COALESCE(NULLIF(excluded.tname_v2, ''), partition_v2_catalog.tname_v2),
                    pid_v2 = CASE WHEN excluded.pid_v2 > 0 THEN excluded.pid_v2 ELSE partition_v2_catalog.pid_v2 END,
                    pid_name_v2 = COALESCE(NULLIF(excluded.pid_name_v2, ''), partition_v2_catalog.pid_name_v2),
                    updated_at = excluded.updated_at
                """,
                (tid_v2, tname_v2, pid_v2, pid_name_v2, now),
            )

    tags = item.get("tags")
    tags_json = "[]"
    if isinstance(tags, list) and tags:
        clean_tags = [str(t).strip() for t in tags if str(t).strip()][:12]
        if clean_tags:
            tags_json = json.dumps(clean_tags, ensure_ascii=False)

    existing = conn.execute(
        "SELECT title, tags_json, tid, tname, pid_v2, pid_name_v2, tid_v2, tname_v2 FROM videos WHERE bvid = ?",
        (bvid,),
    ).fetchone()
    if existing is None:
        conn.execute(
            """
            INSERT INTO videos
            (bvid, title, pic, duration, author_id, author_name, tid, tname,
             pid_v2, pid_name_v2, tid_v2, tname_v2, tags_json, views, danmaku, pubdate, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                bvid, title, pic, duration, author_id, author_name, tid, tname,
                pid_v2, pid_name_v2, tid_v2, tname_v2, tags_json, views, danmaku, pubdate, now,
            ),
        )
    else:
        final_tid = tid or existing["tid"]
        final_tname = tname or existing["tname"]
        final_pid_v2 = pid_v2 or existing["pid_v2"]
        final_pid_name_v2 = pid_name_v2 or existing["pid_name_v2"]
        final_tid_v2 = tid_v2 or existing["tid_v2"]
        final_tname_v2 = tname_v2 or existing["tname_v2"]
        final_tags = tags_json if tags_json != "[]" else existing["tags_json"]
        title_changed = existing["title"] != title
        conn.execute(
            """
            UPDATE videos
            SET title = ?, pic = COALESCE(NULLIF(?, ''), pic),
                duration = CASE WHEN ? > 0 THEN ? ELSE duration END,
                author_id = CASE WHEN ? > 0 THEN ? ELSE author_id END,
                author_name = COALESCE(NULLIF(?, ''), author_name),
                tid = ?, tname = ?,
                pid_v2 = ?, pid_name_v2 = ?, tid_v2 = ?, tname_v2 = ?,
                tags_json = ?,
                views = CASE WHEN ? > 0 THEN ? ELSE views END,
                danmaku = CASE WHEN ? > 0 THEN ? ELSE danmaku END,
                pubdate = CASE WHEN ? > 0 THEN ? ELSE pubdate END,
                embedding = CASE WHEN ? THEN NULL ELSE embedding END,
                updated_at = ?
            WHERE bvid = ?
            """,
            (
                title, pic, duration, duration, author_id, author_id, author_name,
                final_tid, final_tname, final_pid_v2, final_pid_name_v2, final_tid_v2, final_tname_v2,
                final_tags, views, views, danmaku, danmaku,
                pubdate, pubdate, 1 if title_changed else 0, now, bvid,
            ),
        )
    return bvid


def _purge_stale_candidates_locked(
    conn: sqlite3.Connection,
    now: int,
    *,
    max_age_sec: int | None = None,
    min_views: int = MIN_VIEWS_FLOOR,
) -> int:
    """Remove ineligible items from homepage candidate_pool."""
    cutoff = now - max(60, max_age_sec) if max_age_sec is not None else 1
    cur = conn.execute(
        """
        DELETE FROM candidate_pool
        WHERE source_bucket NOT IN ('related', 'zone_new', 'creator_update')
           AND bvid IN (
               SELECT bvid FROM videos
               WHERE pubdate <= 0 OR pubdate < ? OR views < ?
           )
        """,
        (cutoff, int(min_views)),
    )
    conn.commit()
    return int(cur.rowcount or 0)


def upsert_candidates_batch(
    items: list[dict[str, Any]],
    *,
    source_bucket: str,
    ttl_sec: int,
    user_id: int = 0,
    seed_bvid: str = "",
    seed_title: str = "",
    max_age_sec: int | None = None,
    min_views: int = MIN_VIEWS_FLOOR,
) -> int:
    """Insert or refresh candidate videos in a single transaction."""
    private = source_bucket in _PERSONAL_CANDIDATE_SOURCES
    if user_id < 0 or private != (user_id > 0) or (seed_bvid and not private):
        raise ValueError("Candidate source does not match its account scope")
    if not items:
        return 0
    now = int(time.time())
    cutoff = now - max(60, max_age_sec) if max_age_sec is not None else 1
    expires_at = now + max(60, int(ttl_sec))
    count = 0
    with _lock:
        conn = _get_conn()
        if private and conn.execute("SELECT 1 FROM users WHERE id = ?", (user_id,)).fetchone() is None:
            return 0
        for item in items:
            if not isinstance(item, dict):
                continue
            stat = item.get("stat") if isinstance(item.get("stat"), dict) else {}
            pubdate = int(item.get("pubdate") or item.get("published") or item.get("created") or 0)
            views = int(item.get("views") or stat.get("view") or item.get("play") or 0)
            if source_bucket not in ("related", "zone_new") and (
                pubdate <= 0 or pubdate < cutoff or views < min_views
            ):
                continue
            if source_bucket == "zone_new" and pubdate <= 0:
                continue
            bvid = _upsert_video_locked(conn, item, now)
            if not bvid:
                continue
            existing = conn.execute(
                "SELECT source_bucket, seed_bvid, seed_count FROM candidate_pool WHERE user_id = ? AND bvid = ?",
                (user_id, bvid),
            ).fetchone()
            if existing is None:
                conn.execute(
                    """
                    INSERT INTO candidate_pool
                    (user_id, bvid, source_bucket, seed_bvid, seed_title, seed_count, fetched_at, expires_at)
                    VALUES (?, ?, ?, ?, ?, 1, ?, ?)
                    """,
                    (user_id, bvid, source_bucket, seed_bvid, seed_title[:80], now, expires_at),
                )
            else:
                new_bucket = source_bucket if source_bucket == "related" else existing["source_bucket"]
                bump = 1 if (seed_bvid and seed_bvid != existing["seed_bvid"]) else 0
                conn.execute(
                    """
                    UPDATE candidate_pool
                    SET source_bucket = ?,
                        seed_bvid = CASE WHEN ? != '' THEN ? ELSE seed_bvid END,
                        seed_title = CASE WHEN ? != '' THEN ? ELSE seed_title END,
                        seed_count = seed_count + ?,
                        fetched_at = ?,
                        expires_at = MAX(expires_at, ?)
                    WHERE user_id = ? AND bvid = ?
                    """,
                    (new_bucket, seed_bvid, seed_bvid, seed_title, seed_title[:80], bump, now, expires_at, user_id, bvid),
                )
            count += 1
        conn.commit()
    return count


