# Copyright (c) 2023-2026 MikuInvidious Team
# SPDX-License-Identifier: AGPL-3.0-or-later
"""「不喜欢」反馈的归一化。

两个约定：
1. 分区标签按「首词」（前两个字）归族 —— 「时政解读」和「时政资讯」同族，
   点一次不喜欢，同族的分区一起挡掉；「其他游戏」和「MOBA游戏」不同族，
   不会误伤常看的邻居。
2. 点「不喜欢视频」除了挡这一条，还会把同一个 UP 主的其它视频一并挡掉；
   外溢只持续 30 天，主视频本身是永久的。
"""

from __future__ import annotations

from collections import Counter
from typing import Any, Iterable

NAME_FAMILY_LEN = 2
NAME_FAMILY_ASCII_LEN = 3  # 英文开头的标签多取一个字，避免「AI影视」连坐「AI杂谈」
VIDEO_DISLIKE_AUTHOR_SPILL_SEC = 30 * 86400


def name_family(name: str) -> str:
    """分区标签的族名：中文取前两个字，英文/数字开头取前三个字。"""
    text = (name or "").strip()
    if not text:
        return ""
    head = text[0]
    width = NAME_FAMILY_ASCII_LEN if head.isascii() and head.isalnum() else NAME_FAMILY_LEN
    return text[:width]


def build_feedback_sets(
    rows: Iterable[dict[str, Any]], *, now: int = 0
) -> dict[str, Any]:
    """把 feedback 行拆成三个可直接用于过滤的集合。

    返回 {"bvids": set[str], "authors": set[int], "families": set[str]}。
    rows 每项需含 target_type / target_key / action；视频反馈若带
    fb_author_id（或 author_id），会把该 UP 主并入 authors。
    """
    bvids: set[str] = set()
    authors: set[int] = set()
    soft_authors: set[int] = set()
    author_dislikes: Counter[int] = Counter()
    families: set[str] = set()
    tnames: set[str] = set()
    family_dislikes: Counter[str] = Counter()
    tname_dislikes: Counter[str] = Counter()
    for row in rows:
        tt = row.get("target_type")
        tk = str(row.get("target_key") or "")
        act = row.get("action")
        if tt == "video" and act in ("dislike", "block"):
            if tk:
                bvids.add(tk)
            author = int(row.get("fb_author_id") or row.get("author_id") or 0)
            created = int(row.get("created_at") or 0)
            spilled = not now or not created or (now - created) <= VIDEO_DISLIKE_AUTHOR_SPILL_SEC
            if author > 0 and spilled:
                author_dislikes[author] += 1
        elif tt == "author" and act == "block":
            try:
                authors.add(int(tk))
            except ValueError:
                pass
        elif tt == "tname" and act in ("reduce", "block"):
            fam = name_family(tk)
            created = int(row.get("created_at") or 0)
            recent = not now or not created or (now - created) <= VIDEO_DISLIKE_AUTHOR_SPILL_SEC
            if fam and len(tk.strip()) >= 3:
                families.add(fam)
                if recent:
                    family_dislikes[fam] += 1
            if tk:
                tk_s = tk.strip()
                tnames.add(tk_s)
                if recent:
                    tname_dislikes[tk_s] += 1
    # 踩了 1 条 → 这个 UP 只降权；踩了 2 条及以上 → 才硬封（30 天内）
    for a, n in author_dislikes.items():
        if n >= 2:
            authors.add(a)
        else:
            soft_authors.add(a)
    soft_authors -= authors
    return {
        "bvids": bvids,
        "authors": authors,
        "soft_authors": soft_authors,
        "families": families,
        "tnames": tnames,
        "family_counts": dict(family_dislikes),
        "tname_counts": dict(tname_dislikes),
    }


def family_hit(names: Iterable[str], families: set[str]) -> bool:
    """names 里是否有任意一个标签落在被挡的族里。"""
    if not families:
        return False
    return any(name_family(n) in families for n in names if n)


def filter_related_items(
    items: Iterable[dict[str, Any]], feedback_rows: Iterable[dict[str, Any]], *, now: int = 0
) -> list[dict[str, Any]]:
    """过滤视频页右侧的 B 站原生相关推荐（它原本完全绕过推荐系统）。"""
    flt = build_feedback_sets(feedback_rows, now=now)
    bvids, families = flt["bvids"], flt["families"]
    authors = flt["authors"] | flt.get("soft_authors", set())
    tnames = flt["tnames"]
    if not bvids and not authors and not families:
        return list(items)
    kept: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        bvid = str(item.get("bvid") or "")
        if bvid and bvid in bvids:
            continue
        owner = item.get("owner") if isinstance(item.get("owner"), dict) else {}
        try:
            mid = int((owner or {}).get("mid") or item.get("mid") or 0)
        except (TypeError, ValueError):
            mid = 0
        if mid and mid in authors:
            continue
        tname = str(item.get("tname") or "").strip()
        if tname:
            if tname in tnames:
                continue
            # 「综合」「日常」这类两字粗标签不做族匹配，否则侧栏会被清空
            if len(tname) >= 3 and family_hit({tname}, families):
                continue
        kept.append(item)
    return kept
