# Copyright (c) 2023-2026 MikuInvidious Team
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Concurrent 4-category Bilibili search with creator pinning, clip folding, S/A/B tiering, Wilson quality & RRF."""

from __future__ import annotations

import asyncio
import hashlib
import math
import re
import time
from typing import Any

import miku.media.transformers as transformers
from miku.api import search, user
from miku.state import cache_get, cache_set

_RRF_K = 60  # Cormack et al. (SIGIR 2009)
_TAG_STRIP_RE = re.compile(r"<[^>]+>")
_EM_SPAN_RE = re.compile(r"<em[^>]*>(.*?)</em>", re.IGNORECASE | re.DOTALL)
_HASHTAG_RE = re.compile(r"#[^\s#]+")
_SPAM_SUFFIX_RE = re.compile(r"(抖音精选|我在抖音看|充能计划|抖音同款)")
_ASCII_WORD_QUERY_RE = re.compile(r"^[a-z0-9][a-z0-9._+-]*$")
_BOUNDARY_WORD_CHAR_RE = re.compile(r"[\u4e00-\u9fffA-Za-z0-9]")

_GENERIC_NON_CREATOR_TERMS = frozenset(
    {
        "游戏",
        "科技",
        "美食",
        "电影",
        "音乐",
        "教程",
        "动漫",
        "手机",
        "电脑",
        "汽车",
        "新闻",
        "体育",
        "动物",
        "搞笑",
        "日常",
        "番剧",
        "电影解说",
        "解说",
        "测评",
        "评测",
        "鬼畜",
        "舞蹈",
        "穿搭",
        "健身",
        "数码",
        "硬件",
        "软件",
        "装机",
        "显卡",
        "python",
        "java",
        "linux",
        "docker",
        "minecraft",
        "我的世界",
        "原神",
        "崩坏",
        "绝区零",
        "鸣潮",
    }
)


def _clean_text(raw: str) -> str:
    return transformers.strip_search_highlight(raw or "").strip()


def _tokenize_query(query: str) -> tuple[str, list[str]]:
    q = (query or "").strip().lower()
    if not q:
        return "", []
    parts = [p for p in re.split(r"\s+", q) if p]
    tokens: list[str] = []
    seen: set[str] = set()
    for p in parts:
        if len(p) <= 2:
            if p not in seen:
                seen.add(p)
                tokens.append(p)
        else:
            for i in range(len(p) - 1):
                bg = p[i : i + 2]
                if bg not in seen:
                    seen.add(bg)
                    tokens.append(bg)
    return q, tokens


def _wilson_lower_bound(pos: float, n: int, z: float = 1.2816) -> float:
    """Compute bounded Wilson score lower bound with safe clamping to p in [0, 1]."""
    if n <= 0 or pos <= 0:
        return 0.0
    p = min(1.0, max(0.0, float(pos) / float(n)))
    z2 = z * z
    denom = 1.0 + z2 / n
    center = p + z2 / (2.0 * n)
    rad = z * math.sqrt(max(0.0, (p * (1.0 - p) + z2 / (4.0 * n)) / n))
    return max(0.0, (center - rad) / denom)


def _has_ascii_word_match(text: str, query: str) -> bool:
    if not text or not query:
        return False
    if _ASCII_WORD_QUERY_RE.match(query):
        return bool(re.search(rf"(?<![a-z0-9]){re.escape(query)}(?![a-z0-9])", text))
    return query in text


def _has_punctuated_boundary_match(raw_title: str, title_core: str, query: str) -> bool:
    """True when query (or <em> highlight) sits on a clean non-CJK/non-alnum right boundary."""
    if not query or not title_core:
        return False
    is_ascii = bool(_ASCII_WORD_QUERY_RE.match(query))
    start = 0
    while True:
        idx = title_core.find(query, start)
        if idx < 0:
            break
        end = idx + len(query)
        left_ok = True if (not is_ascii or idx == 0) else not bool(_BOUNDARY_WORD_CHAR_RE.match(title_core[idx - 1]))
        right_ok = True if end >= len(title_core) else not bool(_BOUNDARY_WORD_CHAR_RE.match(title_core[end]))
        if left_ok and right_ok:
            return True
        start = idx + 1

    # Also check raw <em ...>query</em> spans when Bilibili highlighted normalized variants
    if raw_title:
        raw_clean = raw_title
        for m in _EM_SPAN_RE.finditer(raw_clean):
            em_txt = _TAG_STRIP_RE.sub("", m.group(1) or "").strip().lower()
            if em_txt != query:
                continue
            after = _TAG_STRIP_RE.sub("", raw_clean[m.end() :]).strip()
            before = _TAG_STRIP_RE.sub("", raw_clean[: m.start()]).strip()
            left_ok = True if (not is_ascii or not before) else not bool(_BOUNDARY_WORD_CHAR_RE.match(before[-1]))
            right_ok = True if not after else not bool(_BOUNDARY_WORD_CHAR_RE.match(after[0]))
            if left_ok and right_ok:
                return True
    return False


def _classify_match_tier(
    raw_title: str,
    clean_title: str,
    tag_list: list[str],
    query: str,
    is_spam: bool,
) -> int:
    """Classify result into Tier 0 (S: clean boundary), Tier 1 (A: exact phrase), Tier 2 (B: partial), Tier 3 (C: spam)."""
    if is_spam:
        return 3
    if not query:
        return 2
    title_core = _HASHTAG_RE.sub("", clean_title).strip().lower()
    if _has_punctuated_boundary_match(raw_title, title_core, query) or any(query == t for t in tag_list):
        return 0
    exact_title = _has_ascii_word_match(title_core, query)
    exact_tag = any(_has_ascii_word_match(t, query) for t in tag_list)
    if exact_title or exact_tag:
        return 1
    return 2


def _bm25f_relevance(raw_item: dict[str, Any], query: str, tokens: list[str]) -> tuple[float, bool]:
    """Compute BM25F multi-field relevance across title, tag, and description.

    Returns (score, has_exact_phrase_in_title_or_tag).
    """
    if not query:
        return 0.0, False

    title_clean = _clean_text(str(raw_item.get("title") or ""))
    title_core = _HASHTAG_RE.sub("", title_clean).strip().lower()
    tag_raw = str(raw_item.get("tag") or "")
    tag_list = [t.strip().lower() for t in tag_raw.split(",") if t.strip()]
    tag_joined = " ".join(tag_list)
    desc = _clean_text(str(raw_item.get("description") or raw_item.get("desc") or "")).lower()

    exact_tag = any(_has_ascii_word_match(t, query) for t in tag_list)
    exact_title = _has_ascii_word_match(title_core, query)
    exact_desc = _has_ascii_word_match(desc, query)
    has_exact = exact_tag or exact_title

    # BM25F weighted term saturation (k1=1.2)
    score = 0.0
    if exact_title:
        score += 6.0
    if exact_tag:
        score += 4.8
    if exact_desc:
        score += 2.0

    if tokens:
        k1 = 1.2
        t_len_norm = max(0.5, len(title_core) / 24.0)
        for tok in tokens:
            tf_weighted = 0.0
            if tok in title_core:
                tf_weighted += 3.0 / (0.6 + 0.4 * t_len_norm)
            if tok in tag_joined:
                tf_weighted += 2.2
            if tok in desc:
                tf_weighted += 1.0
            if tf_weighted > 0:
                score += (tf_weighted * (k1 + 1.0)) / (tf_weighted + k1)

    return score, has_exact


def _is_low_quality_slice(raw_item: dict[str, Any], card: dict[str, Any], rel_score: float) -> bool:
    views = int(card.get("views") or 0)
    if views < 500:
        return True
    title = _clean_text(str(raw_item.get("title") or ""))
    hashtags = _HASHTAG_RE.findall(title)
    if views < 10_000 and (len(hashtags) >= 2 or _SPAM_SUFFIX_RE.search(title)):
        return True
    if views < 2000 and rel_score < 1.5:
        return True
    return False


def rrf_fuse_search_lists(
    *,
    query: str,
    totalrank_items: list[dict[str, Any]],
    click_items: list[dict[str, Any]],
    pubdate_items: list[dict[str, Any]],
    now: int | None = None,
) -> list[dict[str, Any]]:
    """Fuse multi-route video search results via S/A/B/C tiering, Wilson quality & RRF (k=60)."""
    now_ts = int(now or time.time())
    q_phrase, q_tokens = _tokenize_query(query)

    by_bvid: dict[str, dict[str, Any]] = {}
    raw_by_bvid: dict[str, dict[str, Any]] = {}
    ranks_total: dict[str, int] = {}
    ranks_click: dict[str, int] = {}
    ranks_pub: dict[str, int] = {}

    def _ingest(lst: list[dict[str, Any]], rank_map: dict[str, int]) -> None:
        pos = 0
        for raw in lst:
            if not isinstance(raw, dict):
                continue
            item_type = str(raw.get("type") or "")
            if item_type in ("ketang", "pugv") or item_type.startswith("video_ad") or not raw.get("bvid"):
                continue
            card = transformers.transform_video_card(raw)
            if not card or not card.get("bvid"):
                continue
            bv = str(card["bvid"])
            pos += 1
            if bv not in rank_map:
                rank_map[bv] = pos
            if bv not in by_bvid:
                by_bvid[bv] = card
                raw_by_bvid[bv] = raw

    _ingest(totalrank_items, ranks_total)
    _ingest(click_items, ranks_click)
    _ingest(pubdate_items, ranks_pub)

    if not by_bvid:
        return []

    rel_scores: dict[str, float] = {}
    tiers: dict[str, int] = {}
    scored_rel: list[tuple[float, str]] = []
    scored_eng: list[tuple[float, str]] = []

    for bv, card in by_bvid.items():
        raw = raw_by_bvid[bv]
        rel, has_exact = _bm25f_relevance(raw, q_phrase, q_tokens)
        rel_scores[bv] = rel
        is_spam = _is_low_quality_slice(raw, card, rel)
        raw_title = str(raw.get("title") or "")
        tag_list = [t.strip().lower() for t in str(raw.get("tag") or "").split(",") if t.strip()]
        tier = _classify_match_tier(raw_title, str(card.get("title") or ""), tag_list, q_phrase, is_spam)
        tiers[bv] = tier
        scored_rel.append((rel + (6.0 if tier == 0 else (3.5 if tier == 1 else 0.0)), bv))

        if not is_spam:
            views = max(1, int(card.get("views") or 0))
            favs = max(0, int(raw.get("favorites") or 0))
            likes = max(0, int(raw.get("like") or 0))
            w_like = _wilson_lower_bound(likes, views, 1.2816)
            w_fav = _wilson_lower_bound(favs, views, 1.2816)
            wilson_q = w_like + 2.0 * w_fav
            pub = int(card.get("published") or 0)
            age_days = max(0.0, (now_ts - pub) / 86400.0) if pub > 0 else 365.0
            eng = (
                0.55 * math.log10(1.0 + views)
                + 2.80 * math.log10(1.0 + wilson_q * 100.0)
                + 0.25 * math.exp(-age_days / 180.0)
            )
            scored_eng.append((eng, bv))

    scored_rel.sort(key=lambda x: x[0], reverse=True)
    ranks_rel = {bv: idx + 1 for idx, (_, bv) in enumerate(scored_rel)}
    scored_eng.sort(key=lambda x: x[0], reverse=True)
    ranks_eng = {bv: idx + 1 for idx, (_, bv) in enumerate(scored_eng)}

    max_rel = max(rel_scores.values(), default=1.0) or 1.0
    ranked: list[tuple[int, float, int, dict[str, Any]]] = []
    for bv, card in by_bvid.items():
        tier = tiers[bv]
        rel_norm = min(1.0, rel_scores[bv] / max_rel)
        rel_gate = 1.0 if (tier <= 1 or rel_norm >= 0.45) else (0.55 if rel_norm >= 0.2 else 0.15)

        rrf = 0.0
        if bv in ranks_rel:
            rrf += 1.60 / (_RRF_K + ranks_rel[bv])
        if bv in ranks_total:
            rrf += (1.05 * (1.0 if tier <= 1 or bv in ranks_total else 0.6)) / (_RRF_K + ranks_total[bv])
        if bv in ranks_eng:
            rrf += (0.95 * rel_gate) / (_RRF_K + ranks_eng[bv])
        if bv in ranks_click:
            rrf += (0.55 * rel_gate) / (_RRF_K + ranks_click[bv])
        if bv in ranks_pub:
            rrf += (0.55 * rel_gate) / (_RRF_K + ranks_pub[bv])

        ranked.append((tier, -rrf, -int(card.get("views") or 0), card))

    ranked.sort(key=lambda x: (x[0], x[1], x[2]))
    return [c for _, _, _, c in ranked]


def detect_target_creator(
    query: str,
    raw_users: list[dict[str, Any]],
    *,
    has_media_hit: bool = False,
) -> dict[str, Any] | None:
    """Detect whether the user is searching for a specific UP主 (exact or dominant prefix match only)."""
    q_norm = re.sub(r"\s+", "", (query or "")).lower()
    if len(q_norm) < 2 or q_norm in _GENERIC_NON_CREATOR_TERMS:
        return None

    best_score = 0.0
    best_user: dict[str, Any] | None = None
    best_raw: dict[str, Any] | None = None
    for raw in raw_users or []:
        if not isinstance(raw, dict):
            continue
        mid = int(raw.get("mid") or 0)
        fans = int(raw.get("fans") or 0)
        videos = int(raw.get("videos") or 0)
        if mid <= 0 or videos <= 0 or fans < 1000:
            continue
        uname_clean = _clean_text(str(raw.get("uname") or ""))
        u_norm = re.sub(r"\s+", "", uname_clean).lower()
        if not u_norm:
            continue

        match_score = 0.0
        if u_norm == q_norm and fans >= 3000:
            match_score = 1.0
        elif (
            not has_media_hit
            and u_norm.startswith(q_norm)
            and fans >= 200_000
            and videos >= 5
            and len(u_norm) <= len(q_norm) + 14
        ):
            match_score = 0.9
        if match_score <= 0.0:
            continue

        rank_score = match_score * math.log10(max(10, fans))
        if best_user is None or rank_score > best_score or (rank_score == best_score and fans > int(best_user["fans"])):
            best_score = rank_score
            best_raw = raw
            best_user = transformers.transform_user_card(raw)

    if best_user is not None and best_raw is not None:
        best_user["res"] = best_raw.get("res") or []
    return best_user


def _transform_media_card(raw: dict[str, Any], media_kind: str) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    season_id = int(raw.get("season_id") or raw.get("pgc_season_id") or 0)
    title = _clean_text(str(raw.get("title") or ""))
    if season_id <= 0 or not title:
        return None
    mscore = raw.get("media_score")
    score = mscore.get("score") if isinstance(mscore, dict) else None
    return {
        "season_id": season_id,
        "title": title,
        "cover": str(raw.get("cover") or ""),
        "areas": str(raw.get("areas") or ""),
        "styles": str(raw.get("styles") or ""),
        "index_show": str(raw.get("index_show") or ""),
        "score": score,
        "pubtime": int(raw.get("pubtime") or 0),
        "kind": media_kind,
        "url": f"/bangumi/view/{season_id}",
    }


async def _fetch_creator_space_cards(target_creator: dict[str, Any]) -> list[dict[str, Any]]:
    mid = int(target_creator.get("mid") or 0)
    uname = str(target_creator.get("uname") or "")
    if mid <= 0:
        return []
    cache_key = f"search:up_space:{mid}"
    cached = await cache_get(cache_key, 300)
    if isinstance(cached, list):
        return cached

    cards: list[dict[str, Any]] = []
    try:
        async with asyncio.timeout(3.0):
            u_data = await user.User(mid).get_videos(pn=1, ps=12)
        vlist = ((u_data or {}).get("list") or {}).get("vlist") or []
        for raw in vlist:
            if not isinstance(raw, dict):
                continue
            item = dict(raw)
            item.setdefault("author", uname)
            item.setdefault("mid", mid)
            card = transformers.transform_video_card(item)
            if card and card.get("bvid"):
                cards.append(card)
    except Exception:
        cards = []

    if not cards:
        for raw in target_creator.get("res") or []:
            if not isinstance(raw, dict):
                continue
            item = dict(raw)
            item.setdefault("author", uname)
            item.setdefault("mid", mid)
            card = transformers.transform_video_card(item)
            if card and card.get("bvid"):
                cards.append(card)

    if cards:
        await cache_set(cache_key, cards[:8], 300)
    return cards[:8]


async def search_video_rrf(query: str, *, page: int = 1, page_size: int = 42) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Run multi-route concurrent Bilibili video search + BM25F/Wilson/RRF fusion."""
    sinfo, items, _ = await search_grouped_rrf(query, page=page, page_size=page_size)
    return sinfo, items


