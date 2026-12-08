# Copyright (c) 2023-2026 MikuInvidious Team
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Persistent keyword filter for hiding unwanted videos, search results, and comments."""

import json
import re
from pathlib import Path

_LEGACY_DATA_FILE = Path("/app/data/blocked_keywords.json")
_PREF_KEY = "blocked_keywords"
# Per-user compiled matcher cache: {uid: (raw_json, plain_list, regex_list)}
_matcher_cache: dict[int, tuple[str, list[str], list[re.Pattern[str]]]] = {}

DEFAULT_BLOCKED_KEYWORDS: list[str] = [
    # 民族情绪 / 战狼 / 宏大叙事 / 对立标签 / 贬称（不尊重他国与群体）
    "小粉红", "粉红", "战狼", "恨国", "恨国党", "公知", "精美", "精日",
    "汉奸", "卖国", "卖国贼", "狗罕见", "罕见", "走狗", "带路党", "二鬼子", "买办",
    "辱华", "乳华", "反华", "境外势力", "1450", "50万", "五十万", "殖人", "润人", "润学", "润出国",
    "崇洋媚外", "洋大人", "膝盖生根", "跪久了", "跪族", "站不起来", "牧羊犬",
    "递刀子", "棋子", "输不起", "赢麻", "赢麻了", "赢学", "双赢", "赢两次",
    "民族主义", "民族情绪", "仇日", "仇美", "反美", "反日", "打倒美帝",
    "美帝", "漂亮国", "丑国", "鹰酱", "白皮", "黑鬼", "尼哥",
    "小日本", "小日子", "脚盆鸡", "脚盆", "倭寇", "倭奴", "日本鬼子", "鬼子", "霓虹国",
    "棒子", "南朝鲜", "偷国", "泡菜国", "阿三", "三哥", "恒河水",
    "大毛", "二毛", "毛子", "约翰牛", "高卢鸡", "台蛙", "蛙蛙", "弯弯", "港灿",
    "昂撒", "白左", "圣母婊", "觉醒年代", "正能量", "爱国情怀", "爱国教育",
    "爱国流量", "勿忘国耻", "犯我中华", "虽远必诛", "大国崛起", "厉害了我的国",
    "遥遥领先", "卡脖子", "东升西降", "百年未有之大变局", "文化自信",
    "制度优势", "意识形态", "颜色革命", "认知战", "认知作战", "舆论战", "信息战",
    # 日本相关政治 / 历史敏感 / 对立引战号
    "高市早苗", "高市", "安倍晋三", "麻生太郎", "菅义伟", "河野太郎", "岸田", "石破茂",
    "靖国神社", "靖国", "参拜靖国", "日本右翼", "军国主义", "皇军", "自卫队",
    "核污水", "核废水", "排海", "福岛核", "东电", "钓鱼岛", "侵华", "731部队",
    "南京大屠杀", "九一八", "卢沟桥", "抗日神剧", "日本网友", "日网热议", "日媒评", "岛国又",
    # 评论区常见反讽 / 阴阳怪气 / 键政黑话
    "反思怪", "定体问", "这下不得不", "早该管管了", "上面的本意是好的",
    "含赵量", "赵家人", "铁拳", "下大棋", "一盘大棋", "大棋党", "大棋", "资本局",
    "精神美国人", "精神日本人", "精神外国人", "太平洋没加盖",
    "怎么不润", "收了多少钱", "发了多少", "狗粮", "拿钱发帖", "外务省",
    "经费到账", "忠橙", "这盛世", "恶意讨薪", "恶意返乡", "灵活就业",
    "孝死", "太典了", "典中典",
    # 政治 / 时政 / 键政 / 政论与情绪营销号
    "键政", "时政", "政论", "政治局", "两会", "人大代表", "政协",
    "国务院", "外交部", "国防部", "国台办", "中宣部", "发改委",
    "台海", "统一台湾", "武统", "台独", "港独", "疆独", "藏独",
    "两岸关系", "一国两制", "南海局势", "仁爱礁", "黄岩岛",
    "俄乌", "乌俄", "巴以", "加沙", "以色列", "哈马斯", "黎巴嫩",
    "北约", "美联储", "白宫", "国会山", "特朗普", "川普", "拜登",
    "哈里斯", "普京", "泽连斯基", "佩洛西", "赖清德", "蔡英文",
    "制裁中国", "关税战", "贸易战", "芯片战", "地缘政治", "国际局势",
    "军事评论", "军情", "兵棋推演", "局势变了", "彻底崩了", "建议全网推广",
    "观察者网", "观网", "沈逸", "张维为", "金灿荣", "陈平",
    "司马南", "胡锡进", "心医林霖", "波士顿圆脸", "赛雷", "乌合麒麟",
    "共青团中央", "紫光阁", "环球时报", "参考消息", "新华社", "人民日报",
    "央视新闻", "政知见", "玉渊谭天", "牛弹琴", "占豪",
    # 性别 / 阶层 / 意识形态对立
    "打拳", "女拳", "田园女权", "普信男", "男女对立", "阶级对立",
    "资本主义", "社会主义", "马克思主义", "共产主义", "极左", "极右",
    # 正则表达式规则（以 re: 开头，精准匹配变体与反讽组合）
    r"re:日本.{0,8}(气急败坏|崩溃|热议|网友|政客|右翼|投降|谢罪|经济崩溃|完了)",
    r"re:(中国|祖国|中方).{0,6}(必胜|崛起|霸气|硬气|反制|出手|警告|沸腾)",
    r"re:(美|日|台|韩|菲|欧).{0,4}(急了|破防|慌了|吓尿|傻眼|坐不住)",
]


def _resolve_uid(user_id: int | None = None) -> int:
    if user_id is not None:
        return int(user_id)
    try:
        from quart import has_request_context, session

        if has_request_context():
            return int(session.get("user_id") or 1)
    except Exception:
        pass
    return 1


def _clean_keywords(keywords: list[str]) -> list[str]:
    cleaned: list[str] = []
    seen: set[str] = set()
    for kw in keywords:
        s = str(kw).strip()
        low = s.lower()
        if s and low not in seen:
            seen.add(low)
            cleaned.append(s)
    return cleaned


def _save_keywords(keywords: list[str], *, user_id: int | None = None) -> list[str]:
    from miku.reco.store import set_pref

    uid = _resolve_uid(user_id)
    cleaned = _clean_keywords(keywords)
    set_pref(_PREF_KEY, json.dumps(cleaned, ensure_ascii=False), user_id=uid)
    _matcher_cache.pop(uid, None)
    return cleaned


def _load_raw_json(uid: int) -> str:
    from miku.reco.store import get_pref

    raw = get_pref(_PREF_KEY, "__MISSING__", user_id=uid)
    if raw != "__MISSING__":
        return raw
    # One-time migration for owner (id=1) from legacy global file; other users start completely empty.
    if uid == 1:
        seed = DEFAULT_BLOCKED_KEYWORDS
        if _LEGACY_DATA_FILE.exists():
            try:
                loaded = json.loads(_LEGACY_DATA_FILE.read_text(encoding="utf-8"))
                if isinstance(loaded, list):
                    seed = loaded
            except Exception:
                pass
        cleaned = _save_keywords(seed, user_id=1)
        return json.dumps(cleaned, ensure_ascii=False)
    cleaned = _save_keywords([], user_id=uid)
    return json.dumps(cleaned, ensure_ascii=False)


def get_keywords(*, user_id: int | None = None) -> list[str]:
    """Return the deduplicated list of blocked keywords strictly for user_id."""
    uid = _resolve_uid(user_id)
    raw = _load_raw_json(uid)
    try:
        data = json.loads(raw)
        if isinstance(data, list):
            return [str(x).strip() for x in data if str(x).strip()]
    except Exception:
        pass
    return []


def add_keyword(keyword: str, *, user_id: int | None = None) -> list[str]:
    """Add a keyword (case-insensitive deduplication) and persist for user_id."""
    uid = _resolve_uid(user_id)
    kw = (keyword or "").strip()
    if not kw:
        return get_keywords(user_id=uid)
    current = get_keywords(user_id=uid)
    current.append(kw)
    return _save_keywords(current, user_id=uid)


def remove_keyword(keyword: str, *, user_id: int | None = None) -> list[str]:
    """Remove a keyword (case-insensitive) and persist for user_id."""
    uid = _resolve_uid(user_id)
    target = (keyword or "").strip().lower()
    current = [k for k in get_keywords(user_id=uid) if k.lower() != target]
    return _save_keywords(current, user_id=uid)


def merge_default_keywords(*, user_id: int | None = None) -> list[str]:
    """Merge built-in default keywords into user_id's keyword list."""
    uid = _resolve_uid(user_id)
    current = get_keywords(user_id=uid)
    return _save_keywords(current + DEFAULT_BLOCKED_KEYWORDS, user_id=uid)


