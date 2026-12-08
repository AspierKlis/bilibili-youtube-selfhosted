"""SQLite connection, schema migration, and candidate repository."""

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

_DATA_DIR = Path(os.environ.get("DATA_DIR", "/data"))
_DB_PATH = _DATA_DIR / "reco.db"

GLOBAL_USER = "__global__"
LEGACY_OWNER = "owner"

CANDIDATE_TTL_SEC = 14 * 86400
MAX_HOME_AGE_SEC = 14 * 86400
MIN_VIEWS_FLOOR = 5000
CREATOR_FRESH_SEC = 7 * 86400
TOPIC_MIN_WATCH_WEIGHT = 0.5
WATCH_TIME_START_SEC = 5 * 60


def watch_interest_weight(progress: float, played_sec: int) -> float:
    progress_weight = max(0.0, min(1.0, (float(progress) - 0.5) * 2))
    seconds = max(0, int(played_sec))
    if seconds <= 5 * 60:
        time_weight = 0.0
    elif seconds <= 15 * 60:
        time_weight = (seconds - 5 * 60) / (10 * 60) * 0.5
    elif seconds <= 25 * 60:
        time_weight = 0.5 + (seconds - 15 * 60) / (10 * 60) * 0.25
    else:
        time_weight = min(1.0, 0.75 + (seconds - 25 * 60) / (10 * 60) * 0.25)
    return max(progress_weight, time_weight)

_lock = threading.RLock()
_conn: sqlite3.Connection | None = None

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS videos (
    video_id       TEXT PRIMARY KEY,
    title          TEXT NOT NULL,
    author         TEXT NOT NULL DEFAULT '',
    author_id      TEXT NOT NULL DEFAULT '',
    genre          TEXT NOT NULL DEFAULT '',
    keywords_json  TEXT NOT NULL DEFAULT '[]',
    duration       INTEGER NOT NULL DEFAULT 0,
    views          INTEGER NOT NULL DEFAULT 0,
    published      INTEGER NOT NULL DEFAULT 0,
    live_now       INTEGER NOT NULL DEFAULT 0,
    thumbnail      TEXT NOT NULL DEFAULT '',
    embedding      BLOB,
    embed_model    TEXT NOT NULL DEFAULT '',
    updated_at     INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_videos_author ON videos(author_id);
CREATE INDEX IF NOT EXISTS idx_videos_genre  ON videos(genre);
CREATE INDEX IF NOT EXISTS idx_videos_unembedded ON videos(updated_at DESC) WHERE embedding IS NULL;

CREATE TABLE IF NOT EXISTS watch_events (
    user_id           TEXT NOT NULL,
    video_id          TEXT NOT NULL,
    author_id         TEXT NOT NULL DEFAULT '',
    author_name       TEXT NOT NULL DEFAULT '',
    genre             TEXT NOT NULL DEFAULT '',
    first_watched_at  INTEGER NOT NULL,
    last_watched_at   INTEGER NOT NULL,
    watch_count       INTEGER NOT NULL DEFAULT 1,
    dwell_sec         INTEGER NOT NULL DEFAULT 0,
    max_progress      REAL    NOT NULL DEFAULT 0.0,
    signal_weight     REAL    NOT NULL DEFAULT 0.15,
    completed_at      INTEGER NOT NULL DEFAULT 0,
    muted_from_recsys INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, video_id)
);
CREATE INDEX IF NOT EXISTS idx_watch_recent ON watch_events(user_id, last_watched_at DESC);

