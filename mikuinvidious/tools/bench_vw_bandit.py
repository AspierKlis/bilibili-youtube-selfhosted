"""Verification for 4-tier freshness rules, 3-level v2 taxonomy, and 10,000-step VW Softmax L3 benchmark."""

from __future__ import annotations

import os
import random
import sys
from collections import deque

import httpx

sys.path.insert(0, "/app/python")

from miku.reco.ranker import _passes_freshness_gate  # noqa: E402
from miku.reco.taxonomy import (  # noqa: E402
    DOMAIN_LABELS,
    build_vw_action_features,
    resolve_partition_info,
)

VW_URL = os.environ.get("VW_RECO_URL", "http://vw:8090").rstrip("/")
DOMAINS = [d for d in DOMAIN_LABELS if d != "other"]


def test_freshness_and_v2_taxonomy() -> None:
    now = 1_795_750_000
    reg_ups = {1001}
    watched_latest = {1002: now - 3 * 86400}

    cases = [
        ("20h_timely_normal", {"tid": 203, "title": "今日硬件新闻", "pubdate": now - 20 * 3600, "author_id": 2001}, True),
        ("25h_timely_normal", {"tid": 203, "title": "昨日硬件新闻", "pubdate": now - 25 * 3600, "author_id": 2001}, False),
        ("25h_timely_kw_guide", {"tid": 253, "title": "十月新番导视扫雷", "pubdate": now - 25 * 3600, "author_id": 2001}, False),
        ("30h_timely_regular", {"tid": 253, "title": "十月新番导视扫雷", "pubdate": now - 30 * 3600, "author_id": 1001}, True),
        ("49h_timely_regular", {"tid": 253, "title": "十月新番导视扫雷", "pubdate": now - 49 * 3600, "author_id": 1001}, False),
        ("10d_normal", {"tid": 95, "title": "普通装机评测", "pubdate": now - 10 * 86400, "author_id": 2001}, True),
        ("15d_normal", {"tid": 95, "title": "半月前装机评测", "pubdate": now - 15 * 86400, "author_id": 2001}, False),
        ("nonreg_older_upload", {"tid": 95, "title": "以前发的老视频", "pubdate": now - 5 * 86400, "author_id": 1002}, False),
        ("nonreg_newer_upload", {"tid": 95, "title": "昨天发的新视频", "pubdate": now - 1 * 86400, "author_id": 1002}, True),
        ("25h_timely_v2_news", {"pid_v2": 1009, "tid_v2": 2080, "tname_v2": "科技资讯", "title": "行业快评", "pubdate": now - 25 * 3600, "author_id": 2001}, False),
    ]
    for name, cand, expected in cases:
        ok, _, _ = _passes_freshness_gate(
            cand,
            now=now,
            regular_authors=reg_ups,
            watched_author_latest_pubdate=watched_latest,
        )
        assert ok is expected, f"Freshness case {name} failed: got {ok}, expected {expected}"

    # Verify polluted legacy tid=17 is overridden by official v2 fields (pid_v2=1011, tidv2=2098 -> AI杂谈)
    polluted_ai = {
        "tid": 17,
        "tname": "单机游戏",
        "pid_v2": 1011,
        "pid_name_v2": "人工智能",
        "tidv2": 2098,
        "tnamev2": "AI杂谈",
        "views": 120000,
        "pubdate": now - 3600,
    }
    pinfo = resolve_partition_info(polluted_ai)
    assert pinfo["domain"] == "tech_digital", pinfo
    assert pinfo["l2_key"] == "p1011", pinfo
    assert pinfo["l3_key"] == "v2098", pinfo
    assert pinfo["badge_label"] == "AI杂谈", pinfo
    assert pinfo["path_label"] == "人工智能 / AI杂谈", pinfo

    dom, feats = build_vw_action_features(
        polluted_ai,
        is_regular_creator=False,
        is_followed=False,
        is_time_sensitive=False,
        now=now,
        user_l2_priors={"p1011": 0.1234},
        user_l3_priors={"v2098": 0.0876},
    )
    assert dom == "tech_digital"
    assert feats["l2"] == "p1011" and feats["l3"] == "v2098", feats
    assert "tid" not in feats, f"Legacy polluted tid should not leak into features: {feats}"
    assert feats["u_l2_prior"] == 0.1234 and feats["u_l3_prior"] == 0.0876, feats

    sandbox_cand = {"tid": 17, "pid_v2": 1008, "tid_v2": 2078}
    sp = resolve_partition_info(sandbox_cand)
    assert sp["domain"] == "game" and sp["l2_key"] == "p1008" and sp["l3_key"] == "v2078" and sp["l3_label"] == "沙盒类游戏", sp
    print("[PASS] Freshness rules & 3-level v2 taxonomy deterministic assertions passed.")