def _compile_matchers(*, user_id: int | None = None) -> tuple[list[str], list[re.Pattern[str]]]:
    uid = _resolve_uid(user_id)
    raw = _load_raw_json(uid)
    cached = _matcher_cache.get(uid)
    if cached is not None and cached[0] == raw:
        return cached[1], cached[2]

    plain: list[str] = []
    regexes: list[re.Pattern[str]] = []
    try:
        kws = json.loads(raw)
        if not isinstance(kws, list):
            kws = []
    except Exception:
        kws = []
    for item in kws:
        kw = str(item).strip()
        if not kw:
            continue
        if kw.startswith("re:") and len(kw) > 3:
            try:
                regexes.append(re.compile(kw[3:], re.IGNORECASE))
            except re.error:
                plain.append(kw.lower())
        else:
            plain.append(kw.lower())
    _matcher_cache[uid] = (raw, plain, regexes)
    return plain, regexes


def _is_hit(text: str, plain: list[str], regexes: list[re.Pattern[str]]) -> bool:
    low = text.lower()
    if any(kw in low for kw in plain):
        return True
    return any(rx.search(text) for rx in regexes)


def matches_blocked(text: str | None, *, user_id: int | None = None) -> bool:
    """Return True if *text* contains any blocked keyword or regex for user_id."""
    if not text:
        return False
    plain, regexes = _compile_matchers(user_id=user_id)
    return _is_hit(str(text), plain, regexes)