CREATE TABLE IF NOT EXISTS channel_watches (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     TEXT NOT NULL,
    author_id   TEXT NOT NULL,
    author_name TEXT NOT NULL DEFAULT '',
    video_id    TEXT NOT NULL DEFAULT '',
    weight      REAL NOT NULL DEFAULT 0.35,
    watched_at  INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_cw_author ON channel_watches(user_id, author_id, watched_at DESC);
CREATE INDEX IF NOT EXISTS idx_cw_video  ON channel_watches(user_id, author_id, video_id, watched_at DESC);

CREATE TABLE IF NOT EXISTS nas_history (
    user_id      TEXT NOT NULL,
    video_id     TEXT NOT NULL,
    title        TEXT NOT NULL DEFAULT '',
    author       TEXT NOT NULL DEFAULT '',
    author_id    TEXT NOT NULL DEFAULT '',
    duration     INTEGER NOT NULL DEFAULT 0,
    views        INTEGER NOT NULL DEFAULT 0,
    published    INTEGER NOT NULL DEFAULT 0,
    thumbnail    TEXT NOT NULL DEFAULT '',
    watched_at   INTEGER NOT NULL,
    progress_sec INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, video_id)
);
CREATE INDEX IF NOT EXISTS idx_nas_hist_ts ON nas_history(user_id, watched_at DESC);

CREATE TABLE IF NOT EXISTS user_kv (
    user_id    TEXT NOT NULL,
    k          TEXT NOT NULL,
    v          TEXT NOT NULL,
    updated_at INTEGER NOT NULL,
    PRIMARY KEY (user_id, k)
);

