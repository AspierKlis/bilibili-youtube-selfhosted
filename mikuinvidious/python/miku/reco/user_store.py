"""Per-user history, favorites, and following repositories."""

from __future__ import annotations

import sqlite3
import time
from typing import Any

from .bandit import record_bandit_feedback
from .db import _get_conn, _lock

# ---------------------------------------------------------------------------
# Per-user local NAS favorites (completely isolated per user_id)
# ---------------------------------------------------------------------------


def _ensure_default_fav_folder_locked(conn: sqlite3.Connection, uid: int, now: int) -> int:
    row = conn.execute(
        "SELECT id FROM fav_folders WHERE user_id = ? ORDER BY is_default DESC, id ASC LIMIT 1",
        (uid,),
    ).fetchone()
    if row is not None:
        return int(row["id"])
    cur = conn.execute(
        "INSERT INTO fav_folders (user_id, title, is_default, privacy, created_at) VALUES (?, ?, 1, 0, ?)",
        (uid, "默认收藏夹", now),
    )
    return int(cur.lastrowid)


def list_user_fav_folders(user_id: int, *, bvid: str | None = None) -> list[dict[str, Any]]:
    """Return all local favorite folders for user_id, optionally marking whether bvid is saved."""
    uid = int(user_id)
    now = int(time.time())
    with _lock:
        conn = _get_conn()
        _ensure_default_fav_folder_locked(conn, uid, now)
        conn.commit()
        rows = conn.execute(
            """
            SELECT f.id, f.title, f.is_default, f.privacy,
                   (SELECT COUNT(*) FROM fav_items i WHERE i.user_id = f.user_id AND i.folder_id = f.id) AS media_count
            FROM fav_folders f
            WHERE f.user_id = ?
            ORDER BY f.is_default DESC, f.id ASC
            """,
            (uid,),
        ).fetchall()
        checked_ids: set[int] = set()
        if bvid:
            checked_ids = {
                int(r["folder_id"])
                for r in conn.execute(
                    "SELECT folder_id FROM fav_items WHERE user_id = ? AND bvid = ?",
                    (uid, bvid),
                ).fetchall()
            }
        return [
            {
                "id": int(r["id"]),
                "title": r["title"],
                "media_count": int(r["media_count"] or 0),
                "fav_state": 1 if int(r["id"]) in checked_ids else 0,
            }
            for r in rows
        ]


def create_user_fav_folder(user_id: int, title: str, privacy: int = 0) -> dict[str, Any]:
    """Create a local favorite folder for user_id (or return existing one with same title)."""
    uid = int(user_id)
    clean_title = (title or "").strip()[:40]
    if not clean_title:
        raise ValueError("收藏夹名称不能为空")
    now = int(time.time())
    with _lock:
        conn = _get_conn()
        existing = conn.execute(
            "SELECT id, title FROM fav_folders WHERE user_id = ? AND title = ?",
            (uid, clean_title),
        ).fetchone()
        if existing is not None:
            cnt = conn.execute(
                "SELECT COUNT(*) AS c FROM fav_items WHERE user_id = ? AND folder_id = ?",
                (uid, int(existing["id"])),
            ).fetchone()["c"]
            return {"id": int(existing["id"]), "title": existing["title"], "media_count": int(cnt or 0)}
        cur = conn.execute(
            "INSERT INTO fav_folders (user_id, title, is_default, privacy, created_at) VALUES (?, ?, 0, ?, ?)",
            (uid, clean_title, 1 if privacy else 0, now),
        )
        conn.commit()
        return {"id": int(cur.lastrowid), "title": clean_title, "media_count": 0}


