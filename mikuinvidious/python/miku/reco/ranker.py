# Copyright (c) 2023-2026 MikuInvidious Team
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Unified Adaptive Calibrated MMR (UAC-MMR) recommendation ranker."""

from __future__ import annotations

import math
import random
import uuid
from collections import Counter, defaultdict
from collections.abc import Callable
from typing import Any

from miku.core.keyword_filter import filter_videos

from .db import dot_vec, unpack_vec
from .feedback import build_feedback_sets, name_family
from .head_order import reorder_head
from .recall import wake_worker
from .store import (
    MIN_VIEWS_FLOOR,
    fetch_ranker_snapshot,
    log_bandit_slate,
)
from .taxonomy import (
    DOMAIN_LABELS,
    build_vw_action_features,
    build_vw_shared_features,
    is_time_sensitive_video,
    resolve_partition_info,
)
from .topic_focus import BLOCK_HOME_GAME_PREF, TOPIC_FOCUS_PREF, allows_home_partition, personal_focus_enabled

TIMELY_NORMAL_MAX_AGE_SEC = 24 * 3600
TIMELY_REGULAR_MAX_AGE_SEC = 48 * 3600

FAST_HALF_LIFE_SEC = 14 * 86400
SLOW_HALF_LIFE_SEC = 60 * 86400

# ---- UAC-MMR 默认超参数（可通过 params 覆盖用于离线调优）----
DEFAULT_PARAMS: dict[str, Any] = {
    "m0_cold": 8.0,                 # 冷启动平滑总权重
    "tau_auth": 1.5,                # 有效 UP 主置信度半饱和常数（1 UP=0, 2 UP=0.40）
    "n0_conc": 2.3,                 # 逆 HHI 集中度拐点
    "temp_beta": 0.98,              # 目标分区分布温度缩放
    "cal_smooth": 0.05,             # KL 校准平滑项 alpha_sm
    "lambda_cal": 0.48,             # 校准拉力权重
    "lambda_div_base": 0.35,        # 去重惩罚基准权重
    "lambda_div_c_damp": 0.50,      # 集中型用户去重惩罚衰减系数
    "theta_hard": 0.86,             # 硬重复拦截阈值
    "theta_soft_base": 0.52,        # 软去重基准阈值
    "theta_soft_c_gain": 0.18,      # 集中度对软去重阈值的放宽幅度
    "theta_soft_q_gain": 0.10,      # 目标占比对软去重阈值的放宽幅度
    "auth_3d_base": 0.45,           # 跨页 3 天作者衰减基准底数
    "auth_3d_c_gain": 0.38,         # 集中度对跨页作者衰减的放宽幅度
    "auth_page_base": 0.12,         # 页内同作者衰减基准底数
    "auth_page_c_gain": 0.45,       # 集中度对页内同作者衰减的放宽幅度
    "char_decay_base": 0.85,        # 跨页同角色衰减底数
    "char_decay_c_gain": 0.08,      # 集中度对跨页同角色衰减的放宽幅度
    "pinned_page_max": 2,           # 单页置顶 UP 主新稿上限
    "eps_c_damp": 0.85,             # 集中度对探索预算的压缩系数
    "eps_cold_boost": 0.40,         # 冷启动不确定性对探索预算的补充
    "eps_base": {"focused": 0.08, "balanced": 0.25, "explore": 0.50},
    "eps_min": {"focused": 0.03, "balanced": 0.06, "explore": 0.18},
    "tau_noise": {"focused": 0.03, "balanced": 0.06, "explore": 0.10},
}

CHAR_WINDOW_SERVED = 168
HIST_VECS_MAX = 12
GLOBAL_EXEMPLARS_MAX = 6
EMB_CANDIDATES_PER_L3 = 180
EMB_EXPLORE_PER_L3 = 20
CHAR_DECAY_TOP_N = 400
SLATE_GLOBAL_TOP = 150
SLATE_MIN_ZONE_Q = 0.02

MAIN_FOOD_SHARE = 0.05          # 占有效兴趣 ≥ 5% 即可触发单次踩的软降权保护
SOFT_AUTHOR_PENALTY = 0.35      # 踩 1 条视频：该 UP 其它视频 30 天内软降权
MAX_PER_BVID_3D = 2             # 同一条视频 3 天内最多曝光 2 次

_BROAD_PARTITIONS = {
    "其他游戏", "随拍·综合", "其他vlog", "综合", "其他",
} | set(DOMAIN_LABELS.values())


def _norm_title(text: str) -> str:
    return "".join(ch.lower() for ch in (text or "") if ch.isalnum())


def _format_duration(sec: int) -> str:
    if not sec or sec <= 0:
        return ""
    h, rem = divmod(int(sec), 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def _norm_vec(blob: bytes | None) -> list[float] | None:
    """解包并校验 L2 归一化向量。"""
    if not blob:
        return None
    vec = unpack_vec(blob)
    if not vec:
        return None
    nn = math.sumprod(vec, vec)
    if nn <= 1e-12:
        return None
    if abs(nn - 1.0) <= 0.02:
        return vec
    inv = 1.0 / math.sqrt(nn)
    return [x * inv for x in vec]


def _recent_char_reps(
    recent_rows: list[dict[str, Any]], *, char_sim: float
) -> dict[str, list[list[Any]]]:
    """把最近几页推过的条目按 char_sim 归成同角色代表：{l3: [[vec, 出现次数], ...]}。"""
    reps_by_l3: dict[str, list[list[Any]]] = defaultdict(list)
    for row in recent_rows:
        vec = _norm_vec(row.get("embedding"))
        if vec is None:
            continue
        l3 = str(row.get("l3") or "")
        for rep in reps_by_l3[l3]:
            if dot_vec(vec, rep[0]) > char_sim:
                rep[1] += 1
                break
        else:
            reps_by_l3[l3].append([vec, 1])
    for reps in reps_by_l3.values():
        reps.sort(key=lambda rep: rep[1], reverse=True)
    return dict(reps_by_l3)


def _char_penalty(
    nvec: list[float] | None, reps: list[list[Any]], *, char_sim: float, decay: float
) -> float:
    if nvec is None or not reps:
        return 1.0
    max_cnt = 0
    for rep_vec, cnt in reps:
        if cnt <= max_cnt:
            break
        if dot_vec(nvec, rep_vec) > char_sim:
            max_cnt = cnt
    return (decay ** min(max_cnt, 6)) if max_cnt > 0 else 1.0


def _passes_freshness_gate(cand: dict[str, Any], *, now: int, is_regular: bool) -> tuple[bool, bool]:
    """Enforce publication sanity and time-sensitive 24h/48h freshness policy."""
    pub = int(cand.get("pubdate") or 0)
    if pub <= 0 or pub > now + 600:
        return False, False
    age_sec = max(0, now - pub)
    is_timely = is_time_sensitive_video(
        tid=cand.get("tid"),
        title=cand.get("title") or "",
        tname=cand.get("tname") or "",
        tags_json=cand.get("tags_json") or "[]",
        pid_v2=cand.get("pid_v2"),
        tid_v2=cand.get("tid_v2"),
        pid_name_v2=cand.get("pid_name_v2") or "",
        tname_v2=cand.get("tname_v2") or "",
    )
    if is_timely:
        max_age = TIMELY_REGULAR_MAX_AGE_SEC if is_regular else TIMELY_NORMAL_MAX_AGE_SEC
        if age_sec > max_age:
            return False, True
    return True, is_timely


def _cluster_by_avg_linkage(
    entries: list[tuple[int, float, list[float]]],
    threshold: float = 0.56,
) -> list[dict[str, Any]]:
    """对大杂烩分区按 average-linkage 聚类，保留 >=2 位不同 UP 主的子簇。"""
    if len(entries) < 2:
        return []
    items = sorted(entries, key=lambda x: x[1], reverse=True)[:60]
    n = len(items)
    sim_mat = [[0.0] * n for _ in range(n)]
    for i in range(n):
        vi = items[i][2]
        for j in range(i + 1, n):
            s = dot_vec(vi, items[j][2])
            sim_mat[i][j] = s
            sim_mat[j][i] = s

    clusters: list[list[int]] = [[i] for i in range(n)]
    while len(clusters) > 1:
        best_avg = threshold - 1e-9
        best_pair: tuple[int, int] | None = None
        for a in range(len(clusters)):
            ca = clusters[a]
            for b in range(a + 1, len(clusters)):
                cb = clusters[b]
                total_sim = sum(sim_mat[i][j] for i in ca for j in cb)
                avg_sim = total_sim / (len(ca) * len(cb))
                if avg_sim > best_avg:
                    best_avg = avg_sim
                    best_pair = (a, b)
        if best_pair is None or best_avg < threshold:
            break
        a, b = best_pair
        clusters[a] = clusters[a] + clusters[b]
        clusters.pop(b)

    qualified: list[dict[str, Any]] = []
    for cl in clusters:
        authors = {items[idx][0] for idx in cl}
        if len(authors) < 2:
            continue
        n_authors = len(authors)
        sorted_vecs = [items[idx][2] for idx in sorted(cl, key=lambda idx: items[idx][1], reverse=True)[:HIST_VECS_MAX]]
        qualified.append(
            {
                "author_count": n_authors,
                "confidence": n_authors / (n_authors + 1.5),
                "vecs": sorted_vecs,
            }
        )
    return qualified


def _compute_quality_and_freshness(cand: dict[str, Any], *, now: int) -> tuple[float, float]:
    views = max(1000, int(cand.get("views") or 1000))
    danmaku = max(0, int(cand.get("danmaku") or 0))
    v_score = min(1.0, max(0.0, (math.log10(views) - 3.5) / 2.8))
    dm_ratio = min(1.0, (danmaku / max(views, 1)) / 0.008)
    q_score = 0.85 * v_score + 0.15 * dm_ratio

    pub = int(cand.get("pubdate") or now)
    age_days = max(0.0, (now - pub) / 86400.0)
    f_score = max(0.15, 0.5 ** (age_days / 30.0))
    return q_score, f_score


def _compute_user_profile(
    snap: dict[str, Any],
    *,
    fb_filters: dict[str, Any],
    level: str,
    cfg: dict[str, Any],
) -> dict[str, Any]:
    """计算双时间尺度权重、有效 UP 主置信度、逆 HHI 集中度 c(u) 与自适应探索预算。"""
    now = int(snap["now"])
    blocked_bvids: set[str] = fb_filters["bvids"]
    blocked_authors: set[int] = fb_filters["authors"]

    sources = list(snap.get("effective_watches") or []) + list(snap.get("fav_watches") or [])
    author_weights_global: Counter[int] = Counter()
    by_zone: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"author_w": Counter(), "total_w": 0.0, "vecs": [], "entries": []}
    )
    global_vecs: list[tuple[float, list[float]]] = []
    total_mass = 0.0

    for raw in sources:
        aid = int(raw.get("author_id") or 0)
        bv = str(raw.get("bvid") or "")
        if bv in blocked_bvids or (aid > 0 and aid in blocked_authors):
            continue
        watched_at = int(raw.get("last_watched_at") or now)
        age_sec = max(0, now - watched_at)
        decay = 0.6 * (0.5 ** (age_sec / FAST_HALF_LIFE_SEC)) + 0.4 * (0.5 ** (age_sec / SLOW_HALF_LIFE_SEC))
        sig = max(0.2, float(raw.get("signal_weight") or 0.5))
        w = sig * decay
        total_mass += w

        if aid > 0:
            author_weights_global[aid] += w

        nvec = _norm_vec(raw.get("embedding"))
        if nvec is not None:
            global_vecs.append((w, nvec))

        pinfo = resolve_partition_info(raw)
        l3 = (pinfo["l3_label"] or "").strip()
        if not l3 or aid <= 0:
            continue
        zb = by_zone[l3]
        zb["author_w"][aid] += w
        zb["total_w"] += w
        if nvec is not None:
            zb["vecs"].append((w, nvec))
            zb["entries"].append((aid, w, nvec))

    m0 = float(cfg["m0_cold"])
    kappa = total_mass / (total_mass + m0) if total_mass > 0 else 0.0
    tau_a = float(cfg["tau_auth"])

    zone_info: dict[str, dict[str, Any]] = {}
    zone_eff_w: dict[str, float] = {}
    for l3, data in by_zone.items():
        aw = data["author_w"]
        sum_w = sum(aw.values())
        sum_sq = sum(v * v for v in aw.values())
        n_auth = (sum_w * sum_w / sum_sq) if sum_sq > 1e-12 else 1.0
        gamma = max(0.0, n_auth - 1.0) / (max(0.0, n_auth - 1.0) + tau_a)

        is_broad = l3 in _BROAD_PARTITIONS
        clusters: list[dict[str, Any]] = []
        if is_broad:
            clusters = _cluster_by_avg_linkage(data["entries"], threshold=0.56)
            if not clusters:
                gamma = 0.0
        vecs = [v for _, v in sorted(data["vecs"], key=lambda x: x[0], reverse=True)[:HIST_VECS_MAX]]
        zone_info[l3] = {
            "is_broad": is_broad,
            "clusters": clusters,
            "vecs": vecs,
            "n_auth": n_auth,
            "gamma": gamma,
            "total_w": data["total_w"],
        }
        if data["total_w"] * gamma > 0.0:
            zone_eff_w[l3] = data["total_w"] * gamma

    # 极端兜底：如果用户全站只看 1 个 UP 主导致有效分区权重过低，给弱分区权重配合全局语义兜底
    sum_zone_eff = sum(zone_eff_w.values())
    if sum_zone_eff < 0.5 and by_zone:
        zone_eff_w = {l3: d["total_w"] * 0.15 for l3, d in by_zone.items() if d["total_w"] > 0}
        sum_zone_eff = sum(zone_eff_w.values())

    p_hat: dict[str, float] = {}
    if sum_zone_eff > 1e-12:
        p_hat = {l3: w / sum_zone_eff for l3, w in zone_eff_w.items()}

    hhi = sum(p * p for p in p_hat.values()) if p_hat else 0.0
    n2_eff = (1.0 / hhi) if hhi > 1e-12 else 1.0
    n0 = float(cfg["n0_conc"])
    c_user = kappa * (1.0 / (1.0 + (max(0.0, n2_eff - 1.0) / n0) ** 2)) if p_hat else 0.0

    eps_base = float(cfg["eps_base"].get(level, 0.25))
    eps_min = float(cfg["eps_min"].get(level, 0.06))
    epsilon = min(
        0.85,
        max(
            eps_min,
            eps_base * (1.0 - float(cfg["eps_c_damp"]) * c_user)
            + float(cfg["eps_cold_boost"]) * (1.0 - kappa),
        ),
    )

    fam_share: dict[str, float] = defaultdict(float)
    for l3, p in p_hat.items():
        fam_share[name_family(l3)] += p

    global_exemplars = [
        v for _, v in sorted(global_vecs, key=lambda x: x[0], reverse=True)[:GLOBAL_EXEMPLARS_MAX]
    ]

    return {
        "total_mass": total_mass,
        "kappa": kappa,
        "n2_eff": n2_eff,
        "c_user": c_user,
        "epsilon": epsilon,
        "p_hat": p_hat,
        "fam_share": dict(fam_share),
        "zone_info": zone_info,
        "author_weights": dict(author_weights_global),
        "global_exemplars": global_exemplars,
    }


def _build_target_distribution(
    p_hat: dict[str, float],
    eligible_zones: set[str],
    arms: dict[str, tuple[float, float]],
    epsilon: float,
    cfg: dict[str, Any],
    soft_zone_penalties: dict[str, float],
) -> tuple[dict[str, float], dict[str, float]]:
    """构建校准目标分布 q*(z) 与各分区本轮 Thompson Sampling 抽样分。"""
    beta_temp = float(cfg["temp_beta"])
    ts_draws: dict[str, float] = {}
    for z in eligible_zones:
        a, b = arms.get(z, (1.5, 1.5))
        ts_draws[z] = random.betavariate(max(0.1, a), max(0.1, b))

    # 核心兴趣分布仅保留候选池中存在的分区并做温度平滑
    p_tempered = {
        z: (p ** beta_temp) * soft_zone_penalties.get(z, 1.0)
        for z, p in p_hat.items()
        if z in eligible_zones and p > 0
    }
    sum_pt = sum(p_tempered.values())
    if sum_pt > 1e-12:
        p_cal = {z: v / sum_pt for z, v in p_tempered.items()}
    else:
        p_cal = {}

    # 探索先验：仅在候选池可用分区中按 TS 分（压低已大量无效曝光的冷门区）归一
    exp_weights = {z: (ts_draws[z] ** 1.5) * soft_zone_penalties.get(z, 1.0) for z in eligible_zones}
    sum_ew = sum(exp_weights.values())
    if sum_ew > 1e-12:
        u_exp = {z: v / sum_ew for z, v in exp_weights.items()}
    else:
        u_exp = {z: 1.0 / max(1, len(eligible_zones)) for z in eligible_zones}

    q_star: dict[str, float] = {}
    eff_eps = epsilon if p_cal else 1.0
    for z in eligible_zones:
        q_star[z] = (1.0 - eff_eps) * p_cal.get(z, 0.0) + eff_eps * u_exp.get(z, 0.0)
    sum_q = sum(q_star.values())
    if sum_q > 1e-12:
        q_star = {z: v / sum_q for z, v in q_star.items()}
    return q_star, ts_draws


def _marginal_kl_gain(
    zone: str,
    zone_counts: Counter[str],
    step_t: int,
    q_star: dict[str, float],
    alpha_sm: float,
) -> float:
    """Steck (2018) O(1) 精确单步边际 KL 校准增益。"""
    qz = q_star.get(zone, 0.0)
    if qz <= 1e-9:
        return 0.0
    nz = zone_counts.get(zone, 0)
    num = (1.0 - alpha_sm) * ((nz + 1) / step_t) + alpha_sm * qz
    den = (1.0 - alpha_sm) * (nz / step_t) + alpha_sm * qz
    if den <= 1e-12:
        return 3.0
    return min(3.0, step_t * qz * math.log(num / den))


def _adaptive_order(
    chosen: list[dict[str, Any]],
    *,
    n2_eff: float,
) -> list[dict[str, Any]]:
    """自适应首屏整理：head=clamp(1,3,round(N2)) 保证首屏多样性，仅对非主导分区强制不相邻。"""
    if len(chosen) <= 2:
        return chosen
    pinned = [it for it in chosen if it.get("_track") == "P"]
    rest = [it for it in chosen if it.get("_track") != "P"]
    if not rest:
        return pinned

    head = min(3, max(1, int(round(n2_eff))))
    total = len(rest)
    l3_totals = Counter(it.get("_l3_label") or "" for it in rest)
    # 占比超过 45% 的主导兴趣不强求不相邻（避免鸽巢死锁）
    non_adj_zones = {z for z, cnt in l3_totals.items() if z and (cnt / total) <= 0.45}

    out: list[dict[str, Any]] = []
    pool = list(rest)
    used_head: set[str] = set()
    for slot in range(total):
        prev_l3 = (out[-1].get("_l3_label") or "") if out else (pinned[-1].get("_l3_label") or "" if pinned else "")
        picked = None
        for cand in pool:
            z = cand.get("_l3_label") or ""
            if slot < head and z in used_head:
                continue
            if z in non_adj_zones and z == prev_l3:
                continue
            picked = cand
            break
        if picked is None:
            for cand in pool:
                z = cand.get("_l3_label") or ""
                if z in non_adj_zones and z == prev_l3:
                    continue
                picked = cand
                break
        if picked is None:
            picked = pool[0]
        out.append(picked)
        pool.remove(picked)
        if slot < head:
            used_head.add(picked.get("_l3_label") or "")
    return pinned + out


def get_home_recommendations(
    limit: int = 28,
    force_refresh: bool = False,
    *,
    user_id: int = 1,
    dry_run: bool = False,
    params: dict[str, Any] | None = None,
    snap_override: dict[str, Any] | None = None,
    persist_slate: Callable[..., dict[str, int]] = log_bandit_slate,
    previous_head: list[dict] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Serve homepage recommendations via UAC-MMR."""
    del force_refresh
    if limit <= 0:
        return [], {}
    uid = int(user_id or 1)
    cfg = dict(DEFAULT_PARAMS)
    if params:
        cfg.update(params)

    snap = snap_override if snap_override is not None else fetch_ranker_snapshot(user_id=uid)
    now = int(snap["now"])
    focus = personal_focus_enabled(snap.get(TOPIC_FOCUS_PREF, ""))
    level = snap["intervention_level"]
    if level not in ("explore", "balanced", "focused"):
        level = "balanced"

    excluded_bvids = snap["all_watched_bvids"] | snap.get("delivered_bvids", set())
    followed_authors: set[int] = snap.get("followed_authors") or set()
    regular_authors: set[int] = snap.get("regular_authors") or set()
    creator_seen_before: dict[int, int] = snap.get("creator_seen_before") or {}
    pinned_creators: set[int] = snap.get("pinned_creators") or set()
    block_home_game = snap.get(BLOCK_HOME_GAME_PREF, False)
    subscriptions = followed_authors | pinned_creators
    recent_served: dict[str, int] = snap.get("recent_served") or {}
    arms: dict[str, tuple[float, float]] = snap.get("arms") or {}

    fb_filters = build_feedback_sets(snap["feedback"], now=now)
    blocked_bvids: set[str] = fb_filters["bvids"]
    blocked_authors: set[int] = fb_filters["authors"]
    soft_authors: set[int] = fb_filters.get("soft_authors") or set()
    reduced_families: set[str] = fb_filters["families"]
    reduced_tnames: set[str] = fb_filters["tnames"]
    family_counts: dict[str, int] = fb_filters.get("family_counts") or {}
    tname_counts: dict[str, int] = fb_filters.get("tname_counts") or {}

    profile = _compute_user_profile(snap, fb_filters=fb_filters, level=level, cfg=cfg)
    c_user = profile["c_user"]
    n2_eff = profile["n2_eff"]
    epsilon = profile["epsilon"]
    p_hat = profile["p_hat"]
    fam_share = profile["fam_share"]
    zone_info = profile["zone_info"]
    author_weights = profile["author_weights"]
    global_exemplars = profile["global_exemplars"]

    # 3 天曝光统计
    served_bvid_3d: dict[str, int] = {}
    served_author_3d: Counter[int] = Counter()
    for row_bv, row_aid, row_cnt in (snap.get("served_3d") or []):
        cnt3 = int(row_cnt or 0)
        if cnt3 <= 0:
            continue
        served_bvid_3d[str(row_bv)] = cnt3
        if int(row_aid or 0) > 0:
            served_author_3d[int(row_aid)] += cnt3

    theta_hard = float(cfg["theta_hard"])
    char_sim = min(0.82, float(cfg["theta_soft_base"]) + float(cfg["theta_soft_c_gain"]) * c_user + 0.04)
    char_decay = float(cfg["char_decay_base"]) + float(cfg["char_decay_c_gain"]) * c_user
    char_reps = _recent_char_reps((snap.get("recent_served_vecs") or [])[:CHAR_WINDOW_SERVED], char_sim=char_sim)

    # Stage 1: 硬安全、去重、单条视频频控与分级负反馈过滤
    capped_bvid_3d = 0
    fam_penalized = 0
    soft_zone_penalties: dict[str, float] = {}
    pre_filtered: list[dict[str, Any]] = []

    for c in snap["candidates"]:
        bv = c["bvid"]
        if bv in excluded_bvids or bv in blocked_bvids:
            continue
        aid = int(c.get("author_id") or 0)
        if aid and aid in blocked_authors:
            continue
        if served_bvid_3d.get(bv, 0) >= MAX_PER_BVID_3D:
            capped_bvid_3d += 1
            continue
        if aid and aid in creator_seen_before and int(c.get("pubdate") or 0) <= creator_seen_before[aid]:
            continue

        is_regular = aid > 0 and aid in regular_authors
        views = int(c.get("views") or 0)
        if views < MIN_VIEWS_FLOOR and not (is_regular or aid in followed_authors):
            continue

        last_seen = int(c.get("last_shown_at") or 0)
        shown_n = int(c.get("shown_count") or 0)
        clicked = bool(int(c.get("clicked") or 0))
        if shown_n >= 3 and not clicked and last_seen and (now - last_seen) < 7 * 86400:
            continue

        pinfo = resolve_partition_info(c)
        if block_home_game and not allows_home_partition(
            pinfo["domain"], aid, int(c.get("pubdate") or 0), subscriptions, now,
        ):
            continue
        l3_label = (pinfo["l3_label"] or "").strip()
        tname = (c.get("tname") or "").strip()
        l2_label = (pinfo["l2_label"] or "").strip()
        long_names = {n for n in (l3_label, tname, l2_label) if len(n) >= 3}
        _hit_fams = {name_family(n) for n in long_names} & reduced_families
        _hit_exact = ({l3_label, tname, l2_label} - {""}) & reduced_tnames

        fam_pen = 1.0
        if _hit_fams or _hit_exact:
            _fam = next(iter(_hit_fams), name_family(l3_label or tname))
            dis_cnt = max(
                [family_counts.get(f, 0) for f in _hit_fams]
                + [tname_counts.get(n, 0) for n in _hit_exact]
                + [1]
            )
            sh = max(fam_share.get(_fam, 0.0), p_hat.get(l3_label, 0.0))
            if sh >= MAIN_FOOD_SHARE and dis_cnt <= 1:
                fam_pen = 0.25 + 0.50 * min(1.0, sh / 0.25)
                if l3_label:
                    soft_zone_penalties[l3_label] = min(soft_zone_penalties.get(l3_label, 1.0), fam_pen)
            else:
                continue

        allowed, is_timely = _passes_freshness_gate(c, now=now, is_regular=is_regular)
        if not allowed:
            continue

        if shown_n == 1 and not clicked:
            fatigue = 0.50
        elif shown_n == 2 and not clicked:
            fatigue = 0.25
        elif shown_n >= 3 and not clicked:
            fatigue = 0.20
        else:
            fatigue = 1.0
        served_at = recent_served.get(bv, 0)
        if served_at > 0 and (now - served_at) < 600:
            fatigue *= 0.15

        if fam_pen < 1.0:
            fam_penalized += 1

        c_copy = dict(c)
        c_copy["_fam_penalty"] = fam_pen
        c_copy["_soft_author"] = bool(aid and aid in soft_authors)
        c_copy["_pinfo"] = pinfo
        c_copy["_l3_label"] = l3_label
        c_copy["_is_timely"] = is_timely
        c_copy["_is_regular"] = is_regular
        c_copy["_fatigue"] = fatigue
        pre_filtered.append(c_copy)

    before_keywords = len(pre_filtered)
    pre_filtered = filter_videos(pre_filtered, user_id=uid)
    kw_hidden = before_keywords - len(pre_filtered)

    if len(pre_filtered) < 120 and snap_override is None:
        wake_worker()

    # 标题去重（保留最高播放）
    best_by_title: dict[str, dict[str, Any]] = {}
    for c in pre_filtered:
        nt = _norm_title(c.get("title") or "")
        if not nt:
            best_by_title[c["bvid"]] = c
            continue
        prev = best_by_title.get(nt)
        if prev is None or int(c.get("views") or 0) > int(prev.get("views") or 0):
            best_by_title[nt] = c
    deduped = list(best_by_title.values())

    if not deduped:
        return [], {
            "intervention_level": level,
            "pool_count": len(snap["candidates"]),
            "eligible_count": 0,
            "hidden_count": kw_hidden,
            "has_profile": bool(snap["watches"]),
            "c_user": round(c_user, 4),
            "n2_eff": round(n2_eff, 3),
            "epsilon": round(epsilon, 4),
        }

    # 目标校准分布 q*(z) 与 TS 探索抽样
    eligible_zones = {c["_l3_label"] for c in deduped if c["_l3_label"]}
    q_star, ts_draws = _build_target_distribution(
        p_hat, eligible_zones, arms, epsilon, cfg, soft_zone_penalties
    )

    # 便宜分筛选每个分区前 EMB_CANDIDATES_PER_L3 名参与向量相似度计算
    cheap_qf: dict[str, tuple[float, float]] = {}
    cheap_by_l3: dict[str, list[tuple[float, str]]] = defaultdict(list)
    for c in deduped:
        q0, f0 = _compute_quality_and_freshness(c, now=now)
        cheap_qf[c["bvid"]] = (q0, f0)
        cheap_by_l3[c["_l3_label"]].append((0.60 * q0 + 0.40 * f0, c["bvid"]))
    emb_allowed: set[str] = set()
    global_emb_allowed: set[str] = set()
    for _l3, _rows in cheap_by_l3.items():
        _rows.sort(reverse=True)
        take_emb = EMB_CANDIDATES_PER_L3 if _l3 in zone_info else EMB_EXPLORE_PER_L3
        emb_allowed.update(bv for _, bv in _rows[:take_emb])
        global_emb_allowed.update(bv for _, bv in _rows[:EMB_EXPLORE_PER_L3])

    # Stage 2: 单尺度统一相关性打分 r(i)
    auth_3d_base = float(cfg["auth_3d_base"]) + float(cfg["auth_3d_c_gain"]) * c_user
    pinned_new: list[dict[str, Any]] = []
    scored_pool: list[dict[str, Any]] = []
    decayed_count = 0

    for c in deduped:
        q_score, f_score = cheap_qf[c["bvid"]]
        nvec = _norm_vec(c.get("embedding"))
        c["_nvec"] = nvec
        compute_sim = nvec is not None and c["bvid"] in emb_allowed
        l3 = c["_l3_label"]
        aid = int(c.get("author_id") or 0)

        dom, feats = build_vw_action_features(
            c,
            is_regular_creator=c["_is_regular"],
            is_followed=(aid in followed_authors),
            is_time_sensitive=c["_is_timely"],
            now=now,
        )
        c["_domain"] = dom
        c["_features"] = feats

        if aid in pinned_creators:
            c["_track"] = "P"
            c["_score"] = 1.0 + f_score
            pinned_new.append(c)
            continue

        # 语义匹配度
        s_sem = 0.0
        best_sim = -1.0
        zinfo = zone_info.get(l3)
        gamma_z = zinfo["gamma"] if zinfo else 0.0
        if compute_sim:
            if zinfo and zinfo["is_broad"] and zinfo["clusters"]:
                best_conf = 0.0
                for cl in zinfo["clusters"]:
                    sims = sorted((dot_vec(nvec, hv) for hv in cl["vecs"]), reverse=True)
                    top3 = sum(sims[:3]) / min(3, len(sims))
                    if top3 > best_sim:
                        best_sim = top3
                        best_conf = cl["confidence"]
                if best_sim >= 0.56:
                    s_sem = max(0.0, min(1.0, (best_sim - 0.25) / 0.55)) * best_conf
            elif zinfo and zinfo["vecs"]:
                sims = sorted((dot_vec(nvec, hv) for hv in zinfo["vecs"]), reverse=True)
                best_sim = sum(sims[:3]) / min(3, len(sims))
                s_sem = max(0.0, min(1.0, (best_sim - 0.25) / 0.55)) * gamma_z

            if global_exemplars and (c["bvid"] in global_emb_allowed or (zinfo and zinfo["gamma"] > 0)):
                gsims = sorted((dot_vec(nvec, hv) for hv in global_exemplars), reverse=True)
                g_top3 = sum(gsims[:3]) / min(3, len(gsims))
                g_sem = max(0.0, min(1.0, (g_top3 - 0.25) / 0.55)) * 0.80
                if g_sem > s_sem:
                    s_sem = g_sem
                    best_sim = max(best_sim, g_top3)

        if best_sim > 0:
            c["_emb_sim"] = round(best_sim, 4)

        # 创作者亲和度（含常看/关注 UP 与 creator_update 新稿优先）
        w_a = author_weights.get(aid, 0.0)
        s_auth = w_a / (w_a + 2.0) if w_a > 0 else 0.0
        if c["_is_regular"]:
            s_auth = max(s_auth, 0.75)
        elif aid in followed_authors:
            s_auth = max(s_auth, 0.55)
        if c.get("source_bucket") == "creator_update" and s_auth > 0:
            s_auth = min(1.0, s_auth + 0.15)

        s_ts = ts_draws.get(l3, 0.5)
        s_match = max(s_sem, s_auth, 0.55 * s_ts)
        r_base = 0.40 * s_match + 0.12 * s_auth + 0.28 * q_score + 0.20 * f_score

        n_3d = served_author_3d.get(aid, 0) if aid > 0 else 0
        f_auth_3d = auth_3d_base ** min(n_3d, 6)
        pen_fb = c["_fam_penalty"] * (SOFT_AUTHOR_PENALTY if c["_soft_author"] else 1.0)
        c["_score"] = r_base * c["_fatigue"] * f_auth_3d * pen_fb

        if s_auth >= 0.50:
            c["_track"] = "A"
        elif l3 in p_hat and p_hat[l3] >= 0.01 and (s_sem > 0.20 or not zinfo or not zinfo["is_broad"]):
            c["_track"] = "B"
        else:
            c["_track"] = "C"

        c["_head_interest"] = c["_track"] in ("A", "B") and pen_fb == 1.0
        scored_pool.append(c)

    pinned_new.sort(key=lambda item: int(item.get("pubdate") or 0), reverse=True)
    scored_pool.sort(key=lambda item: item["_score"], reverse=True)

    # 跨页同角色平滑降权：仅对打分前 CHAR_DECAY_TOP_N 名计算
    if char_reps:
        for c in scored_pool[:CHAR_DECAY_TOP_N]:
            reps = char_reps.get(c["_l3_label"])
            if not reps:
                continue
            pen_char = _char_penalty(c.get("_nvec"), reps, char_sim=char_sim, decay=char_decay)
            if pen_char < 1.0:
                c["_score"] *= pen_char
                decayed_count += 1
        scored_pool.sort(key=lambda item: item["_score"], reverse=True)

    # Stage 3: 构造无截断候选短名单 + 单轮贪心 Calibrated MMR
    chosen: list[dict[str, Any]] = []
    chosen_bvids: set[str] = set()
    chosen_vecs: list[list[float]] = []
    author_counts: Counter[int] = Counter()
    zone_counts: Counter[str] = Counter()
    preferred_weights: dict[str, float] = {}
    if focus:
        preferred_weights = {
            item["_l3_label"]: p_hat[item["_l3_label"]]
            for item in scored_pool
            if item["_l3_label"] in p_hat and item["_fam_penalty"] == 1.0
            and not (block_home_game and item["_domain"] == "game")
        }
        total_weight = sum(preferred_weights.values())
        preferred_weights = {zone: weight / total_weight for zone, weight in preferred_weights.items()}
    preferred_count = 0

    pinned_max = min(limit, int(cfg["pinned_page_max"]))
    familiar_authors = followed_authors | regular_authors | pinned_creators
    for it in pinned_new:
        if len(chosen) >= pinned_max:
            break
        aid = int(it.get("author_id") or 0)
        if aid and author_counts[aid] >= 2:
            continue
        it["_chosen_prob"] = 1.0
        chosen.append(it)
        chosen_bvids.add(it["bvid"])
        if it.get("_nvec") is not None:
            chosen_vecs.append(it["_nvec"])
        if aid > 0:
            author_counts[aid] += 1
        if it["_l3_label"]:
            zone_counts[it["_l3_label"]] += 1
            preferred_count += it["_l3_label"] in preferred_weights

    # 构造短名单：全局 Top-150 + 每个校准分区配额 Top + 全部 creator_update
    by_zone_sorted: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for it in scored_pool:
        by_zone_sorted[it["_l3_label"]].append(it)

    shortlist_map: dict[str, dict[str, Any]] = {}
    for it in scored_pool[:SLATE_GLOBAL_TOP]:
        shortlist_map[it["bvid"]] = it
    for z, qz in q_star.items():
        if qz >= SLATE_MIN_ZONE_Q:
            take_n = max(6, int(math.ceil(2.5 * limit * qz)))
            for it in by_zone_sorted.get(z, [])[:take_n]:
                shortlist_map[it["bvid"]] = it
    for it in scored_pool:
        if it.get("source_bucket") == "creator_update":
            shortlist_map[it["bvid"]] = it

    for zone, weight in preferred_weights.items():
        zone_candidates = [it for it in by_zone_sorted[zone] if it["_fam_penalty"] == 1.0]
        for it in zone_candidates[:max(6, math.ceil(2 * limit * weight))]:
            shortlist_map[it["bvid"]] = it

    shortlist = list(shortlist_map.values())
    lambda_cal = float(cfg["lambda_cal"])
    lambda_div = float(cfg["lambda_div_base"]) * (1.0 - float(cfg["lambda_div_c_damp"]) * c_user)
    alpha_sm = float(cfg["cal_smooth"])
    auth_page_base = float(cfg["auth_page_base"]) + float(cfg["auth_page_c_gain"]) * c_user
    tau_noise = float(cfg["tau_noise"].get(level, 0.06))
    theta_soft_base = float(cfg["theta_soft_base"]) + float(cfg["theta_soft_c_gain"]) * c_user

    # 预生成小扰动，避免每步随机波动破坏贪心单调性；增量维护 max_sim 缓存
    item_noise = {it["bvid"]: random.uniform(0.0, tau_noise) for it in shortlist}
    max_sim_cache: dict[str, float] = {}
    for it in shortlist:
        nv = it.get("_nvec")
        max_sim_cache[it["bvid"]] = max((dot_vec(nv, cv) for cv in chosen_vecs), default=0.0) if (nv is not None and chosen_vecs) else 0.0

    while len(chosen) < limit and shortlist:
        step_t = len(chosen) + 1
        best_item: dict[str, Any] | None = None
        best_key = (-1, float("-inf"), float("-inf"))
        prefer_focus = bool(preferred_weights) and preferred_count * 3 < step_t * 2 - 1
        drop_bvids: set[str] = set()

        for it in shortlist:
            bv = it["bvid"]
            if bv in chosen_bvids:
                drop_bvids.add(bv)
                continue
            max_sim = max_sim_cache.get(bv, 0.0)
            if max_sim > theta_hard:
                drop_bvids.add(bv)
                continue

            z = it["_l3_label"]
            aid = int(it.get("author_id") or 0)
            m_a = author_counts.get(aid, 0) if aid > 0 else 0
            if aid and m_a >= (2 if focus or aid in familiar_authors else 1):
                drop_bvids.add(bv)
                continue
            f_auth_page = auth_page_base ** m_a

            theta_soft = min(0.78, theta_soft_base + float(cfg["theta_soft_q_gain"]) * q_star.get(z, 0.0))
            if max_sim > theta_soft and theta_hard > theta_soft:
                sim_pen = (max_sim - theta_soft) / (theta_hard - theta_soft)
            else:
                sim_pen = 0.0

            d_kl = _marginal_kl_gain(z, zone_counts, step_t, q_star, alpha_sm)
            gain = (
                it["_score"] * f_auth_page
                + lambda_cal * d_kl
                - lambda_div * sim_pen
                + item_noise[bv]
            )
            priority = 0
            shortfall = 0.0
            if preferred_weights:
                weight = preferred_weights.get(z, 0.0) if it["_fam_penalty"] == 1.0 else 0.0
                if prefer_focus:
                    priority = int(weight > 0)
                    if weight:
                        shortfall = weight * (preferred_count + 1) - zone_counts[z]
                else:
                    priority = int(not weight)
            key = (priority, shortfall, gain)
            if key > best_key:
                best_key = key
                best_item = it

        if drop_bvids:
            shortlist = [it for it in shortlist if it["bvid"] not in drop_bvids]
        if best_item is None:
            break

        best_item["_chosen_prob"] = max(0.05, min(1.0, best_item["_score"]))
        chosen.append(best_item)
        chosen_bvids.add(best_item["bvid"])
        best_vec = best_item.get("_nvec")
        if best_vec is not None:
            chosen_vecs.append(best_vec)
        aid = int(best_item.get("author_id") or 0)
        if aid > 0:
            author_counts[aid] += 1
        if best_item["_l3_label"]:
            zone = best_item["_l3_label"]
            zone_counts[zone] += 1
            preferred_count += zone in preferred_weights and best_item["_fam_penalty"] == 1.0
        shortlist = [it for it in shortlist if it["bvid"] != best_item["bvid"]]
        if best_vec is not None:
            for it in shortlist:
                nv = it.get("_nvec")
                if nv is not None:
                    s = dot_vec(nv, best_vec)
                    bv = it["bvid"]
                    if s > max_sim_cache.get(bv, 0.0):
                        max_sim_cache[bv] = s

    if not preferred_weights:
        chosen = _adaptive_order(chosen, n2_eff=n2_eff)
        if previous_head is not None:
            chosen = reorder_head(chosen, previous_head, snap.get("recent_heads", []))

    event_map: dict[str, int] = {}
    if not dry_run and chosen:
        shared_features = build_vw_shared_features(snap.get("effective_watches") or snap["watches"], now)
        shared_features["interest_policy"] = "uac_mmr_v1"
        selected_records = [
            {
                "cand": it,
                "bvid": it["bvid"],
                "domain": it["_domain"],
                "tname": it["_l3_label"] or it["_pinfo"]["l3_label"],
                "views": it["views"],
                "pubdate": it["pubdate"],
                "slate_idx": idx,
                "features": it["_features"],
                "chosen_prob": it.get("_chosen_prob", 1.0 / max(1, len(chosen))),
                "slate_pos": idx,
                "interested": it["_track"] in ("P", "A", "B"),
                "eligible_indices": [idx],
            }
            for idx, it in enumerate(chosen)
        ]
        event_map = persist_slate(
            user_id=uid,
            slate_id=uuid.uuid4().hex,
            shared_features=shared_features,
            candidates_features=[it["_features"] for it in chosen],
            selected_records=selected_records,
            summary={
                "mode": level,
                "c_user": round(c_user, 4),
                "n2_eff": round(n2_eff, 3),
                "epsilon": round(epsilon, 4),
                "track_a": sum(1 for it in chosen if it["_track"] == "A"),
                "track_b": sum(1 for it in chosen if it["_track"] == "B"),
                "track_c": sum(1 for it in chosen if it["_track"] == "C"),
            },
        )

    cards: list[dict[str, Any]] = []
    for it in chosen:
        dom = it["_domain"]
        pinfo = it["_pinfo"]
        badge_label = pinfo["badge_label"] or DOMAIN_LABELS.get(dom, "综合")
        path_label = pinfo["path_label"] or badge_label
        l3_label = it["_l3_label"] or badge_label
        if it["_track"] == "P":
            reason = f"必看更新 · {badge_label}"
            tip = f"{path_label} · 置顶铁粉 UP 主新稿（必推）"
        elif it["_track"] == "A":
            reason = f"常看UP · {badge_label}"
            tip = f"{path_label} · 关注或常看 UP 主稿件"
        elif it["_track"] == "B":
            reason = f"常看分区 · {l3_label}"
            sim_note = f" · 语义匹配 {it['_emb_sim']:.2f}" if "_emb_sim" in it else ""
            tip = f"{path_label} · 自适应校准匹配{sim_note}"
        else:
            reason = f"探索 · {badge_label}"
            tip = path_label
        cards.append(
            {
                "title": it["title"],
                "bvid": it["bvid"],
                "pic": it["pic"],
                "duration": _format_duration(int(it.get("duration") or 0)),
                "author": it.get("author_name") or "",
                "author_id": int(it.get("author_id") or 0),
                "views": int(it.get("views") or 0),
                "published": int(it.get("pubdate") or 0),
                "tname": l3_label,
                "reco_domain": dom,
                "reco_reason": reason,
                "reco_tip": tip,
                "reco_event_id": event_map.get(it["bvid"], 0),
                "reco_score": round(it["_score"], 4),
                "reco_track": it["_track"],
            }
        )

    return cards, {
        "intervention_level": level,
        "pool_count": len(snap["candidates"]),
        "eligible_count": len(deduped),
        "hidden_count": kw_hidden,
        "has_profile": bool(snap["watches"]),
        "c_user": round(c_user, 4),
        "n2_eff": round(n2_eff, 3),
        "epsilon": round(epsilon, 4),
        "theta_soft_base": round(float(cfg["theta_soft_base"]) + float(cfg["theta_soft_c_gain"]) * c_user, 4),
        "capped_3d_bvid": capped_bvid_3d,
        "fam_penalized": fam_penalized,
        "char_decayed": decayed_count,
        "track_counts": {
            "P": sum(1 for it in chosen if it["_track"] == "P"),
            "A": sum(1 for it in chosen if it["_track"] == "A"),
            "B": sum(1 for it in chosen if it["_track"] == "B"),
            "C": sum(1 for it in chosen if it["_track"] == "C"),
        },
    }