CREATE TABLE IF NOT EXISTS user_favourites (
    user_id    TEXT NOT NULL,
    channel_id TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    PRIMARY KEY (user_id, channel_id)
);
CREATE INDEX IF NOT EXISTS idx_ufav_ts ON user_favourites(user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS fav_folders (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    TEXT NOT NULL,
    title      TEXT NOT NULL,
    is_default INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL,
    UNIQUE(user_id, title)
);
CREATE INDEX IF NOT EXISTS idx_fav_folders_user ON fav_folders(user_id, is_default DESC, id ASC);

CREATE TABLE IF NOT EXISTS fav_items (
    user_id    TEXT NOT NULL,
    folder_id  INTEGER NOT NULL,
    video_id   TEXT NOT NULL,
    title      TEXT NOT NULL DEFAULT '',
    thumbnail  TEXT NOT NULL DEFAULT '',
    duration   INTEGER NOT NULL DEFAULT 0,
    author     TEXT NOT NULL DEFAULT '',
    author_id  TEXT NOT NULL DEFAULT '',
    views      INTEGER NOT NULL DEFAULT 0,
    published  INTEGER NOT NULL DEFAULT 0,
    added_at   INTEGER NOT NULL,
    PRIMARY KEY (user_id, folder_id, video_id)
);
CREATE INDEX IF NOT EXISTS idx_fav_items_folder ON fav_items(user_id, folder_id, added_at DESC);

CREATE TABLE IF NOT EXISTS impressions (
    user_id        TEXT NOT NULL,
    video_id       TEXT NOT NULL,
    first_shown_at INTEGER NOT NULL,
    last_shown_at  INTEGER NOT NULL,
    shown_count    INTEGER NOT NULL DEFAULT 1,
    clicked        INTEGER NOT NULL DEFAULT 0,
    last_reason    TEXT    NOT NULL DEFAULT '',
    PRIMARY KEY (user_id, video_id)
);
CREATE INDEX IF NOT EXISTS idx_imp_last_shown ON impressions(user_id, last_shown_at);

CREATE TABLE IF NOT EXISTS feedback (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      TEXT NOT NULL,
    target_type  TEXT NOT NULL,
    target_key   TEXT NOT NULL,
    target_label TEXT NOT NULL DEFAULT '',
    action       TEXT NOT NULL,
    strength     REAL NOT NULL DEFAULT 1.0,
    created_at   INTEGER NOT NULL,
    expires_at   INTEGER,
    UNIQUE(user_id, target_type, target_key, action)
);
CREATE INDEX IF NOT EXISTS idx_fb_lookup ON feedback(user_id, target_type, target_key);

CREATE TABLE IF NOT EXISTS candidate_pool (
    user_id       TEXT NOT NULL,
    video_id      TEXT NOT NULL,
    source_bucket TEXT NOT NULL,
    seed_video_id TEXT NOT NULL DEFAULT '',
    seed_title    TEXT NOT NULL DEFAULT '',
    seed_count    INTEGER NOT NULL DEFAULT 1,
    fetched_at    INTEGER NOT NULL,
    expires_at    INTEGER NOT NULL,
    PRIMARY KEY (user_id, video_id)
);
CREATE INDEX IF NOT EXISTS idx_pool_bucket ON candidate_pool(user_id, source_bucket, expires_at);

CREATE TABLE IF NOT EXISTS arm_stats (
    user_id    TEXT NOT NULL,
    arm_key    TEXT NOT NULL,
    alpha      REAL NOT NULL DEFAULT 1.5,
    beta       REAL NOT NULL DEFAULT 1.5,
    updated_at INTEGER NOT NULL,
    PRIMARY KEY (user_id, arm_key)
);

CREATE TABLE IF NOT EXISTS user_prefs (
    user_id    TEXT NOT NULL,
    key        TEXT NOT NULL,
    value      TEXT NOT NULL,
    updated_at INTEGER NOT NULL,
    PRIMARY KEY (user_id, key)
);

CREATE TABLE IF NOT EXISTS user_keywords (
    user_id    TEXT NOT NULL,
    keyword    TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    PRIMARY KEY (user_id, keyword)
);

CREATE TABLE IF NOT EXISTS home_feedback_events (
    user_id TEXT NOT NULL,
    feedback_id INTEGER NOT NULL,
    event_id INTEGER NOT NULL,
    PRIMARY KEY (user_id, feedback_id, event_id)
);
CREATE INDEX IF NOT EXISTS idx_home_feedback_event ON home_feedback_events(user_id, event_id);

CREATE TABLE IF NOT EXISTS home_feed_state (
    user_id TEXT PRIMARY KEY,
    revision INTEGER NOT NULL,
    current_id TEXT,
    previous_id TEXT
);
CREATE TABLE IF NOT EXISTS home_feed_batches (
    user_id TEXT NOT NULL,
    batch_id TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    PRIMARY KEY (user_id, batch_id)
);
CREATE TABLE IF NOT EXISTS home_feed_delivered (
    user_id TEXT NOT NULL,
    video_id TEXT NOT NULL,
    PRIMARY KEY (user_id, video_id)
);
CREATE TABLE IF NOT EXISTS home_feed_operations (
    user_id TEXT NOT NULL,
    operation_id TEXT NOT NULL,
    action TEXT NOT NULL,
    expected_revision INTEGER NOT NULL,
    result_revision INTEGER NOT NULL,
    PRIMARY KEY (user_id, operation_id)
);

CREATE TABLE IF NOT EXISTS bandit_slates (
    slate_id        TEXT PRIMARY KEY,
    user_id         TEXT NOT NULL,
    shared_json     TEXT NOT NULL,
    candidates_json TEXT NOT NULL,
    created_at      INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_bandit_slates_ts ON bandit_slates(created_at);

CREATE TABLE IF NOT EXISTS bandit_events (
    event_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         TEXT    NOT NULL,
    slate_id        TEXT    NOT NULL,
    video_id        TEXT    NOT NULL,
    domain          TEXT    NOT NULL DEFAULT 'other',
    genre           TEXT    NOT NULL DEFAULT '',
    views           INTEGER NOT NULL DEFAULT 0,
    published       INTEGER NOT NULL DEFAULT 0,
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
CREATE INDEX IF NOT EXISTS idx_bandit_user_vid ON bandit_events(user_id, video_id, served_at DESC);
CREATE INDEX IF NOT EXISTS idx_bandit_user_head ON bandit_events(user_id, event_id DESC) WHERE slate_pos < 2;
"""


def normalize_user(user_id: str | None) -> str:
    u = str(user_id or "").strip().lower()
    if not u:
        raise ValueError("user_id is required")
    return u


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


def dot_vec(a: array | tuple[float, ...] | list[float] | None, b: array | tuple[float, ...] | list[float] | None) -> float:
    """Cosine similarity for pre-normalized vectors (C-speed math.sumprod)."""
    if a is None or b is None or len(a) != len(b):
        return 0.0
    return float(math.sumprod(a, b))


def _parse_int(val: Any, default: int = 0) -> int:
    if isinstance(val, bool):
        return default
    if isinstance(val, (int, float)):
        return max(0, int(val))
    if isinstance(val, str):
        s = val.strip()
        if s.isdigit():
            return int(s)
    return default


def _migrate_legacy_to_multiuser_locked(conn: sqlite3.Connection) -> None:
    """Migrate single-user v1 schema rows atomically into user_id = LEGACY_OWNER."""
    has_watch = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='watch_events'"
    ).fetchone()
    if not has_watch:
        return
    cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(watch_events)").fetchall()}
    if "user_id" in cols:
        return

    legacy_tables = (
        "watch_events",
        "channel_watches",
        "nas_history",
        "impressions",
        "feedback",
        "candidate_pool",
        "arm_stats",
        "user_prefs",
    )
    existing_legacy: list[str] = []
    for tbl in legacy_tables:
        if conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (tbl,)
        ).fetchone():
            conn.execute(f"ALTER TABLE {tbl} RENAME TO {tbl}_legacy_v1")
            existing_legacy.append(tbl)

    conn.executescript(_SCHEMA_SQL)

    if "watch_events" in existing_legacy:
        conn.execute(
            """
            INSERT OR IGNORE INTO watch_events
            (user_id, video_id, author_id, author_name, genre, first_watched_at, last_watched_at,
             watch_count, dwell_sec, max_progress, signal_weight, muted_from_recsys)
            SELECT ?, video_id, author_id, author_name, genre, first_watched_at, last_watched_at,
                   watch_count, dwell_sec, max_progress, signal_weight, muted_from_recsys
            FROM watch_events_legacy_v1
            """,
            (LEGACY_OWNER,),
        )
    if "channel_watches" in existing_legacy:
        conn.execute(
            """
            INSERT INTO channel_watches (user_id, author_id, author_name, video_id, weight, watched_at)
            SELECT ?, author_id, author_name, video_id, weight, watched_at
            FROM channel_watches_legacy_v1
            """,
            (LEGACY_OWNER,),
        )
    if "nas_history" in existing_legacy:
        conn.execute(
            """
            INSERT OR IGNORE INTO nas_history
            (user_id, video_id, title, author, author_id, duration, views, published, thumbnail, watched_at)
            SELECT ?, video_id, title, author, author_id, duration, views, published, thumbnail, watched_at
            FROM nas_history_legacy_v1
            """,
            (LEGACY_OWNER,),
        )
    if "impressions" in existing_legacy:
        conn.execute(
            """
            INSERT OR IGNORE INTO impressions
            (user_id, video_id, first_shown_at, last_shown_at, shown_count, clicked, last_reason)
            SELECT ?, video_id, first_shown_at, last_shown_at, shown_count, clicked, last_reason
            FROM impressions_legacy_v1
            """,
            (LEGACY_OWNER,),
        )
    if "feedback" in existing_legacy:
        conn.execute(
            """
            INSERT OR IGNORE INTO feedback
            (user_id, target_type, target_key, target_label, action, strength, created_at, expires_at)
            SELECT ?, target_type, target_key, target_label, action, strength, created_at, expires_at
            FROM feedback_legacy_v1
            """,
            (LEGACY_OWNER,),
        )
    if "candidate_pool" in existing_legacy:
        conn.execute(
            """
            INSERT OR IGNORE INTO candidate_pool
            (user_id, video_id, source_bucket, seed_video_id, seed_title, seed_count, fetched_at, expires_at)
            SELECT CASE WHEN source_bucket = 'explore' THEN ? ELSE ? END,
                   video_id, source_bucket, seed_video_id, seed_title, seed_count, fetched_at, expires_at
            FROM candidate_pool_legacy_v1
            """,
            (GLOBAL_USER, LEGACY_OWNER),
        )
    if "arm_stats" in existing_legacy:
        conn.execute(
            """
            INSERT OR IGNORE INTO arm_stats (user_id, arm_key, alpha, beta, updated_at)
            SELECT ?, arm_key, alpha, beta, updated_at FROM arm_stats_legacy_v1
            """,
            (LEGACY_OWNER,),
        )
    if "user_prefs" in existing_legacy:
        conn.execute(
            """
            INSERT OR IGNORE INTO user_prefs (user_id, key, value, updated_at)
            SELECT ?, key, value, updated_at FROM user_prefs_legacy_v1
            """,
            (LEGACY_OWNER,),
        )

    kw_file = _DATA_DIR / "blocked_keywords.json"
    if kw_file.exists():
        try:
            raw = json.loads(kw_file.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                now = int(time.time())
                for kw in raw:
                    s = str(kw).strip()
                    if s:
                        conn.execute(
                            "INSERT OR IGNORE INTO user_keywords (user_id, keyword, created_at) VALUES (?, ?, ?)",
                            (LEGACY_OWNER, s, now),
                        )
        except Exception:
            pass

    for tbl in existing_legacy:
        conn.execute(f"DROP TABLE IF EXISTS {tbl}_legacy_v1")
    conn.commit()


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
        _migrate_legacy_to_multiuser_locked(conn)
        conn.executescript(_SCHEMA_SQL)
        hist_cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(nas_history)").fetchall()}
        if hist_cols and "progress_sec" not in hist_cols:
            conn.execute("ALTER TABLE nas_history ADD COLUMN progress_sec INTEGER NOT NULL DEFAULT 0")
        watch_cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(watch_events)").fetchall()}
        if watch_cols and "completed_at" not in watch_cols:
            conn.execute("ALTER TABLE watch_events ADD COLUMN completed_at INTEGER NOT NULL DEFAULT 0")
        _backfill_watch_weights_locked(conn)
        _purge_stale_candidates_locked(conn, int(time.time()))
        conn.commit()
        _conn = conn
        return conn


def _backfill_watch_weights_locked(conn: sqlite3.Connection) -> None:
    rows = conn.execute(
        """
        SELECT w.user_id, w.video_id, w.max_progress, w.dwell_sec, v.duration,
               w.last_watched_at
        FROM watch_events w LEFT JOIN videos v USING (video_id)
        """
    ).fetchall()
    for row in rows:
        duration = int(row["duration"] or 0)
        progress = float(row["max_progress"] or 0)
        dwell = min(int(row["dwell_sec"] or 0), duration) if duration else int(row["dwell_sec"] or 0)
        verified = min(progress, dwell / duration) if duration else progress
        weight = watch_interest_weight(verified, dwell)
        completed = int(row["last_watched_at"] or 0) if verified >= 0.95 else 0
        conn.execute(
            "UPDATE watch_events SET signal_weight = MAX(signal_weight, ?), completed_at = MAX(completed_at, ?) WHERE user_id = ? AND video_id = ?",
            (weight, completed, row["user_id"], row["video_id"]),
        )
    conn.commit()


def _extract_thumbnail(item: dict[str, Any], video_id: str) -> str:
    thumbs = item.get("videoThumbnails")
    if isinstance(thumbs, list):
        for q in ("hqdefault", "medium", "sddefault", "maxresdefault"):
            for t in thumbs:
                if isinstance(t, dict) and t.get("quality") == q and t.get("url"):
                    url = str(t["url"])
                    if "/vi/" in url:
                        return url[url.index("/vi/") :]
                    return url
    pic = str(item.get("thumbnail") or "").strip()
    if pic:
        return pic
    return f"/vi/{video_id}/hqdefault.jpg"


def _upsert_video_locked(conn: sqlite3.Connection, item: dict[str, Any], now: int) -> str | None:
    video_id = str(item.get("videoId") or item.get("video_id") or "").strip()
    if not video_id or len(video_id) < 6 or len(video_id) > 20:
        return None
    title = str(item.get("title") or "").strip()
    if not title:
        return None
    author = str(item.get("author") or item.get("author_name") or "").strip()
    author_id = str(item.get("authorId") or item.get("author_id") or "").strip()
    genre = str(item.get("genre") or "").strip()
    duration = _parse_int(item.get("lengthSeconds") if "lengthSeconds" in item else item.get("duration"))
    views = _parse_int(item.get("viewCount") if "viewCount" in item else item.get("views"))
    published = _parse_int(item.get("published"))
    live_now = 1 if item.get("liveNow") else 0
    thumbnail = _extract_thumbnail(item, video_id)

    kw_raw = item.get("keywords")
    kw_json = "[]"
    if isinstance(kw_raw, list) and kw_raw:
        clean_kw = [str(k).strip() for k in kw_raw if str(k).strip()][:12]
        if clean_kw:
            kw_json = json.dumps(clean_kw, ensure_ascii=False)

    existing = conn.execute(
        "SELECT title, keywords_json, genre, author_id, author FROM videos WHERE video_id = ?",
        (video_id,),
    ).fetchone()
    if existing is None:
        conn.execute(
            """
            INSERT INTO videos
            (video_id, title, author, author_id, genre, keywords_json, duration, views, published, live_now, thumbnail, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (video_id, title, author, author_id, genre, kw_json, duration, views, published, live_now, thumbnail, now),
        )
    else:
        final_genre = genre or existing["genre"]
        final_kw = kw_json if kw_json != "[]" else existing["keywords_json"]
        final_aid = author_id or existing["author_id"]
        final_author = author or existing["author"]
        title_changed = existing["title"] != title
        conn.execute(
            """
            UPDATE videos
            SET title = ?,
                author = ?,
                author_id = ?,
                genre = ?,
                keywords_json = ?,
                duration = CASE WHEN ? > 0 THEN ? ELSE duration END,
                views = CASE WHEN ? > 0 THEN ? ELSE views END,
                published = CASE WHEN ? > 0 THEN ? ELSE published END,
                live_now = ?,
                thumbnail = COALESCE(NULLIF(?, ''), thumbnail),
                embedding = CASE WHEN ? THEN NULL ELSE embedding END,
                updated_at = ?
            WHERE video_id = ?
            """,
            (
                title, final_author, final_aid, final_genre, final_kw,
                duration, duration, views, views, published, published,
                live_now, thumbnail, 1 if title_changed else 0, now, video_id,
            ),
        )
    return video_id


def _purge_stale_candidates_locked(
    conn: sqlite3.Connection,
    now: int,
    *,
    max_age_sec: int = MAX_HOME_AGE_SEC,
    min_views: int = MIN_VIEWS_FLOOR,
) -> int:
    cutoff = now - max(60, int(max_age_sec))
    cur = conn.execute(
        """
        DELETE FROM candidate_pool
        WHERE source_bucket <> 'related'
           AND video_id IN (
               SELECT video_id FROM videos
               WHERE published <= 0 OR published < ? OR views < ?
           )
        """,
        (cutoff, int(min_views)),
    )
    if cur.rowcount:
        conn.commit()
    return int(cur.rowcount or 0)


def upsert_candidates_batch(
    items: list[dict[str, Any]],
    *,
    user_id: str,
    source_bucket: str,
    ttl_sec: int,
    seed_video_id: str = "",
    seed_title: str = "",
    max_age_sec: int = MAX_HOME_AGE_SEC,
    min_views: int = MIN_VIEWS_FLOOR,
) -> int:
    """Insert or refresh fresh high-view candidate videos scoped to `user_id`."""
    if not items:
        return 0
    uid = GLOBAL_USER if user_id == GLOBAL_USER else normalize_user(user_id)
    now = int(time.time())
    cutoff = now - max(60, int(max_age_sec))
    expires_at = now + max(60, int(ttl_sec))
    count = 0
    with _lock:
        conn = _get_conn()
        for item in items:
            if not isinstance(item, dict):
                continue
            pub = _parse_int(item.get("published"))
            views = _parse_int(item.get("viewCount") or item.get("views"))
            if source_bucket != 'related' and (pub <= 0 or pub < cutoff or views < min_views):
                continue
            video_id = _upsert_video_locked(conn, item, now)
            if not video_id:
                continue
            existing = conn.execute(
                "SELECT source_bucket, seed_video_id, seed_count FROM candidate_pool WHERE user_id = ? AND video_id = ?",
                (uid, video_id),
            ).fetchone()
            if existing is None:
                conn.execute(
                    """
                    INSERT INTO candidate_pool
                    (user_id, video_id, source_bucket, seed_video_id, seed_title, seed_count, fetched_at, expires_at)
                    VALUES (?, ?, ?, ?, ?, 1, ?, ?)
                    """,
                    (uid, video_id, source_bucket, seed_video_id, seed_title[:80], now, expires_at),
                )
            else:
                rank = {"related": 3, "subs": 2, "explore": 1}
                old_b = existing["source_bucket"]
                new_bucket = source_bucket if rank.get(source_bucket, 1) >= rank.get(old_b, 1) else old_b
                bump = 1 if (seed_video_id and seed_video_id != existing["seed_video_id"]) else 0
                conn.execute(
                    """
                    UPDATE candidate_pool
                    SET source_bucket = ?,
                        seed_video_id = CASE WHEN ? != '' THEN ? ELSE seed_video_id END,
                        seed_title = CASE WHEN ? != '' THEN ? ELSE seed_title END,
                        seed_count = seed_count + ?,
                        fetched_at = ?,
                        expires_at = MAX(expires_at, ?)
                    WHERE user_id = ? AND video_id = ?
                    """,
                    (
                        new_bucket,
                        seed_video_id,
                        seed_video_id,
                        seed_title[:80],
                        seed_title[:80],
                        bump,
                        now,
                        expires_at,
                        uid,
                        video_id,
                    ),
                )
            count += 1
        conn.commit()
    return count


def _touch_channel_watch_locked(
    conn: sqlite3.Connection,
    uid: str,
    author_id: str,
    author_name: str,
    video_id: str,
    weight: float,
    now: int,
) -> None:
    if not author_id:
        return
    recent = conn.execute(
        """
        SELECT id, weight FROM channel_watches
        WHERE user_id = ? AND author_id = ? AND video_id = ? AND watched_at >= ?
        ORDER BY watched_at DESC LIMIT 1
        """,
        (uid, author_id, video_id, now - 1800),
    ).fetchone()
    if recent is None:
        conn.execute(
            """
            INSERT INTO channel_watches (user_id, author_id, author_name, video_id, weight, watched_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (uid, author_id, author_name, video_id, weight, now),
        )
    else:
        new_w = max(float(recent["weight"] or 0.0), weight)
        conn.execute(
            """
            UPDATE channel_watches
            SET weight = ?, watched_at = ?, author_name = COALESCE(NULLIF(?, ''), author_name)
            WHERE id = ? AND user_id = ?
            """,
            (new_w, now, author_name, int(recent["id"]), uid),
        )


def _record_nas_history_locked(
    conn: sqlite3.Connection,
    uid: str,
    item: dict[str, Any],
    video_id: str,
    now: int,
) -> None:
    title = str(item.get("title") or video_id).strip()
    author = str(item.get("author") or item.get("author_name") or "").strip()
    author_id = str(item.get("authorId") or item.get("author_id") or "").strip()
    duration = _parse_int(item.get("lengthSeconds") if "lengthSeconds" in item else item.get("duration"))
    views = _parse_int(item.get("viewCount") if "viewCount" in item else item.get("views"))
    published = _parse_int(item.get("published"))
    thumbnail = _extract_thumbnail(item, video_id)
    conn.execute(
        """
        INSERT INTO nas_history (user_id, video_id, title, author, author_id, duration, views, published, thumbnail, watched_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(user_id, video_id) DO UPDATE SET
            title = COALESCE(NULLIF(excluded.title, ''), nas_history.title),
            author = COALESCE(NULLIF(excluded.author, ''), nas_history.author),
            author_id = COALESCE(NULLIF(excluded.author_id, ''), nas_history.author_id),
            duration = CASE WHEN excluded.duration > 0 THEN excluded.duration ELSE nas_history.duration END,
            views = CASE WHEN excluded.views > 0 THEN excluded.views ELSE nas_history.views END,
            published = CASE WHEN excluded.published > 0 THEN excluded.published ELSE nas_history.published END,
            thumbnail = COALESCE(NULLIF(excluded.thumbnail, ''), nas_history.thumbnail),
            watched_at = excluded.watched_at
        """,
        (uid, video_id, title, author, author_id, duration, views, published, thumbnail, now),
    )
    conn.execute(
        """
        DELETE FROM nas_history
        WHERE user_id = ? AND video_id NOT IN (
            SELECT video_id FROM nas_history WHERE user_id = ? ORDER BY watched_at DESC LIMIT 120
        )
        """,
        (uid, uid),
    )