def deal_user_fav_resource(
    user_id: int,
    bvid: str,
    video_meta: dict[str, Any] | None = None,
    *,
    add_ids: list[int] | None = None,
    del_ids: list[int] | None = None,
) -> None:
    """Add or remove bvid across user_id's local favorite folders."""
    uid = int(user_id)
    bv = (bvid or "").strip()
    if not bv:
        return
    now = int(time.time())
    with _lock:
        conn = _get_conn()
        owned = {
            int(r["id"])
            for r in conn.execute("SELECT id FROM fav_folders WHERE user_id = ?", (uid,)).fetchall()
        }
        meta = dict(video_meta or {})
        if not meta.get("title"):
            vrow = conn.execute(
                "SELECT title, pic, duration, author_name, author_id, views, pubdate FROM videos WHERE bvid = ?",
                (bv,),
            ).fetchone()
            if vrow is not None:
                meta = {
                    "title": vrow["title"] or "",
                    "pic": vrow["pic"] or "",
                    "duration": int(vrow["duration"] or 0),
                    "author": vrow["author_name"] or "",
                    "author_id": int(vrow["author_id"] or 0),
                    "views": int(vrow["views"] or 0),
                    "published": int(vrow["pubdate"] or 0),
                }
        for fid in add_ids or []:
            fid_int = int(fid)
            if fid_int not in owned:
                continue
            conn.execute(
                """
                INSERT INTO fav_items (user_id, folder_id, bvid, title, pic, duration, author, author_id, views, published, added_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id, folder_id, bvid) DO UPDATE SET
                    title = CASE WHEN excluded.title != '' THEN excluded.title ELSE fav_items.title END,
                    pic = CASE WHEN excluded.pic != '' THEN excluded.pic ELSE fav_items.pic END,
                    added_at = excluded.added_at
                """,
                (
                    uid,
                    fid_int,
                    bv,
                    str(meta.get("title") or bv),
                    str(meta.get("pic") or ""),
                    int(meta.get("duration") or 0),
                    str(meta.get("author") or ""),
                    int(meta.get("author_id") or 0),
                    int(meta.get("views") or 0),
                    int(meta.get("published") or 0),
                    now,
                ),
            )
        for fid in del_ids or []:
            fid_int = int(fid)
            if fid_int not in owned:
                continue
            conn.execute(
                "DELETE FROM fav_items WHERE user_id = ? AND folder_id = ? AND bvid = ?",
                (uid, fid_int, bv),
            )
        conn.commit()
    if add_ids:
        record_bandit_feedback(user_id=uid, bvid=bv, action="fav")


def list_user_fav_items(user_id: int, folder_id: int, *, pn: int = 1, ps: int = 20) -> tuple[list[dict[str, Any]], bool]:
    """List paginated videos in user_id's local favorite folder."""
    uid = int(user_id)
    fid = int(folder_id)
    offset = (max(1, int(pn)) - 1) * max(1, int(ps))
    limit = max(1, int(ps))
    with _lock:
        conn = _get_conn()
        rows = conn.execute(
            """
            SELECT bvid, title, pic, duration, author, author_id, views, published, added_at
            FROM fav_items
            WHERE user_id = ? AND folder_id = ?
            ORDER BY added_at DESC
            LIMIT ? OFFSET ?
            """,
            (uid, fid, limit + 1, offset),
        ).fetchall()
        has_more = len(rows) > limit
        items = [dict(r) for r in rows[:limit]]
        return items, has_more


def get_watch_resume(bvid: str, *, page: int = 1, user_id: int = 1) -> int:
    """Return last saved playback position (seconds) for user_id, bvid, and page."""
    if not bvid:
        return 0
    uid = int(user_id or 1)
    pg = max(1, int(page or 1))
    with _lock:
        conn = _get_conn()
        prow = conn.execute(
            "SELECT resume_sec FROM watch_page_resume WHERE user_id = ? AND bvid = ? AND page = ?",
            (uid, bvid, pg),
        ).fetchone()
        if prow is not None:
            return int(prow["resume_sec"] or 0)
        if pg > 1:
            return 0
        row = conn.execute(
            "SELECT resume_sec FROM watch_events WHERE user_id = ? AND bvid = ?",
            (uid, bvid),
        ).fetchone()
        return int(row["resume_sec"] or 0) if row else 0


