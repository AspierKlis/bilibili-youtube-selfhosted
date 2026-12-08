# Copyright (c) 2023-2026 MikuInvidious Team
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Content time policy for Bilibili: classify videos as news / new-anime / evergreen."""

from __future__ import annotations

import json
import re
from typing import Any

NEWS_CATS = ("资讯", "新闻", "时政", "社会", "财经", "军事", "国际", "体育", "赛事", "天气")
ANIME_CATS = ("番剧", "国创", "动画")
NEW_ANIME_WORDS = (
    "新番", "新作", "本季", "本季度", "番剧",
    "一月新番", "四月新番", "七月新番", "十月新番",
    "1月新番", "4月新番", "7月新番", "10月新番",
)
NEWS_STRONG = ("新闻", "日报", "晚报", "早报", "午报", "快讯", "突发", "直播", "今日", "今天", "刚刚", "现场", "即时", "最新消息")
NEWS_MEDIUM = ("发布会", "财报", "股价", "赛事", "比赛结果", "选举", "疫情", "天气", "政策", "国际", "军事", "时政", "经济", "统计")
DATE_RE = re.compile(r"(\d{1,2}\s*月\s*\d{1,2}\s*日|\b\d{3,4}\b|\d{4}[.\-/]\d{1,2}[.\-/]\d{1,2}|今日|昨日|本周|上周)")
EVERGREEN_STRONG = ("教程", "攻略", "测评", "科普", "纪录片", "历史", "合集", "盘点", "解说", "原理", "入门", "选购", "指南", "回忆", "经典", "全集")
EVERGREEN_WEAK = ("推荐",)


def _tags(item: dict[str, Any]) -> str:
    raw = item.get("tags") or item.get("tag") or item.get("tags_json") or ""
    if isinstance(raw, str):
        try:
            val = json.loads(raw)
            if isinstance(val, list):
                return " ".join(str(x) for x in val)
        except Exception:
            return raw
    if isinstance(raw, list):
        return " ".join(str(x) for x in raw)
    return ""


def classify(item: dict[str, Any]) -> tuple[str, int | None, str]:
    """Return (kind, limit_days, reason). kind: news/newanime/evergreen."""
    title = str(item.get("title") or "")
    cats = " ".join(
        str(item.get(k) or "")
        for k in ("tname", "tname_v2", "pid_name_v2", "pid_name")
    )
    author = str(item.get("author") or item.get("author_name") or "")
    tags = _tags(item)
    text = " ".join((title, tags, author))

    if any(w in cats for w in NEWS_CATS):
        return "news", 7, "分区:" + next(w for w in NEWS_CATS if w in cats)

    if any(w in cats for w in ANIME_CATS) or any(w in text for w in NEW_ANIME_WORDS):
        if any(w in text for w in NEW_ANIME_WORDS):
            return "newanime", 90, "新番:" + next(w for w in NEW_ANIME_WORDS if w in text)
        return "evergreen", None, "动漫普通"

    score = 0
    reasons: list[str] = []
    for w in NEWS_STRONG:
        if w in text:
            score += 3
            reasons.append(w)
    for w in NEWS_MEDIUM:
        if w in text:
            score += 2
            reasons.append(w)
    if DATE_RE.search(title):
        score += 2
        reasons.append("日期")
    if any(w in author for w in ("新闻", "日报", "晚报", "快讯", "资讯")):
        score += 1
        reasons.append("频道名")
    for w in EVERGREEN_STRONG:
        if w in text:
            score -= 3
            reasons.append("-" + w)
    for w in EVERGREEN_WEAK:
        if w in text:
            score -= 2
            reasons.append("-" + w)

    if score >= 3:
        return "news", 7, "标题:" + ",".join(reasons[:4])
    return "evergreen", None, "普通"
