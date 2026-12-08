"""YouTube genre -> unified 14-domain taxonomy, partition priors & time-sensitive detector."""

from __future__ import annotations

import datetime
import json
import math
import re
from typing import Any

DOMAIN_LABELS: dict[str, str] = {
    "tech_digital": "科技数码",
    "anime_acg": "动画番剧",
    "game": "游戏",
    "knowledge": "知识科普",
    "life": "生活日常",
    "cinephile": "影视",
    "music": "音乐",
    "food": "美食",
    "animal": "动物",
    "sports": "运动",
    "car": "汽车",
    "ent": "娱乐时尚",
    "news": "资讯热点",
    "other": "综合",
}

_GENRE_TO_DOMAIN: dict[str, str] = {
    "science & technology": "tech_digital",
    "gaming": "game",
    "music": "music",
    "news & politics": "news",
    "entertainment": "ent",
    "comedy": "ent",
    "film & animation": "cinephile",
    "howto & style": "life",
    "people & blogs": "life",
    "travel & events": "life",
    "education": "knowledge",
    "nonprofits & activism": "knowledge",
    "autos & vehicles": "car",
    "pets & animals": "animal",
    "sports": "sports",
}

_TIME_SENSITIVE_RE = re.compile(
    r"(日报|周报|月报|早报|晚报|新闻|资讯|快讯|速报|热点|时事|今日|今天|本周|"
    r"新番推荐|新番导视|新番扫雷|新番前瞻|新番盘点|[一四七十14710]{1,2}月新番|"
    r"发布会|首发评测|战报|行情|大事件|更新公告|突发|刚刚|"
    r"\b(news|breaking|daily|weekly|recap|highlights|update|launch|announcement|keynote|podcast)\b)",
    re.IGNORECASE,
)


def resolve_domain(genre: str | None = "", title: str = "") -> str:
    """Map YouTube genre or title fallback to one of the 14 unified coarse domains."""
    g = (genre or "").strip().lower()
    if g and g in _GENRE_TO_DOMAIN:
        return _GENRE_TO_DOMAIN[g]
    t = title or ""
    if re.search(r"(新番|动漫|動畫|番剧|番劇|\banime\b)", t, re.IGNORECASE):
        return "anime_acg"
    if re.search(r"(新闻|新聞|時事|时事|资讯|資訊|日報|日报|周報|周报|\bnews\b)", t, re.IGNORECASE):
        return "news"
    if re.search(r"(游戏|遊戲|实况|實況|攻略|\bgame\b|\bgaming\b)", t, re.IGNORECASE):
        return "game"
    if re.search(r"(测评|評測|開箱|开箱|硬件|显卡|顯卡|電腦|电脑|手机|手機|科技|\bai\b|\btech\b|\breview\b)", t, re.IGNORECASE):
        return "tech_digital"
    if re.search(r"(美食|料理|探店|食谱|食譜|做饭|做飯|\bfood\b|\bcooking\b)", t, re.IGNORECASE):
        return "food"
    if re.search(r"(音乐|音樂|翻唱|\bmv\b|\bmusic\b|\bsong\b)", t, re.IGNORECASE):
        return "music"
    if re.search(r"(足球|篮球|籃球|体育|體育|nba|f1|ufc|olympic|\bsports?\b)", t, re.IGNORECASE):
        return "sports"
    if re.search(r"(科普|历史|歷史|教程|教学|教學|\bscience\b|\bhistory\b|\beducation\b)", t, re.IGNORECASE):
        return "knowledge"
    if re.search(r"(汽车|汽車|试驾|試駕|新能源车|\bcar\b|\bauto\b|\bev\b)", t, re.IGNORECASE):
        return "car"
    if re.search(r"(猫咪|貓咪|小猫|小狗|宠物|寵物|萌宠|\bcat\b|\bdog\b|\bpets?\b)", t, re.IGNORECASE):
        return "animal"
    if re.search(r"(电影|電影|影评|影評|预告|預告|\bmovie\b|\bfilm\b|\btrailer\b)", t, re.IGNORECASE):
        return "cinephile"
    return "other"


def resolve_partition_info(video: dict[str, Any]) -> dict[str, Any]:
    """Resolve unified hierarchy (L1 domain -> L2 domain key -> L3 zone label) for a YouTube video."""
    genre = str(video.get("genre") or "").strip()
    title = str(video.get("title") or "")
    domain = resolve_domain(genre, title)
    l1_label = DOMAIN_LABELS.get(domain, "综合")
    sub_genre = re.sub(r"[^a-zA-Z0-9]+", "_", genre.lower()).strip("_")
    l2_key = f"d_{domain}"
    l2_label = l1_label
    l3_key = f"g_{sub_genre}" if sub_genre else l2_key
    # Unify zone key across watched videos (often with genre) and candidates (often genre="")
    l3_label = l1_label
    badge_label = genre or l1_label
    path_label = f"{l1_label} / {genre}" if genre and genre != l1_label else l1_label

    return {
        "domain": domain,
        "l1_label": l1_label,
        "l2_key": l2_key,
        "l2_label": l2_label,
        "l3_key": l3_key,
        "l3_label": l3_label,
        "raw_genre": genre,
        "badge_label": badge_label,
        "path_label": path_label,
    }


def is_time_sensitive_video(*, genre: str = "", title: str = "", keywords_json: str = "[]") -> bool:
    if (genre or "").strip().lower() == "news & politics":
        return True
    if _TIME_SENSITIVE_RE.search(title or ""):
        return True
    if keywords_json and keywords_json != "[]":
        try:
            kws = json.loads(keywords_json)
            if isinstance(kws, list):
                for k in kws:
                    if _TIME_SENSITIVE_RE.search(str(k)):
                        return True
        except Exception:
            pass
    return False