def delete_user_watch_history_item(bvid: str, *, user_id: int = 1) -> bool:
    """Delete a single video from user_id's local watch history."""
    if not bvid:
        return False
    uid = int(user_id or 1)
    with _lock:
        conn = _get_conn()
        cur = conn.execute("DELETE FROM watch_events WHERE user_id = ? AND bvid = ?", (uid, bvid))
        conn.commit()
        return cur.rowcount > 0


def get_author_watch_scores(user_id: int = 1) -> dict[int, tuple[float, int]]:
    """Return {author_id: (weighted_score, last_watched_at)} for user_id."""
    uid = int(user_id or 1)
    with _lock:
        conn = _get_conn()
        rows = conn.execute(
            """
            SELECT v.author_id,
                   SUM(w.watch_count * (0.4 + w.signal_weight)) AS score,
                   MAX(w.last_watched_at) AS last_ts
            FROM watch_events w
            JOIN videos v ON v.bvid = w.bvid
            WHERE w.user_id = ? AND v.author_id > 0
            GROUP BY v.author_id
            """,
            (uid,),
        ).fetchall()
        return {int(r["author_id"]): (float(r["score"] or 0.0), int(r["last_ts"] or 0)) for r in rows}


def is_user_following(user_id: int, mid: int) -> bool:
    uid = int(user_id or 1)
    with _lock:
        conn = _get_conn()
        row = conn.execute(
            "SELECT 1 FROM user_followings WHERE user_id = ? AND mid = ?",
            (uid, int(mid)),
        ).fetchone()
        return row is not None


def toggle_user_following(
    user_id: int,
    mid: int,
    *,
    uname: str = "",
    face: str = "",
    sign: str = "",
    follow: bool = True,
) -> bool:
    """Follow or unfollow an UP主 locally for user_id. Returns new following state."""
    uid = int(user_id or 1)
    m = int(mid)
    now = int(time.time())
    with _lock:
        conn = _get_conn()
        if follow:
            conn.execute(
                """
                INSERT INTO user_followings (user_id, mid, uname, face, sign, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id, mid) DO UPDATE SET
                    uname = CASE WHEN excluded.uname != '' THEN excluded.uname ELSE user_followings.uname END,
                    face = CASE WHEN excluded.face != '' THEN excluded.face ELSE user_followings.face END,
                    sign = CASE WHEN excluded.sign != '' THEN excluded.sign ELSE user_followings.sign END
                """,
                (uid, m, str(uname or m), str(face or ""), str(sign or ""), now),
            )
            conn.commit()
            return True
        conn.execute("DELETE FROM user_followings WHERE user_id = ? AND mid = ?", (uid, m))
        conn.commit()
        return False


def list_user_followings(user_id: int, *, order: str = "time") -> list[dict[str, Any]]:
    """List locally followed UP主 for user_id, sorted by recent follow or watch frequency."""
    uid = int(user_id or 1)
    scores = get_author_watch_scores(uid) if order == "attention" else {}
    with _lock:
        conn = _get_conn()
        rows = conn.execute(
            "SELECT mid, uname, face, sign, created_at FROM user_followings WHERE user_id = ? ORDER BY created_at DESC",
            (uid,),
        ).fetchall()
        items = [
            {
                "mid": int(r["mid"]),
                "uname": r["uname"] or str(r["mid"]),
                "face": r["face"] or "",
                "sign": r["sign"] or "",
                "mtime": int(r["created_at"] or 0),
                "_watch_score": scores.get(int(r["mid"]), (0.0, 0))[0],
                "_watch_ts": scores.get(int(r["mid"]), (0.0, 0))[1],
            }
            for r in rows
        ]
        if order == "attention":
            items.sort(key=lambda x: (-x["_watch_score"], -x["_watch_ts"], -x["mtime"]))
        return items