def make_synthetic_pool() -> list[dict]:
    cands = []
    idx = 0
    for d in DOMAINS:
        if d == "game":
            # Split game (L2 p1008) evenly into 3 Level-3 sub-partitions: 2078(sandbox), 2071(shooter), 2073(act)
            sub_specs = [(2078, 4), (2071, 4), (2073, 4)]
        else:
            sub_specs = [(0, 10)]
        for tid_v2_val, cnt in sub_specs:
            for _ in range(cnt):
                idx += 1
                l2_key = "p1008" if d == "game" else f"d_{d}"
                l3_key = f"v{tid_v2_val}" if tid_v2_val else f"t_{d}"
                cands.append(
                    {
                        "bvid": f"BV1SIM{idx:06d}",
                        "domain": d,
                        "tid_v2": tid_v2_val,
                        "author_id": 50000 + idx,
                        "features": {
                            "domain": d,
                            "l2": l2_key,
                            "l3": l3_key,
                            "views_b": "5w_20w",
                            "log_views": 0.45,
                            "age_b": "1_3d",
                            "dur_b": "2_10m",
                            "followed": 0,
                            "regular_up": 0,
                            "timely": 0,
                        },
                    }
                )
    return cands


def run_vw_benchmarks() -> None:
    uid_a = 99901
    uid_b = 99902
    rng = random.Random(42)
    pool = make_synthetic_pool()
    bvid_to_idx = {c["bvid"]: i for i, c in enumerate(pool)}
    cand_feats = [c["features"] for c in pool]
    shared = {"tod": "evening", "cold": 0}

    with httpx.Client(timeout=15.0) as client:
        client.post(f"{VW_URL}/reset/{uid_a}")
        client.post(f"{VW_URL}/reset/{uid_b}")

        # Experiment A: Single-video anti-hijack test
        game_idx = next(i for i, c in enumerate(pool) if c["domain"] == "game")
        client.post(
            f"{VW_URL}/learn",
            json={
                "user_id": uid_a,
                "examples": [
                    {
                        "shared_features": shared,
                        "candidates_features": cand_feats,
                        "chosen_idx": game_idx,
                        "cost": -1.0,
                        "probability": 1.0 / len(pool),
                    }
                ],
            },
        ).raise_for_status()

        game_cards = 0
        total_cards = 0
        for s in range(20):
            res = client.post(
                f"{VW_URL}/predict_slate",
                json={
                    "user_id": uid_a,
                    "intervention_level": "balanced",
                    "shared_features": shared,
                    "candidates": pool,
                    "limit": 28,
                    "max_per_domain": 6,
                    "max_per_author": 1,
                    "seed": 100 + s,
                },
            ).json()
            for item in res["selected"]:
                total_cards += 1
                if pool[bvid_to_idx[item["bvid"]]]["domain"] == "game":
                    game_cards += 1
        game_share = game_cards / total_cards
        print(f"[PASS] Exp A (Anti-Hijack after 1 game watch): game share = {game_share:.3f} ({game_cards}/{total_cards})")
        assert game_share < 0.20, f"Single watch hijacked feed: {game_share:.3f}"

        # Experiment B: 10,000-step online Level-3 discrimination inside game (2078 sandbox vs 2071 shooter vs 2073 act)
        client.post(f"{VW_URL}/reset/{uid_a}")
        checkpoints = {100, 500, 1000, 3000, 5000, 10000}
        win_domains: deque[str] = deque(maxlen=250)
        win_l3: deque[int] = deque(maxlen=250)
        win_costs: deque[float] = deque(maxlen=250)
        batch: list[dict] = []

        # Expected random baseline cost across the 132 synthetic items (12*10 + 12 game items):
        # 10 anime * (-0.35) + 4 sandbox * (-0.24) + 4 shooter * (0) + 4 act * (+0.50) + 10 ent * (+0.60) + 100 others * (-0.012)
        random_baseline_cost = (-3.5 - 0.96 + 2.0 + 6.0 - 1.2) / len(pool)

        print("\n[Exp B] Running 10,000-step VW Softmax(lambda=6.0) + Level-3 tid_v2 discrimination simulation...")
        print("  step | anime% | sandbox(2078)% | shooter(2071)% | act(2073)% | ent%  | avg_cost")
        for step in range(1, 10001):
            pred = client.post(
                f"{VW_URL}/predict_slate",
                json={
                    "user_id": uid_a,
                    "intervention_level": "balanced",
                    "shared_features": shared,
                    "candidates": pool,
                    "limit": 1,
                    "max_per_domain": 6,
                    "max_per_author": 1,
                    "seed": step,
                },
            ).json()
            sel = pred["selected"][0]
            cidx = bvid_to_idx[sel["bvid"]]
            dom = pool[cidx]["domain"]
            l3_val = pool[cidx]["tid_v2"]
            prob = sel["chosen_prob"]

            if dom == "anime_acg":
                cost = -1.0 if rng.random() < 0.35 else 0.0
            elif dom == "game" and l3_val == 2078:
                cost = -0.8 if rng.random() < 0.30 else 0.0
            elif dom == "game" and l3_val == 2071:
                cost = 0.0
            elif dom == "game" and l3_val == 2073:
                cost = 1.0 if rng.random() < 0.50 else 0.0
            elif dom == "ent":
                cost = 1.0 if rng.random() < 0.60 else 0.0
            else:
                cost = -0.6 if rng.random() < 0.02 else 0.0

            win_domains.append(dom)
            win_l3.append(l3_val)
            win_costs.append(cost)
            batch.append(
                {
                    "shared_features": shared,
                    "candidates_features": cand_feats,
                    "chosen_idx": cidx,
                    "cost": cost,
                    "probability": prob,
                }
            )
            if len(batch) >= 50 or step in checkpoints:
                client.post(f"{VW_URL}/learn", json={"user_id": uid_a, "examples": batch}).raise_for_status()
                batch.clear()

            if step in checkpoints:
                n_w = len(win_domains)
                anime_pct = sum(1 for d in win_domains if d == "anime_acg") / n_w
                sandbox_pct = sum(1 for t in win_l3 if t == 2078) / n_w
                shooter_pct = sum(1 for t in win_l3 if t == 2071) / n_w
                act_pct = sum(1 for t in win_l3 if t == 2073) / n_w
                ent_pct = sum(1 for d in win_domains if d == "ent") / n_w
                avg_cost = sum(win_costs) / len(win_costs)
                print(
                    f" {step:5d} | {anime_pct*100:5.1f}% | {sandbox_pct*100:13.1f}% | "
                    f"{shooter_pct*100:13.1f}% | {act_pct*100:9.1f}% | {ent_pct*100:4.1f}% | {avg_cost:+.4f}"
                )

        stats_a = client.get(f"{VW_URL}/stats/{uid_a}").json()
        print(f"\n[Exp B Stats] examples_trained={stats_a['examples_trained']}, model_bytes={stats_a['model_bytes']}")
        assert stats_a["examples_trained"] == 10000
        assert stats_a["model_bytes"] > 0
        assert anime_pct > 0.20, f"anime_pct too low: {anime_pct:.3f}"
        assert sandbox_pct > shooter_pct * 3.0, f"L3 sandbox vs shooter failed: sandbox={sandbox_pct:.3f}, shooter={shooter_pct:.3f}"
        assert act_pct < 0.02, f"Disliked L3 act(2073) not suppressed: {act_pct:.3f}"
        assert ent_pct < 0.03, f"Disliked ent domain not suppressed: {ent_pct:.3f}"
        assert avg_cost < random_baseline_cost - 0.10, f"Cost did not beat random baseline: {avg_cost:.4f}"

        # Experiment C: Strict multi-user isolation
        stats_b = client.get(f"{VW_URL}/stats/{uid_b}").json()
        assert stats_b["examples_trained"] == 0, f"User isolation violated: {stats_b}"
        print(f"[PASS] Exp C (Multi-user isolation): user {uid_b} examples_trained=0")

        client.post(f"{VW_URL}/reset/{uid_a}")
        client.post(f"{VW_URL}/reset/{uid_b}")


if __name__ == "__main__":
    test_freshness_and_v2_taxonomy()
    run_vw_benchmarks()
