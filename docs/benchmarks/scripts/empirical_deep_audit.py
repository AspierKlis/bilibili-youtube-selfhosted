"""Complete Empirical Audit across Click Replay, Embedding Anisotropy, 30d Supply, and V4-Minimal 100-Refresh + 6 Personas."""
import json
import math
import os
import random
import sqlite3
import sys
import time
import types
from collections import Counter, defaultdict
from pathlib import Path

sim_db = "/tmp/recsys_bench100.db"

wz = types.ModuleType("werkzeug")
wzs = types.ModuleType("werkzeug.security")
wzs.check_password_hash = lambda *a, **k: False
wzs.generate_password_hash = lambda *a, **k: ""
sys.modules["werkzeug"] = wz
sys.modules["werkzeug.security"] = wzs

reco_pkg = types.ModuleType("miku.reco")
reco_pkg.__path__ = ["../../mikuinvidious/python/miku/reco"]
sys.modules["miku.reco"] = reco_pkg

recall_stub = types.ModuleType("miku.reco.recall")
recall_stub.wake_worker = lambda *a, **k: None
sys.modules["miku.reco.recall"] = recall_stub

sys.path.insert(0, "../../mikuinvidious/python")

import miku.reco.db as reco_db
reco_db._DB_PATH = Path(sim_db)

from miku.core.keyword_filter import filter_videos
from miku.reco.db import dot_vec
from miku.reco.feedback import build_feedback_sets, name_family
from miku.reco.ranker import _norm_title, _norm_vec, _passes_freshness_gate
from miku.reco.store import fetch_ranker_snapshot
from miku.reco.taxonomy import resolve_partition_info


def roc_auc(labels: list[int], scores: list[float]) -> float:
    pos = [s for y, s in zip(labels, scores) if y == 1]
    neg = [s for y, s in zip(labels, scores) if y == 0]
    if not pos or not neg:
        return 0.5
    wins = 0.0
    for p in pos:
        for n in neg:
            if p > n:
                wins += 1.0
            elif p == n:
                wins += 0.5
    return wins / (len(pos) * len(neg))


def fit_l2_logreg(X: list[list[float]], y: list[int], l2: float = 10.0, lr: float = 0.2, steps: int = 250):
    if not X:
        return 0.0, []
    d = len(X[0])
    # Standardize columns
    means = [sum(row[j] for row in X) / len(X) for j in range(d)]
    stds = []
    for j in range(d):
        v = sum((row[j] - means[j]) ** 2 for row in X) / max(1, len(X))
        stds.append(math.sqrt(v) if v > 1e-9 else 1.0)
    Xs = [[(row[j] - means[j]) / stds[j] for j in range(d)] for row in X]

    w = [0.0] * d
    b = 0.0
    n = len(Xs)
    pos_w = (n - sum(y)) / max(1, sum(y))
    for _ in range(steps):
        gw = [0.0] * d
        gb = 0.0
        for row, yi in zip(Xs, y):
            z = max(-20.0, min(20.0, b + sum(wj * xj for wj, xj in zip(w, row))))
            p = 1.0 / (1.0 + math.exp(-z))
            wt = pos_w if yi == 1 else 1.0
            err = (p - yi) * wt
            gb += err
            for j in range(d):
                gw[j] += err * row[j]
        b -= lr * gb / n
        for j in range(d):
            w[j] -= lr * (gw[j] / n + l2 * w[j] / n)
    return (b, w, means, stds)


def predict_logreg(model, X):
    b, w, means, stds = model
    out = []
    for row in X:
        z = b + sum(wj * ((row[j] - means[j]) / stds[j]) for j, wj in enumerate(w))
        out.append(1.0 / (1.0 + math.exp(-max(-20.0, min(20.0, z)))))
    return out