def build_user_partition_priors(
    watches: list[dict[str, Any]],
    now: int,
) -> tuple[dict[str, float], dict[str, float]]:
    """Compute time-decayed, Laplace-smoothed user watch priors for L2 and L3 keys."""
    l2_counts: dict[str, float] = {}
    l3_counts: dict[str, float] = {}
    for w in watches[:1000]:
        pinfo = resolve_partition_info(w)
        ts = int(w.get("last_watched_at") or now)
        age_days = max(0.0, (now - ts) / 86400.0)
        decay = max(0.05, math.exp(-math.log(2.0) * age_days / 30.0))
        sig = max(0.0, min(2.0, float(w.get("signal_weight") or 0.0)))
        if sig < 0.3:
            continue
        weight = decay * sig
        l2_key = pinfo["l2_key"]
        if l2_key and l2_key != "d_other":
            l2_counts[l2_key] = l2_counts.get(l2_key, 0.0) + weight
        l3_key = pinfo["l3_key"]
        if l3_key and l3_key != "d_other":
            l3_counts[l3_key] = l3_counts.get(l3_key, 0.0) + weight

    l2_total = sum(l2_counts.values()) + 20.0
    l3_total = sum(l3_counts.values()) + 30.0
    l2_priors = {k: round((v + 0.5) / l2_total, 4) for k, v in l2_counts.items()}
    l3_priors = {k: round((v + 0.25) / l3_total, 4) for k, v in l3_counts.items()}
    return l2_priors, l3_priors


def build_vw_shared_features(watches: list[dict[str, Any]], now: int) -> dict[str, Any]:
    """Build coarse, Laplace-smoothed user context features for VW |u namespace."""
    tz = datetime.timezone(datetime.timedelta(hours=8))
    hour = datetime.datetime.fromtimestamp(now, tz).hour
    if 6 <= hour < 12:
        tod = "morning"
    elif 12 <= hour < 18:
        tod = "afternoon"
    elif 18 <= hour < 24:
        tod = "evening"
    else:
        tod = "night"

    feats: dict[str, Any] = {
        "tod": tod,
        "cold": 1 if len(watches) < 10 else 0,
    }
    if not watches:
        return feats

    domain_counts: dict[str, float] = {}
    for w in watches[:1000]:
        d = resolve_domain(w.get("genre"), w.get("title") or "")
        if d == "other":
            continue
        ts = int(w.get("last_watched_at") or now)
        age_days = max(0.0, (now - ts) / 86400.0)
        decay = max(0.05, math.exp(-math.log(2.0) * age_days / 30.0))
        signal = max(0.0, min(1.5, float(w.get("signal_weight") or 0.0)))
        if signal < 0.3:
            continue
        domain_counts[d] = domain_counts.get(d, 0.0) + decay * signal
    total = sum(domain_counts.values()) + 13.0
    for d, cnt in domain_counts.items():
        feats[f"p_{d}"] = round((cnt + 1.0) / total, 4)
    return feats


def build_vw_action_features(
    video: dict[str, Any],
    *,
    is_regular_creator: bool,
    is_followed: bool,
    is_time_sensitive: bool,
    now: int,
    user_l2_priors: dict[str, float] | None = None,
    user_l3_priors: dict[str, float] | None = None,
) -> tuple[str, dict[str, Any]]:
    """Build unified partition action features for VW |a namespace."""
    pinfo = resolve_partition_info(video)
    domain = pinfo["domain"]
    genre = pinfo["raw_genre"]
    sub_genre = re.sub(r"[^a-zA-Z0-9]+", "_", genre.lower()).strip("_") or "none"

    views = max(5000, int(video.get("views") or 5000))
    if views < 10_000:
        views_b = "5k_1w"
    elif views < 50_000:
        views_b = "1w_5w"
    elif views < 200_000:
        views_b = "5w_20w"
    elif views < 1_000_000:
        views_b = "20w_100w"
    else:
        views_b = "100w_plus"

    pub = int(video.get("published") or 0)
    age_h = max(0.0, (now - pub) / 3600.0) if pub > 0 else 72.0
    if age_h <= 24.0:
        age_b = "0_24h"
    elif age_h <= 72.0:
        age_b = "1_3d"
    elif age_h <= 168.0:
        age_b = "3_7d"
    else:
        age_b = "7_14d"

    dur = int(video.get("duration") or 0)
    if dur <= 120:
        dur_b = "lt_2m"
    elif dur <= 600:
        dur_b = "2_10m"
    elif dur <= 1800:
        dur_b = "10_30m"
    else:
        dur_b = "gt_30m"

    feats: dict[str, Any] = {
        "domain": domain,
        "genre": sub_genre,
        "l2": pinfo["l2_key"],
        "l3": pinfo["l3_key"],
        "views_b": views_b,
        "log_views": round(min(1.5, max(0.0, (math.log10(views) - 3.7) / 3.0)), 4),
        "age_b": age_b,
        "dur_b": dur_b,
        "followed": 1 if is_followed else 0,
        "regular_up": 1 if is_regular_creator else 0,
        "timely": 1 if is_time_sensitive else 0,
    }
    if user_l2_priors:
        p2 = float(user_l2_priors.get(pinfo["l2_key"], 0.0))
        if p2 > 0.0:
            feats["u_l2_prior"] = round(p2, 4)
    if user_l3_priors:
        p3 = float(user_l3_priors.get(pinfo["l3_key"], 0.0))
        if p3 > 0.0:
            feats["u_l3_prior"] = round(p3, 4)
    return domain, feats