async def search_grouped_rrf(
    query: str,
    *,
    page: int = 1,
    page_size: int = 42,
) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any]]:
    """Concurrent 4-category search (user, bangumi, ft, multi-route video) with creator pinning & clip folding."""
    q_norm = (query or "").strip()
    q_hash = hashlib.sha256(q_norm.encode("utf-8")).hexdigest()[:16]
    cache_key = f"search:grouped:v6:{q_hash}"

    cached = await cache_get(cache_key, 120)
    if isinstance(cached, dict) and isinstance(cached.get("items"), list):
        all_items = cached["items"]
        num_results = len(all_items)
        num_pages = max(1, math.ceil(num_results / page_size)) if all_items else 0
        start = (max(1, page) - 1) * page_size
        grouped = cached.get("grouped") if page == 1 and isinstance(cached.get("grouped"), dict) else {}
        return (
            {"page": page if all_items else 0, "numPages": num_pages, "numResults": num_results},
            all_items[start : start + page_size],
            grouped,
        )

    tasks = (
        [
            search.search_by_type(q_norm, page=1, page_size=12, search_type=search.SearchObjectType.USER),
            search.search_by_type(q_norm, page=1, page_size=10, search_type=search.SearchObjectType.BANGUMI),
            search.search_by_type(q_norm, page=1, page_size=10, search_type=search.SearchObjectType.FT),
        ]
        + [
            search.search_by_type(q_norm, page=p, page_size=page_size, search_type=search.SearchObjectType.VIDEO, order_type=search.OrderVideo.TOTALRANK)
            for p in range(1, 6)
        ]
        + [
            search.search_by_type(q_norm, page=p, page_size=page_size, search_type=search.SearchObjectType.VIDEO, order_type=search.OrderVideo.CLICK)
            for p in (1, 2)
        ]
        + [
            search.search_by_type(q_norm, page=p, page_size=page_size, search_type=search.SearchObjectType.VIDEO, order_type=search.OrderVideo.PUBDATE)
            for p in (1, 2)
        ]
    )
    responses = await asyncio.gather(*tasks, return_exceptions=True)

    raw_users = responses[0].get("result") if isinstance(responses[0], dict) and isinstance(responses[0].get("result"), list) else []
    raw_bangumi = responses[1].get("result") if isinstance(responses[1], dict) and isinstance(responses[1].get("result"), list) else []
    raw_ft = responses[2].get("result") if isinstance(responses[2], dict) and isinstance(responses[2].get("result"), list) else []

    totalrank_items: list[dict[str, Any]] = []
    click_items: list[dict[str, Any]] = []
    pubdate_items: list[dict[str, Any]] = []
    for idx, resp in enumerate(responses[3:]):
        if not isinstance(resp, dict) or not isinstance(resp.get("result"), list):
            continue
        if idx < 5:
            totalrank_items.extend(resp["result"])
        elif idx < 7:
            click_items.extend(resp["result"])
        else:
            pubdate_items.extend(resp["result"])

    fused = rrf_fuse_search_lists(
        query=q_norm,
        totalrank_items=totalrank_items,
        click_items=click_items,
        pubdate_items=pubdate_items,
    )

    user_cards: list[dict[str, Any]] = []
    for raw in raw_users:
        c = transformers.transform_user_card(raw)
        if c and c.get("mid"):
            user_cards.append(c)
        if len(user_cards) >= 4:
            break

    bangumi_cards: list[dict[str, Any]] = []
    for raw in raw_bangumi:
        c = _transform_media_card(raw, "番剧")
        if c:
            bangumi_cards.append(c)
        if len(bangumi_cards) >= 6:
            break

    ft_cards: list[dict[str, Any]] = []
    for raw in raw_ft:
        c = _transform_media_card(raw, "影视")
        if c:
            ft_cards.append(c)
        if len(ft_cards) >= 6:
            break

    q_compact = re.sub(r"\s+", "", q_norm).lower()
    has_media_hit = any(
        q_compact in re.sub(r"\s+", "", str(m.get("title") or "")).lower()
        for m in (bangumi_cards + ft_cards)
    )
    target_creator = detect_target_creator(q_norm, raw_users, has_media_hit=has_media_hit)
    creator_videos: list[dict[str, Any]] = []
    clip_videos: list[dict[str, Any]] = []
    main_videos = list(fused)

    if target_creator is not None:
        mid = int(target_creator["mid"])
        uname_l = str(target_creator.get("uname") or "").strip().lower()
        q_l = q_norm.lower()
        creator_videos = await _fetch_creator_space_cards(target_creator)

        # Backfill from general video search if space returned < 8
        seen_c_bv = {c["bvid"] for c in creator_videos}
        for c in fused:
            if len(creator_videos) >= 8:
                break
            if int(c.get("author_id") or 0) == mid and c["bvid"] not in seen_c_bv:
                creator_videos.append(c)
                seen_c_bv.add(c["bvid"])

        pinned_bvids = {c["bvid"] for c in creator_videos}
        own_rest: list[dict[str, Any]] = []
        other_rest: list[dict[str, Any]] = []
        for c in fused:
            if c["bvid"] in pinned_bvids:
                continue
            aid = int(c.get("author_id") or 0)
            title_l = str(c.get("title") or "").lower()
            if aid == mid:
                own_rest.append(c)
            elif q_l in title_l or (uname_l and uname_l in title_l):
                clip_videos.append(c)
            else:
                other_rest.append(c)
        main_videos = own_rest + other_rest
        target_creator = {k: v for k, v in target_creator.items() if k != "res"}

    grouped_payload = {
        "users": user_cards,
        "bangumi": bangumi_cards,
        "ft": ft_cards,
        "target_creator": target_creator,
        "creator_videos": creator_videos,
        "clip_videos": clip_videos[:36],
    }

    has_any = bool(main_videos or user_cards or bangumi_cards or ft_cards or creator_videos or clip_videos)
    if has_any:
        await cache_set(cache_key, {"items": main_videos, "grouped": grouped_payload}, 120)

    num_pages = max(1, math.ceil(len(main_videos) / page_size)) if main_videos else 0
    start = (max(1, page) - 1) * page_size
    return (
        {"page": page if main_videos else 0, "numPages": num_pages, "numResults": len(main_videos)},
        main_videos[start : start + page_size],
        grouped_payload if page == 1 else {},
    )