# ==============================================================================
# PART 1: STRICT CAUSAL CLICK REPLAY & LOGISTIC FIT (AGENTS 2 & 9)
# ==============================================================================
def part1_click_replay():
    print("============================================================", flush=True)
    print("PART 1: REAL CLICK EMPIRICAL AUDIT & STATISTICAL FIT", flush=True)
    print("============================================================", flush=True)
    conn = sqlite3.connect(f"file:{sim_db}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row

    for uid in (1, 4):
        watches = conn.execute(
            """
            SELECT w.bvid, COALESCE(NULLIF(w.first_watched_at,0), w.last_watched_at) AS wts,
                   w.dwell_sec, w.max_progress, v.author_id, v.tname, v.tname_v2, v.tid, v.tid_v2,
                   v.pid_v2, v.pid_name_v2, v.embedding
            FROM watch_events w JOIN videos v ON v.bvid = w.bvid
            WHERE w.user_id = ?
            ORDER BY wts ASC
            """,
            (uid,),
        ).fetchall()
        watch_list = []
        for w in watches:
            wd = dict(w)
            wd["_nvec"] = _norm_vec(wd["embedding"])
            wd["_l3"] = (resolve_partition_info(wd)["l3_label"] or "").strip()
            watch_list.append(wd)

        events = conn.execute(
            """
            SELECT e.slate_id, e.bvid, e.served_at, e.visible_at, e.clicked_at, e.slate_pos,
                   e.dwell_sec, v.title, v.author_id, v.author_name, v.views, v.danmaku,
                   v.duration, v.pubdate, v.tname, v.tname_v2, v.tid, v.tid_v2, v.pid_v2, v.pid_name_v2, v.embedding,
                   cp.source_bucket,
                   COALESCE((SELECT COUNT(*) FROM bandit_events e2
                             WHERE e2.user_id=e.user_id AND e2.bvid=e.bvid AND e2.served_at < e.served_at), 0) AS prev_shown
            FROM bandit_events e
            JOIN videos v ON v.bvid = e.bvid
            LEFT JOIN candidate_pool cp ON cp.user_id IN (0, e.user_id) AND cp.bvid = e.bvid
            WHERE e.user_id = ? AND e.visible_at IS NOT NULL
            ORDER BY e.served_at ASC
            """,
            (uid,),
        ).fetchall()

        # Deduplicate per (slate_id, bvid)
        seen_sb = set()
        rows = []
        for r in events:
            key = (r["slate_id"], r["bvid"])
            if key in seen_sb:
                continue
            seen_sb.add(key)
            rows.append(dict(r))

        clicked_titles = []
        ignored_titles = []
        feats = []
        labels = []
        slate_ids = []
        cur_scores = []
        v4_scores = []

        feat_names = [
            "log10_views", "danmaku_rate", "age_days", "log_dur",
            "is_related", "is_popular", "is_creator_upd",
            "author_watched_cnt", "zone_share", "cos_zone_top3", "cos_global_top3",
            "prev_shown", "slate_pos",
        ]

        # Build strictly causal prefix pointer into watch_list
        w_idx = 0
        past_auth = Counter()
        past_zone = Counter()
        past_vecs_by_z = defaultdict(list)
        past_vecs_all = []
        total_pw = 0

        for r in rows:
            ts = int(r["served_at"])
            while w_idx < len(watch_list) and int(watch_list[w_idx]["wts"] or 0) < ts:
                pw = watch_list[w_idx]
                if int(pw["author_id"] or 0) > 0:
                    past_auth[int(pw["author_id"])] += 1
                if pw["_l3"] and pw["_l3"] not in ("综合", "其他"):
                    past_zone[pw["_l3"]] += 1
                    total_pw += 1
                if pw["_nvec"] is not None:
                    past_vecs_by_z[pw["_l3"]].append(pw["_nvec"])
                    past_vecs_all.append(pw["_nvec"])
                w_idx += 1

            y = 1 if r["clicked_at"] is not None else 0
            l3 = (resolve_partition_info(r)["l3_label"] or "").strip()
            aid = int(r["author_id"] or 0)
            views = max(1000, int(r["views"] or 1000))
            dm = max(0, int(r["danmaku"] or 0))
            age_d = max(0.0, (ts - int(r["pubdate"] or ts)) / 86400.0)
            dur = max(1, int(r["duration"] or 60))
            sb = r["source_bucket"] or ""
            is_rel = 1.0 if sb == "related" else 0.0
            is_pop = 1.0 if sb == "popular" else 0.0
            is_cu = 1.0 if sb == "creator_update" else 0.0
            a_cnt = float(past_auth.get(aid, 0))
            z_sh = (past_zone.get(l3, 0) / total_pw) if total_pw > 0 else 0.0

            nv = _norm_vec(r["embedding"])
            cos_z, cos_g = 0.0, 0.0
            if nv is not None:
                zvs = past_vecs_by_z.get(l3, [])[-15:]
                if zvs:
                    sz = sorted((dot_vec(nv, hv) for hv in zvs), reverse=True)
                    cos_z = sum(sz[:3]) / min(3, len(sz))
                gvs = past_vecs_all[-20:]
                if gvs:
                    sg = sorted((dot_vec(nv, hv) for hv in gvs), reverse=True)
                    cos_g = sum(sg[:3]) / min(3, len(sg))

            x = [
                math.log10(views),
                min(0.05, dm / max(views, 1)),
                min(3650.0, age_d),
                math.log1p(dur),
                is_rel,
                is_pop,
                is_cu,
                min(10.0, a_cnt),
                z_sh,
                cos_z,
                cos_g,
                float(r["prev_shown"]),
                float(r["slate_pos"] or 0),
            ]
            feats.append(x)
            labels.append(y)
            slate_ids.append(r["slate_id"])

            # Current score approximation
            q_old = 0.85 * min(1.0, max(0.0, (math.log10(views) - 3.5) / 2.8)) + 0.15 * min(1.0, (dm / max(views, 1)) / 0.008)
            f_old = max(0.15, 0.5 ** (age_d / 30.0))
            s_sem_old = max(0.0, min(1.0, (max(cos_z, cos_g * 0.8) - 0.25) / 0.55))
            s_auth_old = a_cnt / (a_cnt + 2.0) if a_cnt > 0 else 0.0
            cur_scores.append(0.40 * max(s_sem_old, s_auth_old) + 0.12 * s_auth_old + 0.28 * q_old + 0.20 * f_old)

            # V4-Minimal score
            q_v4 = min(1.0, max(0.0, math.log10(views / 1000.0) / 2.3))
            f_v4 = 0.5 ** (age_d / 10.0)
            s_match_v4 = max(s_sem_old * min(1.0, z_sh * 5.0 + 0.2), s_auth_old)
            v4_scores.append(0.50 * s_match_v4 + 0.35 * f_v4 + 0.15 * q_v4)

            if y == 1 and len(clicked_titles) < 10:
                clicked_titles.append(f"[{l3 or '?'}|sb={sb}|age={int(age_d)}d|v={views//1000}k] {str(r['title'])[:32]} (@{r['author_name']})")
            elif y == 0 and len(ignored_titles) < 10 and int(r["slate_pos"] or 99) < 8:
                ignored_titles.append(f"[{l3 or '?'}|sb={sb}|age={int(age_d)}d|v={views//1000}k] {str(r['title'])[:32]} (@{r['author_name']})")

        n_vis = len(labels)
        n_clk = sum(labels)
        print(f"\n--- uid={uid}: visible={n_vis}, clicked={n_clk} (CTR={n_clk/max(1,n_vis)*100:.2f}%) ---", flush=True)
        print("  Univariate AUCs (causal!):", flush=True)
        for j, fname in enumerate(feat_names):
            col = [row[j] for row in feats]
            pos_mean = sum(v for y, v in zip(labels, col) if y == 1) / max(1, n_clk)
            neg_mean = sum(v for y, v in zip(labels, col) if y == 0) / max(1, n_vis - n_clk)
            auc = roc_auc(labels, col)
            print(f"    {fname:20s}: AUC={auc:.4f} | pos_mean={pos_mean:8.3f} vs neg_mean={neg_mean:8.3f}", flush=True)

        # 5-fold GroupKFold by slate_id
        unique_slates = list(dict.fromkeys(slate_ids))
        fold_map = {sid: i % 5 for i, sid in enumerate(unique_slates)}
        oof_preds = [0.0] * n_vis
        coefs_folds = []
        for f in range(5):
            tr_X = [feats[i] for i in range(n_vis) if fold_map[slate_ids[i]] != f]
            tr_y = [labels[i] for i in range(n_vis) if fold_map[slate_ids[i]] != f]
            te_idx = [i for i in range(n_vis) if fold_map[slate_ids[i]] == f]
            te_X = [feats[i] for i in te_idx]
            mod = fit_l2_logreg(tr_X, tr_y, l2=25.0, lr=0.15, steps=300)
            coefs_folds.append(mod[1])
            preds = predict_logreg(mod, te_X)
            for idx_i, p in zip(te_idx, preds):
                oof_preds[idx_i] = p

        avg_coefs = [sum(cf[j] for cf in coefs_folds) / 5.0 for j in range(len(feat_names))]
        print(f"  Model Comparison (OOF / Full Causal):", flush=True)
        print(f"    Current ranker weights AUC = {roc_auc(labels, cur_scores):.4f}", flush=True)
        print(f"    V4-Minimal weights     AUC = {roc_auc(labels, v4_scores):.4f}", flush=True)
        print(f"    5-Fold L2 LogReg OOF   AUC = {roc_auc(labels, oof_preds):.4f}", flush=True)
        print("  Learned Standardized Coefs (5-fold mean): " + ", ".join(f"{n}:{c:+.3f}" for n, c in zip(feat_names, avg_coefs)), flush=True)

        print("  Real CLICKED samples (up to 10):", flush=True)
        for t in clicked_titles: print(f"    + {t}", flush=True)
        print("  Real TOP-8 VISIBLE IGNORED samples (up to 10):", flush=True)
        for t in ignored_titles: print(f"    - {t}", flush=True)

    conn.close()


# ==============================================================================
# PART 2: EMBEDDING ANISOTROPY & MEAN-CENTERING EXPERIMENT (AGENT 6)
# ==============================================================================
def part2_embedding_anisotropy():
    print("\n============================================================", flush=True)
    print("PART 2: EMBEDDING ANISOTROPY & MEAN-CENTERING AUDIT", flush=True)
    print("============================================================", flush=True)
    conn = sqlite3.connect(f"file:{sim_db}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT bvid, title, tname, tname_v2, tid, tid_v2, pid_v2, pid_name_v2, embedding FROM videos WHERE embedding IS NOT NULL LIMIT 3000"
    ).fetchall()
    conn.close()

    by_z = defaultdict(list)
    all_vecs = []
    for r in rows:
        nv = _norm_vec(r["embedding"])
        if nv is None:
            continue
        all_vecs.append(nv)
        l3 = (resolve_partition_info(dict(r))["l3_label"] or "").strip()
        if l3 in ("沙盒类", "动漫剪辑", "电脑", "AI杂谈", "同人动画"):
            by_z[l3].append(nv)

    # Global mean vector
    dim = len(all_vecs[0])
    gmean = [sum(v[i] for v in all_vecs) / len(all_vecs) for i in range(dim)]
    gn = math.sqrt(sum(x * x for x in gmean))
    gmean_n = [x / gn for x in gmean]

    def center_norm(vecs, mean_v):
        out = []
        for v in vecs:
            c = [v[i] - mean_v[i] for i in range(dim)]
            n = math.sqrt(sum(x * x for x in c))
            if n > 1e-9:
                out.append([x / n for x in c])
        return out

    # Cross-zone pairs (沙盒类 vs 电脑)
    mc = by_z["沙盒类"][:30]
    pc = by_z["电脑"][:30]
    raw_cross = [dot_vec(a, b) for a in mc for b in pc]
    mc_gc = center_norm(mc, gmean)
    pc_gc = center_norm(pc, gmean)
    gc_cross = [dot_vec(a, b) for a in mc_gc for b in pc_gc]
    print(f"  Cross-zone (沙盒类 vs 电脑) mean cosine: raw={sum(raw_cross)/len(raw_cross):.4f} -> global-centered={sum(gc_cross)/len(gc_cross):.4f}", flush=True)

    for z in ("沙盒类", "动漫剪辑", "电脑", "AI杂谈"):
        vs = by_z[z][:40]
        if len(vs) < 15:
            continue
        raw_s = sorted(dot_vec(vs[i], vs[j]) for i in range(len(vs)) for j in range(i + 1, len(vs)))
        zmean = [sum(v[k] for v in vs) / len(vs) for k in range(dim)]
        vs_zc = center_norm(vs, zmean)
        zc_s = sorted(dot_vec(vs_zc[i], vs_zc[j]) for i in range(len(vs_zc)) for j in range(i + 1, len(vs_zc)))
        vs_gc = center_norm(vs, gmean)
        gc_s = sorted(dot_vec(vs_gc[i], vs_gc[j]) for i in range(len(vs_gc)) for j in range(i + 1, len(vs_gc)))
        m = len(raw_s)
        print(f"  Within [{z:6s}] (n={len(vs)}): raw(p50={raw_s[m//2]:.3f}, p90={raw_s[int(m*0.9)]:.3f}) | g-center(p50={gc_s[m//2]:.3f}, p90={gc_s[int(m*0.9)]:.3f}) | z-center(p50={zc_s[m//2]:.3f}, p90={zc_s[int(m*0.9)]:.3f})", flush=True)


# ==============================================================================
# PART 3: 30-DAY VELOCITY & LOCKOUT AUDIT (AGENT 7)
# ==============================================================================
def part3_30d_velocity():
    print("\n============================================================", flush=True)
    print("PART 3: 30-DAY CANDIDATE VELOCITY & LOCKOUT AUDIT", flush=True)
    print("============================================================", flush=True)
    conn = sqlite3.connect(f"file:{sim_db}?mode=ro", uri=True)
    now = int(conn.execute("SELECT MAX(fetched_at) FROM candidate_pool").fetchone()[0] or time.time())
    for uid in (1, 4):
        print(f"\n--- uid={uid} Supply & Lockouts ---", flush=True)
        for bkt in ("related", "creator_update", "popular", "zone_new"):
            r = conn.execute(
                """
                SELECT COUNT(*) AS tot,
                       SUM(CASE WHEN v.views >= 5000 THEN 1 ELSE 0 END) AS v5k,
                       SUM(CASE WHEN v.views >= 1000 THEN 1 ELSE 0 END) AS v1k,
                       SUM(CASE WHEN c.fetched_at >= ? THEN 1 ELSE 0 END) AS f24h,
                       SUM(CASE WHEN v.pubdate >= ? THEN 1 ELSE 0 END) AS pub30d
                FROM candidate_pool c JOIN videos v ON v.bvid = c.bvid
                WHERE c.user_id IN (0, ?) AND c.expires_at > ? AND c.source_bucket = ?
                """,
                (now - 86400, now - 30 * 86400, uid, now, bkt),
            ).fetchone()
            print(f"  bucket={bkt:14s}: total={r[0]:5d} | views>=5k:{r[1]:5d} | views>=1k:{r[2]:5d} | fetched24h:{r[3]:5d} | pub30d:{r[4]:5d}", flush=True)
        # Lockouts
        s3d = conn.execute("SELECT COUNT(DISTINCT bvid) FROM bandit_events WHERE user_id=? AND served_at>=? GROUP BY bvid HAVING COUNT(*)>=2", (uid, now - 3 * 86400)).fetchall()
        m7d = conn.execute("SELECT COUNT(*) FROM impressions WHERE user_id=? AND shown_count>=3 AND clicked=0 AND last_shown_at>=?", (uid, now - 7 * 86400)).fetchone()[0]
        print(f"  Lockouts: served_3d>=2 bvids={len(s3d)}, 7d_muted(shown>=3)={m7d}", flush=True)
    conn.close()


# ==============================================================================
# PART 4: V4-MINIMAL 100-REFRESH & 6-PERSONA STRESS TEST (AGENTS 4 & 5)
# ==============================================================================
def v4_rank(snap, watch_rows, *, level="balanced", limit=28, author_cap_override=None, served_bvid_48h=None, served_author_3d=None, arms_unused=None, now_override=None):
    """Exact V4-Minimal prototype (~12 constants, zero bloated heuristics) for testing."""
    now = now_override or int(snap["now"])
    fb = build_feedback_sets(snap["feedback"], now=now)
    blocked_bvids, blocked_authors = fb["bvids"], fb["authors"]
    reduced_families, reduced_tnames = fb["families"], fb["tnames"]
    family_counts, tname_counts = fb.get("family_counts") or {}, fb.get("tname_counts") or {}
    soft_authors = fb.get("soft_authors") or set()
    followed_authors = snap.get("followed_authors") or set()
    regular_authors = snap.get("regular_authors") or set()
    pinned_creators = snap.get("pinned_creators") or set()

    # 1. Watch Profile (single 30d decay, bounce filter, monotonic engagement, dedup by bvid!)
    best_by_bv = {}
    for w in watch_rows:
        bv = str(w.get("bvid") or "")
        if not bv or bv in blocked_bvids or w.get("muted_from_recsys"):
            continue
        aid = int(w.get("author_id") or 0)
        if aid > 0 and aid in blocked_authors:
            continue
        is_fav = bool(w.get("_is_fav"))
        dwell = float(w.get("dwell_sec") or 0.0)
        prog = max(0.0, min(1.0, float(w.get("max_progress") or 0.0)))
        if not is_fav and dwell < 10.0 and prog < 0.20:
            continue
        eng = 1.5 if is_fav else max(prog, min(1.0, math.log1p(dwell / 60.0) / math.log1p(10.0)))
        prev = best_by_bv.get(bv)
        if prev is None or eng > prev[1]:
            best_by_bv[bv] = (w, eng)

    author_w = Counter()
    by_zone = defaultdict(lambda: {"author_w": Counter(), "total_w": 0.0, "vecs": []})
    global_vecs = []
    total_mass = 0.0
    valid_zone_mass = 0.0

    for bv, (w, eng) in best_by_bv.items():
        aid = int(w.get("author_id") or 0)
        age_d = max(0.0, (now - int(w.get("last_watched_at") or now)) / 86400.0)
        wt = eng * (0.5 ** (age_d / 30.0))
        total_mass += wt
        if aid > 0:
            author_w[aid] += wt
        nv = w.get("_nvec") if "_nvec" in w else _norm_vec(w.get("embedding"))
        if nv is not None:
            global_vecs.append((wt, nv))
        raw_t2 = (w.get("tname_v2") or "").strip()
        raw_t1 = (w.get("tname") or "").strip()
        if not raw_t2 and not raw_t1:
            continue
        l3 = (w.get("_l3") if "_l3" in w else (resolve_partition_info(w)["l3_label"] or "")).strip()
        if not l3 or l3 in ("综合", "其他") or aid <= 0:
            continue
        valid_zone_mass += wt
        by_zone[l3]["author_w"][aid] += wt
        by_zone[l3]["total_w"] += wt
        if nv is not None:
            by_zone[l3]["vecs"].append((wt, nv))

    # NOTE: Fix Bug #8 from Agent 1! kappa for zone confidence uses valid_zone_mass when checking zone concentration,
    # and global kappa uses total_mass!
    kappa = total_mass / (total_mass + 8.0) if total_mass > 0 else 0.0
    kappa_z = valid_zone_mass / (valid_zone_mass + 8.0) if valid_zone_mass > 0 else 0.0

    zone_vecs = {}
    zone_gamma = {}
    zone_eff_w = {}
    for l3, data in by_zone.items():
        aw = data["author_w"]
        sw, ssq = sum(aw.values()), sum(v * v for v in aw.values())
        n_auth = (sw * sw / ssq) if ssq > 1e-12 else 1.0
        gamma = max(0.0, n_auth - 1.0) / (max(0.0, n_auth - 1.0) + 1.5)
        zone_gamma[l3] = gamma
        zone_vecs[l3] = [v for _, v in sorted(data["vecs"], key=lambda x: x[0], reverse=True)[:12]]
        if data["total_w"] * gamma > 0:
            zone_eff_w[l3] = data["total_w"] * gamma

    # Fix Persona D edge case! If a user watches multiple zones but ONLY 1 author per zone (all gamma==0),
    # keep weak zone shares for proportional calibration while flagging gamma=0 so single-author binge in ONE zone still doesn't hijack!
    sum_ze = sum(zone_eff_w.values())
    if sum_ze < 0.5 and by_zone:
        zone_eff_w = {l3: d["total_w"] * 0.25 for l3, d in by_zone.items() if d["total_w"] > 0}
        sum_ze = sum(zone_eff_w.values())

    p_hat = {l3: w / sum_ze for l3, w in zone_eff_w.items()} if sum_ze > 1e-12 else {}
    hhi_zone = sum(p * p for p in p_hat.values()) if p_hat else 0.0
    eps_base = {"focused": 0.08, "balanced": 0.25, "explore": 0.50}.get(level, 0.25)
    eps_min = {"focused": 0.03, "balanced": 0.06, "explore": 0.18}.get(level, 0.06)
    epsilon = min(0.85, max(eps_min, eps_base * (1.0 - kappa_z * (hhi_zone ** 0.75)) + 0.35 * (1.0 - kappa_z)))

    sum_aw = sum(author_w.values()) or 1.0
    p_auth = {a: w / sum_aw for a, w in author_w.items()}
    fam_share = defaultdict(float)
    for l3, p in p_hat.items():
        fam_share[name_family(l3)] += p
    global_ex = [v for _, v in sorted(global_vecs, key=lambda x: x[0], reverse=True)[:8]]

    # 2. Filter & score candidates
    served_48 = served_bvid_48h or set()
    s3d_auth = served_author_3d or Counter()
    watched_bvids = snap["all_watched_bvids"]
    soft_zone_pen = {}
    elig_cands = []
    elig_zones = set()

    for c in snap["candidates"]:
        bv = c["bvid"]
        if bv in watched_bvids or bv in blocked_bvids or bv in served_48:
            continue
        aid = int(c.get("author_id") or 0)
        if aid and aid in blocked_authors:
            continue
        is_reg = aid > 0 and aid in regular_authors
        is_fol = aid > 0 and aid in followed_authors
        is_pin = aid > 0 and aid in pinned_creators
        views = int(c.get("views") or 0)
        if views < 1000 and not (is_reg or is_fol or is_pin):
            continue
        allowed, _ = _passes_freshness_gate(c, now=now, is_regular=is_reg or is_fol)
        if not allowed:
            continue

        l3 = (c.get("_l3_label") if "_l3_label" in c else (resolve_partition_info(c)["l3_label"] or "")).strip()
        tname = (c.get("tname") or "").strip()
        long_names = {n for n in (l3, tname) if len(n) >= 3}
        hit_fams = {name_family(n) for n in long_names} & reduced_families
        hit_exact = ({l3, tname} - {""}) & reduced_tnames
        fam_pen = 1.0
        if hit_fams or hit_exact:
            fam = next(iter(hit_fams), name_family(l3 or tname))
            dis_cnt = max([family_counts.get(f, 0) for f in hit_fams] + [tname_counts.get(n, 0) for n in hit_exact] + [1])
            sh = max(fam_share.get(fam, 0.0), p_hat.get(l3, 0.0))
            if sh >= 0.05 and dis_cnt <= 1:
                fam_pen = 0.25 + 0.50 * min(1.0, sh / 0.25)
                if l3:
                    soft_zone_pen[l3] = min(soft_zone_pen.get(l3, 1.0), fam_pen)
            else:
                continue

        age_d = max(0.0, (now - int(c.get("pubdate") or now)) / 86400.0)
        f_score = 0.5 ** (age_d / 10.0)
        q_score = min(1.0, max(0.0, math.log10(max(1000, views) / 1000.0) / 2.3))

        nv = c.get("_nvec") if "_nvec" in c else _norm_vec(c.get("embedding"))
        s_sem = 0.0
        if nv is not None:
            zvs = zone_vecs.get(l3, [])
            if zvs:
                sz = sorted((dot_vec(nv, hv) for hv in zvs), reverse=True)
                s_sem = max(0.0, min(1.0, (sum(sz[:3]) / min(3, len(sz)) - 0.25) / 0.55)) * zone_gamma.get(l3, 0.0)
            if global_ex and (l3 in zone_vecs or f_score > 0.35):
                sg = sorted((dot_vec(nv, hv) for hv in global_ex), reverse=True)
                g_sem = max(0.0, min(1.0, (sum(sg[:3]) / min(3, len(sg)) - 0.25) / 0.55)) * 0.85
                s_sem = max(s_sem, g_sem)

        wa = author_w.get(aid, 0.0)
        s_auth = wa / (wa + 2.0) if wa > 0 else 0.0
        if is_reg: s_auth = max(s_auth, 0.75)
        elif is_fol: s_auth = max(s_auth, 0.65)

        pa = p_auth.get(aid, 0.0)
        exp_3d = max(1.0, 20.0 * kappa * pa)
        f_auth_3d = 0.5 ** (s3d_auth.get(aid, 0) / exp_3d)
        pen_fb = fam_pen * (0.35 if (aid and aid in soft_authors) else 1.0)
        r_score = (0.50 * max(s_sem, s_auth) + 0.35 * f_score + 0.15 * q_score) * f_auth_3d * pen_fb

        if l3:
            elig_zones.add(l3)
        elig_cands.append({
            "bvid": bv, "author_id": aid, "_l3": l3, "_nvec": nv,
            "_score": r_score, "_is_pin": is_pin, "_is_fol": (is_fol or is_reg),
            "_age_d": age_d, "views": views, "pubdate": int(c.get("pubdate") or 0),
            "_track": "P" if is_pin else ("F" if (is_fol or is_reg or s_auth >= 0.5) else ("B" if l3 in p_hat else "C")),
        })

    # Title dedup
    best_t = {}
    for c in elig_cands:
        nt = c.get("_nt") or c["bvid"]
        if nt not in best_t or c["_score"] > best_t[nt]["_score"]:
            best_t[nt] = c
    pool = list(best_t.values())

    # Target q*
    p_cal = {z: p * soft_zone_pen.get(z, 1.0) for z, p in p_hat.items() if z in elig_zones and p > 0}
    sp = sum(p_cal.values())
    p_cal = {z: v / sp for z, v in p_cal.items()} if sp > 1e-12 else {}
    u_exp = 1.0 / max(1, len(elig_zones))
    eff_eps = epsilon if p_cal else 1.0
    q_star = {z: (1.0 - eff_eps) * p_cal.get(z, 0.0) + eff_eps * u_exp for z in elig_zones}

    def auth_cap(aid):
        if aid <= 0: return 1
        return min(3, 1 + int(kappa * p_auth.get(aid, 0.0) / 0.08))

    # Stage 3: Pinned (<=2) + Followed/Regular (<=4) + Corrected Calibrated Greedy (NO * step_t bug!)
    chosen = []
    chosen_bv = set()
    chosen_vecs = []
    a_cnts = Counter()
    z_cnts = Counter()

    def try_add(it):
        bv = it["bvid"]
        if bv in chosen_bv: return False
        aid = it["author_id"]
        if aid > 0 and a_cnts[aid] >= auth_cap(aid): return False
        nv = it["_nvec"]
        if nv is not None and chosen_vecs:
            if max(dot_vec(nv, cv) for cv in chosen_vecs) > 0.82:
                return False
        chosen.append(it); chosen_bv.add(bv)
        if nv is not None: chosen_vecs.append(nv)
        if aid > 0: a_cnts[aid] += 1
        if it["_l3"]: z_cnts[it["_l3"]] += 1
        return True

    pinned = sorted([c for c in pool if c["_is_pin"]], key=lambda x: x["pubdate"], reverse=True)
    for it in pinned[:2]:
        try_add(it)

    fol_pool = sorted([c for c in pool if c["_is_fol"] and not c["_is_pin"]], key=lambda x: (1 if x["_age_d"] <= 30 else 0, x["_score"]), reverse=True)
    fol_target = round(0.14 * limit)
    for it in fol_pool:
        if sum(1 for x in chosen if x["_is_fol"] and not x["_is_pin"]) >= fol_target:
            break
        try_add(it)

    rem = sorted([c for c in pool if c["bvid"] not in chosen_bv], key=lambda x: x["_score"], reverse=True)
    by_z = defaultdict(list)
    for it in rem: by_z[it["_l3"]].append(it)
    short_map = {it["bvid"]: it for it in rem[:120]}
    for z, qz in q_star.items():
        if qz >= 0.02:
            for it in by_z.get(z, [])[:max(6, int(math.ceil(2.2 * limit * qz)))]:
                short_map[it["bvid"]] = it
    shortlist = list(short_map.values())

    # True Steck (2018) marginal KL reduction (WITHOUT * step_t bug!)
    # Full objective: sum(r_i) - lambda_cal * K * KL(q* || q_tilde(S))
    # So exact step marginal KL reduction is K * sum_z q*(z) * log(q_tilde_new / q_tilde_old), bounded cleanly!
    while len(chosen) < limit and shortlist:
        t = len(chosen) + 1
        best_it, best_g = None, -1e9
        drop = set()
        for it in shortlist:
            bv = it["bvid"]
            if bv in chosen_bv: drop.add(bv); continue
            aid = it["author_id"]
            if aid > 0 and a_cnts[aid] >= auth_cap(aid): continue
            nv = it["_nvec"]
            if nv is not None and chosen_vecs and max(dot_vec(nv, cv) for cv in chosen_vecs) > 0.82:
                drop.add(bv); continue
            z = it["_l3"]
            qz = q_star.get(z, 0.0)
            if qz > 1e-9:
                nz = z_cnts.get(z, 0)
                num = 0.95 * ((nz + 1) / t) + 0.05 * qz
                den = 0.95 * (nz / t) + 0.05 * qz
                d_kl = min(0.8, limit * qz * math.log(num / den) * 0.15)  # bounded so garbage never beats masterpieces!
            else:
                d_kl = 0.0
            g = it["_score"] + 0.40 * d_kl
            if g > best_g:
                best_g, best_it = g, it
        if drop:
            shortlist = [it for it in shortlist if it["bvid"] not in drop]
        if best_it is None:
            break
        try_add(best_it)
        shortlist = [it for it in shortlist if it["bvid"] != best_it["bvid"]]

    # Stage 4: Pure Gumbel-Plackett-Luce ordering (SNR balanced, 0.5*z_sc + 0.45*Gumbel) + 5-line non-adj
    pin_out = [it for it in chosen if it["_is_pin"]]
    rest = [it for it in chosen if not it["_is_pin"]]
    if len(rest) > 1:
        scs = [it["_score"] for it in rest]
        ms = sum(scs) / len(scs)
        vs = sum((s - ms) ** 2 for s in scs) / len(scs)
        ss = math.sqrt(vs) if vs > 1e-9 else 1.0
        keyed = []
        for it in rest:
            zsc = (it["_score"] - ms) / ss
            u = max(1e-9, min(1.0 - 1e-9, random.random()))
            gumbel = -math.log(-math.log(u))
            keyed.append((0.5 * zsc + 0.55 * gumbel, it))
        keyed.sort(key=lambda x: x[0], reverse=True)
        pool_o = [it for _, it in keyed]
        ordered = []
        while pool_o:
            prev_z = ordered[-1]["_l3"] if ordered else (pin_out[-1]["_l3"] if pin_out else "")
            pk = next((c for c in pool_o if c["_l3"] != prev_z), pool_o[0])
            ordered.append(pk); pool_o.remove(pk)
        chosen = pin_out + ordered
    return chosen, {"kappa": round(kappa, 3), "c_zone": round(kappa_z * (hhi_zone ** 0.75), 3), "eps": round(epsilon, 3), "max_pa": round(max(p_auth.values(), default=0.0), 3)}


def part4_personas_and_100ref():
    print("\n============================================================", flush=True)
    print("PART 4: V4-MINIMAL 100-REFRESH & 6-PERSONA STRESS AUDIT", flush=True)
    print("============================================================", flush=True)
    from empirical_deep_audit import load_watch_and_snap
    s1, w1 = load_watch_and_snap(1)
    s4, w4 = load_watch_and_snap(4)

    # 100-refresh test on uid=1 and uid=4
    for name, snap, wr, lvl in [("uid=1(bal)", s1, w1, "balanced"), ("uid=4(foc)", s4, w4, "focused")]:
        random.seed(2026)
        now0 = int(snap["now"])
        served_48 = {}
        s3d_auth = Counter()
        s1_cnt = Counter(); s2_cnt = Counter(); all_z = Counter(); all_bv = []; max_apg = []; ages = []; fol_n = 0
        for r in range(100):
            now = now0 + (r + 1) * 120
            act48 = {bv for bv, ts in served_48.items() if now - ts < 48 * 3600}
            cards, meta = v4_rank(snap, wr, level=lvl, served_bvid_48h=act48, served_author_3d=s3d_auth, now_override=now)
            ac = Counter(c["author_id"] for c in cards if c["author_id"] > 0)
            max_apg.append(max(ac.values(), default=0))
            if cards: s1_cnt[cards[0]["_l3"]] += 1
            if len(cards) > 1: s2_cnt[cards[1]["_l3"]] += 1
            for c in cards:
                all_bv.append(c["bvid"]); all_z[c["_l3"]] += 1; ages.append(c["_age_d"])
                if c["_is_fol"]: fol_n += 1
                served_48[c["bvid"]] = now
                if c["author_id"] > 0: s3d_auth[c["author_id"]] += 1
        ages.sort()
        print(f"  [100-ref {name}] uniq={len(set(all_bv))}/{len(all_bv)} ({len(set(all_bv))/len(all_bv)*100:.1f}%) | age_p50={ages[len(ages)//2]:.1f}d age_p90={ages[int(len(ages)*0.9)]:.1f}d | followed={fol_n/len(all_bv)*100:.1f}% | maxApg={max(max_apg)} | #1={s1_cnt.most_common(1)[0]}({len(s1_cnt)}z) #2={s2_cnt.most_common(1)[0]}({len(s2_cnt)}z)", flush=True)
        print(f"    top5_zones={[(z, round(v/len(all_bv)*100,1)) for z,v in all_z.most_common(5)]}", flush=True)

    # 6 Extreme Personas (single-page audit)
    now1 = int(s1["now"])
    # Persona C: 100 动漫剪辑 from 100 diff authors
    anime_rows = [c for c in s1["candidates"] if (c.get("_l3_label") == "动漫剪辑")][:60]
    wc = [{"bvid": f"PC_{i}", "author_id": 100000 + i, "last_watched_at": now1 - 3600 * i, "dwell_sec": 200, "max_progress": 0.9, "tname_v2": "动漫剪辑", "tname": "动漫剪辑", "tid_v2": 253, "_l3": "动漫剪辑", "_nvec": c.get("_nvec")} for i, c in enumerate(anime_rows)]
    sc = dict(s1); sc["all_watched_bvids"] = set(); sc["followed_authors"] = set(); sc["regular_authors"] = set(); sc["pinned_creators"] = set(); sc["creator_seen_before"] = {}
    cards_c, mc = v4_rank(sc, wc, level="balanced")
    print(f"  [Persona C: Mono-zone, 60 diff authors] meta={mc} maxAuth={max(Counter(c['author_id'] for c in cards_c).values())} anime={sum(1 for c in cards_c if c['_l3']=='动漫剪辑')}/28", flush=True)

    # Persona D: 6 distinct zones, ONLY 1 creator per zone (20 watches each = 120 watches)
    wd = []
    zones_d = ["动漫剪辑", "电脑", "AI杂谈", "沙盒类", "美食记录", "单机主机类游戏"]
    for zi, zn in enumerate(zones_d):
        cand_z = next((c for c in s1["candidates"] if c.get("_l3_label") == zn and c.get("_nvec") is not None), None)
        nv_z = cand_z["_nvec"] if cand_z else None
        for k in range(20):
            wd.append({"bvid": f"PD_{zi}_{k}", "author_id": 200000 + zi, "last_watched_at": now1 - 3600 * k, "dwell_sec": 300, "max_progress": 0.9, "tname_v2": zn, "tname": zn, "_l3": zn, "_nvec": nv_z})
    cards_d, md = v4_rank(sc, wd, level="balanced")
    print(f"  [Persona D: 6 zones, 1 author/zone] meta={md} top_zones={Counter(c['_l3'] for c in cards_d).most_common(6)}", flush=True)

    # Persona E: Cold start (0 watches, 1 watch)
    cards_e0, me0 = v4_rank(sc, [], level="balanced")
    cards_e1, me1 = v4_rank(sc, wc[:1], level="balanced")
    print(f"  [Persona E: Cold start 0w/1w] 0w: meta={me0} z={len({c['_l3'] for c in cards_e0})} | 1w: meta={me1} z={len({c['_l3'] for c in cards_e1})}", flush=True)

    # Persona F: Single 20-minute video ONLY vs 10 short 1-min videos
    wf_20m = [{"bvid": "PF_20M", "author_id": 300001, "last_watched_at": now1 - 600, "dwell_sec": 1200, "max_progress": 1.0, "tname_v2": "沙盒类", "tname": "沙盒类", "_l3": "沙盒类", "_nvec": None}]
    wf_10x1m = [{"bvid": f"PF_1M_{i}", "author_id": 300010 + i, "last_watched_at": now1 - 600 * i, "dwell_sec": 60, "max_progress": 1.0, "tname_v2": "电脑", "tname": "电脑", "_l3": "电脑", "_nvec": None} for i in range(10)]
    cards_f1, mf1 = v4_rank(sc, wf_20m, level="balanced")
    cards_f2, mf2 = v4_rank(sc, wf_20m + wf_10x1m, level="balanced")
    print(f"  [Persona F: 1x 20m video] meta={mf1} 沙盒类={sum(1 for c in cards_f1 if c['_l3']=='沙盒类')}/28", flush=True)
    print(f"  [Persona F: 1x 20m MC + 10x 1m PC] meta={mf2} 电脑={sum(1 for c in cards_f2 if c['_l3']=='电脑')}/28 沙盒类={sum(1 for c in cards_f2 if c['_l3']=='沙盒类')}/28", flush=True)


def load_watch_and_snap(uid: int):
    snap = fetch_ranker_snapshot(user_id=uid)
    for c in snap["candidates"]:
        c["_l3_label"] = (resolve_partition_info(c)["l3_label"] or "").strip()
        c["_nvec"] = _norm_vec(c.get("embedding"))
        c["_nt"] = _norm_title(c.get("title") or "")
    conn = sqlite3.connect(f"file:{sim_db}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    wrows = [dict(r) for r in conn.execute("SELECT w.*, v.author_id, v.tname, v.tname_v2, v.tid, v.tid_v2, v.pid_v2, v.pid_name_v2, v.embedding FROM watch_events w JOIN videos v ON v.bvid=w.bvid WHERE w.user_id=?", (uid,)).fetchall()]
    for w in wrows:
        w["_is_fav"] = False
        w["_nvec"] = _norm_vec(w.get("embedding"))
        w["_l3"] = (resolve_partition_info(w)["l3_label"] or "").strip()
    conn.close()
    return snap, wrows


if __name__ == "__main__":
    t0 = time.perf_counter()
    part1_click_replay()
    part2_embedding_anisotropy()
    part3_30d_velocity()
    # Fix self-import name
    sys.modules["empirical_deep_audit"] = sys.modules[__name__]
    part4_personas_and_100ref()
    print(f"\nALL PARTS COMPLETE in {round(time.perf_counter()-t0, 2)}s", flush=True)