def filter_videos(items: list[dict], *, user_id: int | None = None) -> list[dict]:
    """Filter out video/live/article/user cards matching any blocked keyword for user_id."""
    plain, regexes = _compile_matchers(user_id=user_id)
    if (not plain and not regexes) or not items:
        return items
    kept: list[dict] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        owner = item.get("owner") if isinstance(item.get("owner"), dict) else {}
        haystack = " ".join(
            str(x)
            for x in (
                item.get("title"),
                item.get("author"),
                item.get("uname"),
                item.get("desc"),
                item.get("summary"),
                owner.get("name"),
            )
            if x
        )
        if haystack and _is_hit(haystack, plain, regexes):
            continue
        kept.append(item)
    return kept


def filter_comments(replies: list[dict], *, user_id: int | None = None) -> list[dict]:
    """Recursively filter out comments and sub-replies matching any blocked keyword for user_id."""
    plain, regexes = _compile_matchers(user_id=user_id)
    if (not plain and not regexes) or not replies:
        return replies

    def _walk(items: list[dict]) -> list[dict]:
        kept: list[dict] = []
        for r in items:
            if not isinstance(r, dict):
                continue
            msg = str((r.get("content") or {}).get("message") or "")
            uname = str((r.get("member") or {}).get("uname") or "")
            haystack = f"{msg} {uname}"
            if _is_hit(haystack, plain, regexes):
                continue
            sub = r.get("replies")
            if isinstance(sub, list) and sub:
                r = dict(r)
                r["replies"] = _walk(sub)
            kept.append(r)
        return kept

    return _walk(replies)
