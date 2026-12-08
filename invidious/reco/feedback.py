"""Graded negative feedback normalization (mirroring MikuInvidious feedback.py)."""

from __future__ import annotations

from collections import Counter
from typing import Any, Iterable

NAME_FAMILY_LEN = 2
NAME_FAMILY_ASCII_LEN = 3
VIDEO_DISLIKE_AUTHOR_SPILL_SEC = 30 * 86400


def name_family(name: str) -> str:
    """Topic/genre family prefix: first 2 CJK chars or first 3 ASCII alnum chars."""
    text = (name or "").strip()
    if not text:
        return ""
    head = text[0]
    width = NAME_FAMILY_ASCII_LEN if head.isascii() and head.isalnum() else NAME_FAMILY_LEN
    return text[:width].lower()


def build_feedback_sets(
    rows: Iterable[dict[str, Any]], *, now: int = 0
) -> dict[str, Any]:
    """Split feedback rows into hard-block and soft-penalty sets for videos, authors, and topics."""
    vids: set[str] = set()
    authors: set[str] = set()
    soft_authors: set[str] = set()
    author_dislikes: Counter[str] = Counter()
    families: set[str] = set()
    tnames: set[str] = set()
    family_dislikes: Counter[str] = Counter()
    tname_dislikes: Counter[str] = Counter()

    for row in rows:
        tt = row.get("target_type")
        tk = str(row.get("target_key") or "").strip()
        act = row.get("action")
        if tt == "video" and act in ("dislike", "block"):
            if tk:
                vids.add(tk)
            author = str(row.get("fb_author_id") or row.get("author_id") or "").strip()
            created = int(row.get("created_at") or 0)
            spilled = not now or not created or (now - created) <= VIDEO_DISLIKE_AUTHOR_SPILL_SEC
            if author and spilled:
                author_dislikes[author] += 1
        elif tt == "author" and act == "block":
            if tk:
                authors.add(tk)
        elif tt in ("genre", "tname") and act in ("reduce", "block"):
            fam = name_family(tk)
            created = int(row.get("created_at") or 0)
            recent = not now or not created or (now - created) <= VIDEO_DISLIKE_AUTHOR_SPILL_SEC
            if fam and len(tk) >= 3:
                families.add(fam)
                if recent:
                    family_dislikes[fam] += 1
            if tk:
                tnames.add(tk)
                if recent:
                    tname_dislikes[tk] += 1

    # 1 dislike -> soft author penalty (30d); >=2 dislikes -> hard author block (30d)
    for a, n in author_dislikes.items():
        if n >= 2:
            authors.add(a)
        else:
            soft_authors.add(a)
    soft_authors -= authors

    return {
        "vids": vids,
        "authors": authors,
        "soft_authors": soft_authors,
        "families": families,
        "tnames": tnames,
        "family_counts": dict(family_dislikes),
        "tname_counts": dict(tname_dislikes),
    }


def family_hit(names: Iterable[str], families: set[str]) -> bool:
    if not families:
        return False
    return any(name_family(n) in families for n in names if n)


def filter_related_items(
    items: Iterable[dict[str, Any]], feedback_rows: Iterable[dict[str, Any]], *, now: int = 0
) -> list[dict[str, Any]]:
    """Filter video-page related recommendations against video/author/topic feedback."""
    flt = build_feedback_sets(feedback_rows, now=now)
    vids, families = flt["vids"], flt["families"]
    authors = flt["authors"] | flt.get("soft_authors", set())
    tnames = flt["tnames"]
    if not vids and not authors and not families and not tnames:
        return list(items)
    kept: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        vid = str(item.get("videoId") or item.get("video_id") or "").strip()
        if vid and vid in vids:
            continue
        aid = str(item.get("authorId") or item.get("author_id") or "").strip()
        if aid and aid in authors:
            continue
        genre = str(item.get("genre") or item.get("tname") or "").strip()
        if genre:
            if genre in tnames:
                continue
            if len(genre) >= 3 and family_hit({genre}, families):
                continue
        kept.append(item)
    return kept
