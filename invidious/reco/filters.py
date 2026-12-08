"""Per-user persistent keyword & regex filter backed by SQLite."""

from __future__ import annotations

import re
import threading
from typing import Any

from store import (
    add_user_keyword,
    clear_user_keywords,
    list_user_keywords,
    normalize_user,
    remove_user_keyword,
)

DEFAULT_BLOCKED_KEYWORDS: list[str] = []

_cache_lock = threading.Lock()
_versions: dict[str, int] = {}
_compiled: dict[str, tuple[int, list[str], list[re.Pattern[str]]]] = {}


def _invalidate(uid: str) -> None:
    with _cache_lock:
        _versions[uid] = _versions.get(uid, 0) + 1
        _compiled.pop(uid, None)


def get_keywords(user_id: str | None) -> list[str]:
    if not user_id:
        return []
    return list_user_keywords(normalize_user(user_id))


def add_keyword(user_id: str, keyword: str) -> list[str]:
    uid = normalize_user(user_id)
    res = add_user_keyword(uid, keyword)
    _invalidate(uid)
    return res


def remove_keyword(user_id: str, keyword: str) -> list[str]:
    uid = normalize_user(user_id)
    res = remove_user_keyword(uid, keyword)
    _invalidate(uid)
    return res


def merge_default_keywords(user_id: str) -> list[str]:
    return get_keywords(user_id)


def clear_keywords(user_id: str) -> list[str]:
    uid = normalize_user(user_id)
    res = clear_user_keywords(uid)
    _invalidate(uid)
    return res


def _compile_matchers(user_id: str | None) -> tuple[list[str], list[re.Pattern[str]]]:
    if not user_id:
        return [], []
    uid = normalize_user(user_id)
    with _cache_lock:
        ver = _versions.get(uid, 0)
        hit = _compiled.get(uid)
        if hit is not None and hit[0] == ver:
            return hit[1], hit[2]

    plain: list[str] = []
    regexes: list[re.Pattern[str]] = []
    for kw in list_user_keywords(uid):
        if kw.startswith("re:") and len(kw) > 3:
            try:
                regexes.append(re.compile(kw[3:], re.IGNORECASE))
            except re.error:
                plain.append(kw.lower())
        else:
            plain.append(kw.lower())

    with _cache_lock:
        if _versions.get(uid, 0) == ver:
            _compiled[uid] = (ver, plain, regexes)
    return plain, regexes


def _is_hit(text: str, plain: list[str], regexes: list[re.Pattern[str]]) -> bool:
    low = text.lower()
    if any(kw in low for kw in plain):
        return True
    return any(rx.search(text) for rx in regexes)


def matches_blocked(user_id: str | None, text: str | None) -> bool:
    if not user_id or not text:
        return False
    plain, regexes = _compile_matchers(user_id)
    return _is_hit(str(text), plain, regexes)


def filter_videos(user_id: str | None, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Filter out video/channel cards matching any of `user_id`'s blocked keywords/regexes."""
    if not user_id or not items:
        return items
    plain, regexes = _compile_matchers(user_id)
    if not plain and not regexes:
        return items
    kept: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        haystack = " ".join(
            str(x)
            for x in (
                item.get("title"),
                item.get("author"),
                item.get("author_name"),
                item.get("description"),
                item.get("desc"),
            )
            if x
        )
        if haystack and _is_hit(haystack, plain, regexes):
            continue
        kept.append(item)
    return kept


def filter_comments(user_id: str | None, payload: Any) -> Any:
    """Filter Invidious /api/v1/comments payload using `user_id`'s keywords."""
    if not user_id:
        return payload
    plain, regexes = _compile_matchers(user_id)
    if not plain and not regexes:
        return payload

    def _walk(items: list[Any]) -> list[Any]:
        kept: list[Any] = []
        for r in items:
            if not isinstance(r, dict):
                continue
            haystack = " ".join(
                str(x)
                for x in (
                    r.get("content"),
                    r.get("contentHtml"),
                    r.get("author"),
                )
                if x
            )
            if haystack and _is_hit(haystack, plain, regexes):
                continue
            sub = r.get("replies")
            if isinstance(sub, dict) and isinstance(sub.get("comments"), list):
                r = dict(r)
                r["replies"] = {**sub, "comments": _walk(sub["comments"])}
            elif isinstance(sub, list) and sub:
                r = dict(r)
                r["replies"] = _walk(sub)
            kept.append(r)
        return kept

    if isinstance(payload, dict) and isinstance(payload.get("comments"), list):
        out = dict(payload)
        out["comments"] = _walk(payload["comments"])
        return out
    if isinstance(payload, list):
        return _walk(payload)
    return payload
