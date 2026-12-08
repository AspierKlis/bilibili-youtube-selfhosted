# Copyright (c) 2023-2026 MikuInvidious Team
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Bilibili 3-level v2 partition taxonomy (L1 domain -> L2 pid_v2 -> L3 tid_v2) & freshness detector."""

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

# Official Bilibili v2 Level-2 primary partitions (pid_v2 -> (pid_name_v2, coarse L1 domain))
PID_V2_META: dict[int, tuple[str, str]] = {
    1001: ("影视", "cinephile"),
    1002: ("娱乐", "ent"),
    1003: ("音乐", "music"),
    1004: ("舞蹈", "ent"),
    1005: ("动画", "anime_acg"),
    1006: ("绘画", "anime_acg"),
    1007: ("鬼畜", "ent"),
    1008: ("游戏", "game"),
    1009: ("资讯", "news"),
    1010: ("知识", "knowledge"),
    1011: ("人工智能", "tech_digital"),
    1012: ("科技数码", "tech_digital"),
    1013: ("汽车", "car"),
    1014: ("时尚美妆", "ent"),
    1015: ("家装房产", "life"),
    1016: ("户外潮流", "life"),
    1017: ("健身", "sports"),
    1018: ("体育运动", "sports"),
    1019: ("手工", "life"),
    1020: ("美食", "food"),
    1021: ("小剧场", "cinephile"),
    1022: ("旅游出行", "life"),
    1023: ("三农", "life"),
    1024: ("动物", "animal"),
    1025: ("亲子", "life"),
    1026: ("健康", "knowledge"),
    1027: ("情感", "life"),
    1028: ("生活兴趣", "life"),
    1029: ("生活经验", "life"),
    1030: ("神秘学", "life"),
    1031: ("公益", "news"),
    1032: ("其他", "life"),
}

_PID_NAME_TO_DOMAIN: dict[str, str] = {name: dom for name, dom in PID_V2_META.values()}

# Built-in official v2 Level-3 sub-partitions (tid_v2 -> (pid_v2, pid_name_v2, tname_v2))
TID_V2_BUILTIN: dict[int, tuple[int, str, str]] = {
    2001: (1001, "影视", "影视解读"),
    2006: (1001, "影视", "AI影视"),
    2014: (1002, "娱乐", "娱乐综艺正片"),
    2020: (1003, "音乐", "翻唱"),
    2022: (1003, "音乐", "VOCALOID"),
    2028: (1004, "舞蹈", "宅舞"),
    2037: (1005, "动画", "同人动画"),
    2039: (1005, "动画", "cosplay"),
    2056: (1006, "绘画", "非二次元绘画"),
    2064: (1008, "游戏", "单人RPG游戏"),
    2066: (1008, "游戏", "单机主机类游戏"),
    2071: (1008, "游戏", "射击游戏"),
    2073: (1008, "游戏", "动作竞技游戏"),
    2078: (1008, "游戏", "沙盒类游戏"),
    2094: (1010, "知识", "科学科普"),
    2098: (1011, "人工智能", "AI杂谈"),
    2103: (1012, "科技数码", "工程机械"),
    2140: (1018, "体育运动", "体育资讯"),
    2149: (1020, "美食", "美食制作"),
    2152: (1020, "美食", "美食记录"),
    2154: (1021, "小剧场", "剧情演绎"),
    2156: (1021, "小剧场", "UP主小综艺"),
    2207: (1032, "其他", "随拍·综合"),
}

# Official legacy Bilibili partition tid -> coarse domain (fallback when v2 absent)
_TID_TO_DOMAIN: dict[int, str] = {
    # 科技数码
    188: "tech_digital",
    95: "tech_digital",
    230: "tech_digital",
    231: "tech_digital",
    232: "tech_digital",
    233: "tech_digital",
    189: "tech_digital",
    190: "tech_digital",
    191: "tech_digital",
    # 动画番剧
    1: "anime_acg",
    24: "anime_acg",
    25: "anime_acg",
    27: "anime_acg",
    32: "anime_acg",
    33: "anime_acg",
    47: "anime_acg",
    51: "anime_acg",
    86: "anime_acg",
    152: "anime_acg",
    153: "anime_acg",
    168: "anime_acg",
    170: "anime_acg",
    210: "anime_acg",
    253: "anime_acg",
    257: "anime_acg",
    # 游戏
    4: "game",
    17: "game",
    65: "game",
    121: "game",
    136: "game",
    171: "game",
    172: "game",
    173: "game",
    # 知识科普
    36: "knowledge",
    37: "knowledge",
    122: "knowledge",
    124: "knowledge",
    178: "knowledge",
    201: "knowledge",
    207: "knowledge",
    208: "knowledge",
    209: "knowledge",
    228: "knowledge",
    229: "knowledge",
    # 生活日常
    160: "life",
    21: "life",
    138: "life",
    161: "life",
    162: "life",
    174: "life",
    239: "life",
    250: "life",
    251: "life",
    254: "life",
    # 影视
    181: "cinephile",
    85: "cinephile",
    182: "cinephile",
    183: "cinephile",
    184: "cinephile",
    256: "cinephile",
    261: "cinephile",
    # 音乐
    3: "music",
    28: "music",
    29: "music",
    30: "music",
    31: "music",
    59: "music",
    130: "music",
    193: "music",
    243: "music",
    265: "music",
    # 美食
    211: "food",
    76: "food",
    180: "food",
    212: "food",
    213: "food",
    215: "food",
    # 动物
    217: "animal",
    75: "animal",
    218: "animal",
    219: "animal",
    220: "animal",
    221: "animal",
    222: "animal",
    # 运动
    234: "sports",
    164: "sports",
    235: "sports",
    236: "sports",
    237: "sports",
    238: "sports",
    249: "sports",
    # 汽车
    223: "car",
    176: "car",
    240: "car",
    245: "car",
    247: "car",
    248: "car",
    # 娱乐/舞蹈/鬼畜/时尚
    5: "ent",
    119: "ent",
    129: "ent",
    155: "ent",
    20: "ent",
    22: "ent",
    26: "ent",
    71: "ent",
    126: "ent",
    137: "ent",
    154: "ent",
    156: "ent",
    157: "ent",
    158: "ent",
    159: "ent",
    198: "ent",
    199: "ent",
    200: "ent",
    216: "ent",
    241: "ent",
    242: "ent",
    252: "ent",
    255: "ent",
    # 资讯热点
    202: "news",
    203: "news",
    204: "news",
    205: "news",
    206: "news",
}

_TNAME_FALLBACK: dict[str, str] = {
    "数码": "tech_digital",
    "软件应用": "tech_digital",
    "计算机技术": "tech_digital",
    "科工机械": "tech_digital",
    "极客DIY": "tech_digital",
    "动漫杂谈": "anime_acg",
    "同人·手书": "anime_acg",
    "MAD·AMV": "anime_acg",
    "MMD·3D": "anime_acg",
    "特摄": "anime_acg",
    "单机游戏": "game",
    "网络游戏": "game",
    "手机游戏": "game",
    "电子竞技": "game",
    "科学科普": "knowledge",
    "人文历史": "knowledge",
    "社科·法律·心理": "knowledge",
    "财经商业": "knowledge",
    "校园学习": "knowledge",
    "职业职场": "knowledge",
    "日常": "life",
    "搞笑": "life",
    "出行": "life",
    "三农": "life",
    "手工": "life",
    "绘画": "life",
    "影视杂谈": "cinephile",
    "影视剪辑": "cinephile",
    "小剧场": "cinephile",
    "资讯": "news",
    "热点": "news",
    "环球": "news",
    "社会": "news",
}

# News / information / trailer partitions are strictly time-sensitive
_TIME_SENSITIVE_TIDS = frozenset({51, 170, 184, 202, 203, 204, 205, 206})
_TIME_SENSITIVE_V2_TIDS = frozenset({2140})

_TIME_SENSITIVE_RE = re.compile(
    r"(日报|周报|月报|早报|晚报|新闻|资讯|快讯|速报|热点|时事|今日|今天|本周|"
    r"新番推荐|新番导视|新番扫雷|新番前瞻|新番盘点|新番点评|新番吐槽|"
    r"[一四七十14710]{1,2}月新番|季度新番|"
    r"发布会|首发评测|战报|行情|大事件|更新公告|版本前瞻|前瞻直播|今日份|每周必看|"
    r"本周必看|周末必看|最新消息|突发|刚刚)",
    re.IGNORECASE,
)


def resolve_domain(
    tid: int | None,
    tname: str | None = "",
    *,
    pid_v2: int | None = 0,
    tid_v2: int | None = 0,
    pid_name_v2: str | None = "",
    tname_v2: str | None = "",
) -> str:
    """Map Bilibili v2 (pid_v2/tid_v2) or legacy (tid/tname) partition to one of 13 coarse domains."""
    pv2 = int(pid_v2 or 0)
    tv2 = int(tid_v2 or 0)
    if pv2 and pv2 in PID_V2_META:
        return PID_V2_META[pv2][1]
    if tv2 and tv2 in TID_V2_BUILTIN:
        mapped_pid = TID_V2_BUILTIN[tv2][0]
        if mapped_pid in PID_V2_META:
            return PID_V2_META[mapped_pid][1]
    pn = (pid_name_v2 or "").strip()
    if pn and pn in _PID_NAME_TO_DOMAIN:
        return _PID_NAME_TO_DOMAIN[pn]
    if tid:
        d = _TID_TO_DOMAIN.get(int(tid))
        if d:
            return d
    for tn in ((tname_v2 or "").strip(), (tname or "").strip()):
        if tn and tn in _TNAME_FALLBACK:
            return _TNAME_FALLBACK[tn]
    return "other"


def resolve_partition_info(video: dict[str, Any]) -> dict[str, Any]:
    """Resolve 3-level partition hierarchy (L1 domain -> L2 pid_v2 -> L3 tid_v2) for a video dict."""
    tid = int(video.get("tid") or 0)
    tname = str(video.get("tname") or "").strip()
    pid_v2 = int(video.get("pid_v2") or video.get("pidv2") or 0)
    pid_name_v2 = str(video.get("pid_name_v2") or video.get("pidnamev2") or "").strip()
    tid_v2 = int(video.get("tid_v2") or video.get("tidv2") or 0)
    tname_v2 = str(video.get("tname_v2") or video.get("tnamev2") or "").strip()

    if tid_v2 > 0 and tid_v2 in TID_V2_BUILTIN:
        b_pid, b_pname, b_tname = TID_V2_BUILTIN[tid_v2]
        if pid_v2 <= 0:
            pid_v2 = b_pid
        if not pid_name_v2:
            pid_name_v2 = b_pname
        if not tname_v2:
            tname_v2 = b_tname

    domain = resolve_domain(
        tid,
        tname,
        pid_v2=pid_v2,
        tid_v2=tid_v2,
        pid_name_v2=pid_name_v2,
        tname_v2=tname_v2,
    )
    l1_label = DOMAIN_LABELS.get(domain, "综合")
    l2_key = f"p{pid_v2}" if pid_v2 > 0 else f"d_{domain}"
    l2_label = pid_name_v2 or (PID_V2_META[pid_v2][0] if pid_v2 in PID_V2_META else "") or l1_label
    if tid_v2 > 0:
        l3_key = f"v{tid_v2}"
    elif tid > 0:
        l3_key = f"t{tid}"
    else:
        l3_key = "t0"
    l3_label = tname_v2 or tname or l2_label
    badge_label = tname_v2 or tname or l2_label or l1_label
    if l2_label and l3_label and l2_label != l3_label:
        path_label = f"{l2_label} / {l3_label}"
    else:
        path_label = l3_label or l1_label

    return {
        "domain": domain,
        "l1_label": l1_label,
        "pid_v2": pid_v2,
        "tid_v2": tid_v2,
        "l2_key": l2_key,
        "l2_label": l2_label,
        "l3_key": l3_key,
        "l3_label": l3_label,
        "badge_label": badge_label,
        "path_label": path_label,
    }


def is_time_sensitive_video(
    *,
    tid: int | None = 0,
    title: str = "",
    tname: str = "",
    tags_json: str = "[]",
    pid_v2: int | None = 0,
    tid_v2: int | None = 0,
    pid_name_v2: str = "",
    tname_v2: str = "",
) -> bool:
    """Detect time-sensitive content (news, daily/weekly reports, seasonal anime guides, etc.)."""
    if pid_v2 and int(pid_v2) == 1009:
        return True
    if tid_v2 and int(tid_v2) in _TIME_SENSITIVE_V2_TIDS:
        return True
    if tid and int(tid) in _TIME_SENSITIVE_TIDS:
        return True
    if _TIME_SENSITIVE_RE.search(title or ""):
        return True
    for label in (tname, tname_v2, pid_name_v2):
        if label and ("资讯" in label or "热点" in label or "预告" in label):
            return True
    if tags_json and tags_json != "[]":
        try:
            tags = json.loads(tags_json)
            if isinstance(tags, list):
                for t in tags:
                    if _TIME_SENSITIVE_RE.search(str(t)):
                        return True
        except Exception:
            pass
    return False


def build_user_partition_priors(
    watches: list[dict[str, Any]],
    now: int,
) -> tuple[dict[str, float], dict[str, float]]:
    """Compute time-decayed, Laplace-smoothed user watch priors for L2 (pid_v2) and L3 (tid_v2) keys."""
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
        if l3_key and l3_key != "t0":
            l3_counts[l3_key] = l3_counts.get(l3_key, 0.0) + weight

    l2_total = sum(l2_counts.values()) + 20.0
    l3_total = sum(l3_counts.values()) + 30.0
    l2_priors = {k: round((v + 0.5) / l2_total, 4) for k, v in l2_counts.items()}
    l3_priors = {k: round((v + 0.25) / l3_total, 4) for k, v in l3_counts.items()}
    return l2_priors, l3_priors


def build_vw_shared_features(
    watches: list[dict[str, Any]],
    now: int,
) -> dict[str, Any]:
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

    # Laplace-smoothed + 30-day half-life time-decayed coarse domain priors
    domain_counts: dict[str, float] = {}
    for w in watches[:1000]:
        d = resolve_domain(
            w.get("tid"),
            w.get("tname"),
            pid_v2=w.get("pid_v2") or w.get("pidv2"),
            tid_v2=w.get("tid_v2") or w.get("tidv2"),
            pid_name_v2=w.get("pid_name_v2") or w.get("pidnamev2"),
            tname_v2=w.get("tname_v2") or w.get("tnamev2"),
        )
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
    """Build 3-level partition action features for VW |a namespace (NO noisy legacy tid when tid_v2 exists)."""
    pinfo = resolve_partition_info(video)
    domain = pinfo["domain"]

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

    pub = int(video.get("pubdate") or 0)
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
