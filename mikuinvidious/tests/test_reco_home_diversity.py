import random
import time
import unittest
from unittest.mock import patch

from miku.reco.db import pack_vec
from miku.reco.ranker import (
    _compose_slate,
    _content_features,
    _interest_evidence,
    _same_topic,
    get_home_recommendations,
)
from miku.reco.training import train_ready_events


class TestRecoHomeDiversity(unittest.TestCase):
    def test_interest_requires_three_distinct_creators_with_completed_watches(self):
        now = 1_800_000_000
        watch = {"title": "世界盒子实况", "tid": 17, "author_id": 1, "completed_at": now, "signal_weight": 1.0}
        first_creator = [dict(watch, bvid=f"video{index}") for index in range(15)]
        snapshot = {"now": now, "feedback": [], "daily_watches": first_creator}
        self.assertEqual(_interest_evidence(snapshot), {})
        first_creator.extend([
            dict(watch, bvid="second", title="WorldBox 实况", author_id=2),
            dict(watch, bvid="old-third", author_id=3, completed_at=now - 91 * 86400),
            dict(watch, bvid="incomplete-third", author_id=3, completed_at=0,
                 last_watched_at=now, signal_weight=0.48),
        ])
        self.assertEqual(_interest_evidence(snapshot), {})
        first_creator.append(dict(watch, bvid="third", author_id=3, tid=0, title="世界沙盒实况"))
        self.assertEqual(_interest_evidence(snapshot), {"世界盒子": 0.04})
        first_creator.append(dict(watch, bvid="third-again", author_id=3))
        self.assertEqual(_interest_evidence(snapshot), {"世界盒子": 0.04})
        first_creator[0:15] = [dict(watch, bvid="partial", completed_at=0,
                                    last_watched_at=now, signal_weight=0.5)]
        self.assertAlmostEqual(_interest_evidence(snapshot)["世界盒子"], 0.04 * 2.5 / 3)

    def test_fresh_creator_upload_wins_without_topic_interest_or_views(self):
        now = int(time.time())
        def item(index, title, *, author, age, views):
            return {
                "bvid": f"BV{index:010d}", "title": title, "author_id": author,
                "views": views, "pubdate": now - age, "pic": "https://example.test/cover.jpg",
            }

        candidates = [
            item(1, "末影大黑的 WorldBox 新作", author=19, age=180, views=3),
            item(2, "末影大黑的 世界盒子旧作", author=19, age=30 * 86400, views=50000),
            item(3, "世界沙盒攻略", author=15, age=20, views=50000),
            item(4, "世界盒子冒险", author=19, age=86400, views=10000),
        ] + [
            item(index, chr(0x5000 + index), author=index + 100, age=120, views=6000)
            for index in range(5, 40)
        ]
        snap = {
            "now": now, "intervention_level": "balanced", "all_watched_bvids": set(),
            "feedback": [], "daily_watches": [], "watches": [], "candidates": candidates,
            "regular_authors": {19},
        }
        prefix = "miku.reco.ranker"
        with (
            patch(f"{prefix}.fetch_ranker_snapshot", return_value=snap),
            patch(f"{prefix}.filter_videos", side_effect=lambda items, **kwargs: items),
            patch(f"{prefix}.predict_slate", return_value=None),
            patch(f"{prefix}.log_bandit_slate", return_value={}),
        ):
            for level in ("explore", "balanced", "focused"):
                snap["intervention_level"] = level
                cards, _ = get_home_recommendations()
                ids = [card["bvid"] for card in cards]
                self.assertEqual(len(ids), 28)
                self.assertEqual(ids[0], candidates[0]["bvid"])
                self.assertTrue({item["bvid"] for item in candidates[1:4]}.isdisjoint(ids))

    def test_modes_and_topic_cap(self):
        candidates = []
        for index in range(85):
            item = {
                "title": f"塞尔达传说攻略 {index}" if index < 15 else f"{chr(0x5000 + index)}实测",
                "author_id": index + 1,
                "_domain": str(index % 7),
                "_interest_key": ("regular" if index % 2 else "new") + str(index % 5),
            }
            _content_features(item)
            candidates.append(item)
        stable = {f"regular{index}": 2.0 for index in range(5)}
        for level, expected in (("explore", 6), ("balanced", 11), ("focused", 20)):
            with self.subTest(level=level), patch("miku.reco.ranker.random.choices", random.Random(71).choices):
                picks, target = _compose_slate(candidates, [1.0] * len(candidates), stable, limit=28, level=level)
                indexes = [pick[0] for pick in picks]
                self.assertEqual((len(picks), target, sum(pick[2] for pick in picks)), (28, expected, expected))
                self.assertLessEqual(sum(index < 15 for index in indexes), 1)
                for index, probability, _, eligible in picks:
                    self.assertIn(index, eligible)
                    self.assertGreater(probability, 0)
                    self.assertLessEqual(probability, 1)

    def test_sidebar_matches_wait_for_topic_evidence_except_regular_creators(self):
        now = int(time.time())
        common = {
            "views": 8000, "pubdate": now - 60, "pic": "https://example.test/cover.jpg",
            "source_bucket": "related", "seed_bvid": "BVseed",
            "seed_title": "当灭世灾异降临修仙世界", "seed_tags_json": '["worldbox"]',
        }
        candidates = [
            dict(common, bvid="BVrelated", author_id=20, title="世界盒子新模组"),
            dict(common, bvid="BVregular", author_id=19, title="WorldBox 新作", views=1),
            dict(common, bvid="BVunrelated", author_id=21, title="如何修理旧相机"),
            dict(common, bvid="BVdaily", author_id=22, title="长江存储扩产｜显卡日报12月1日",
                 seed_bvid="BVdailyseed", seed_title="【显卡日报】11月30日"),
        ]
        snapshot = {
            "now": now, "intervention_level": "balanced", "all_watched_bvids": set(),
            "feedback": [], "daily_watches": [], "watches": [], "candidates": candidates,
            "regular_authors": {19},
        }
        prefix = "miku.reco.ranker"
        with (
            patch(f"{prefix}.fetch_ranker_snapshot", return_value=snapshot),
            patch(f"{prefix}.filter_videos", side_effect=lambda items, **kwargs: items),
            patch(f"{prefix}.predict_slate", return_value=None),
            patch(f"{prefix}.log_bandit_slate", return_value={}),
        ):
            cards, meta = get_home_recommendations()
            self.assertEqual([card["bvid"] for card in cards], ["BVregular", "BVunrelated"])
            self.assertEqual(meta["eligible_count"], 2)

            snapshot["regular_authors"] = set()
            snapshot["daily_watches"] = [
                {"bvid": f"BVwatch{author}", "author_id": author, "title": "世界盒子",
                 "completed_at": now, "signal_weight": 1.0}
                for author in (1, 2, 3)
            ]
            cards, _ = get_home_recommendations()
            self.assertEqual({card["bvid"] for card in cards}, {"BVrelated", "BVunrelated"})

    def test_new_partition_uploads_do_not_need_five_thousand_views(self):
        now = int(time.time())
        candidates = [
            {
                "bvid": f"BV{index:010d}", "title": f"分区新稿 {index}", "author_id": index + 1,
                "views": 50, "pubdate": now - 300, "pic": "https://example.test/cover.jpg",
                "source_bucket": "zone_new",
            }
            for index in range(35)
        ]
        snapshot = {
            "now": now, "intervention_level": "balanced", "all_watched_bvids": set(),
            "feedback": [], "daily_watches": [], "watches": [], "candidates": candidates,
        }
        prefix = "miku.reco.ranker"
        with (
            patch(f"{prefix}.fetch_ranker_snapshot", return_value=snapshot),
            patch(f"{prefix}.filter_videos", side_effect=lambda items, **kwargs: items),
            patch(f"{prefix}.predict_slate", return_value=None),
            patch(f"{prefix}.log_bandit_slate", return_value={}),
        ):
            cards, meta = get_home_recommendations()
        self.assertGreaterEqual(len(cards), 10)
        self.assertEqual(meta["eligible_count"], 35)

    def test_topic_cap_allows_unrelated_videos_in_same_partition(self):
        groups = [
            [{"title": "今日试玩介绍", "tid_v2": 2066}, {"title": "流程实况回放", "tid": 17, "tname": "单机游戏"}],
            [{"title": "沙盒游戏从零开荒"}, {"title": "我最爱的沙盒类游戏"}],
            [{"title": "主机游戏入门"}, {"title": "主机类游戏盘点"}],
            [{"title": "PC硬件挑选"}, {"title": "组装电脑实录"}],
            [{"title": "动画混剪群像"}, {"title": "AMV节奏剪辑"}],
            [{"title": "手书角色生贺"}, {"title": "纯手书个人作"}],
            [{"title": "暗黑破坏神3DS移植"}, {"title": "传送门安卓版移植"}],
            [{"title": "甲乙丙", "tid_v2": 2094}, {"title": "天地人", "tid_v2": 2094}],
        ]
        candidates = []
        for group, videos in enumerate(groups):
            for video in videos:
                video.update(_domain=str(group), _interest_key="t0")
                _content_features(video)
                candidates.append(video)
        picks, _ = _compose_slate(candidates, [1.0] * len(candidates), {}, limit=28, level="balanced")
        selected_groups = [idx // 2 for idx, *_ in picks]
        self.assertGreaterEqual(len(picks), 7)
        self.assertEqual(selected_groups.count(7), 2)
        self.assertTrue(all(selected_groups.count(group) <= 1 for group in range(7)))
        self.assertTrue(_same_topic(candidates[0], candidates[4]))

    def test_exploration_can_fill_unused_interest_slots(self):
        candidates = [
            {"title": "动画混剪群像", "_interest_key": "anime", "_domain": "anime"},
            {"title": "AMV节奏剪辑", "_interest_key": "anime", "_domain": "anime"},
        ]
        candidates.extend(
            {"title": chr(0x5000 + index), "_interest_key": "new", "_domain": "other",
             "_recently_served": index >= 21}
            for index in range(27)
        )
        for candidate in candidates:
            _content_features(candidate)
        picks, _ = _compose_slate(candidates, [1.0] * len(candidates), {"anime": 2.0}, limit=28, level="balanced")
        self.assertEqual(len(picks), 28)
        self.assertEqual(sum(pick[2] for pick in picks), 1)
        self.assertTrue(all(idx < 23 for idx, *_ in picks[:22]))

    def test_source_and_fetch_time_do_not_change_home_selection(self):
        now = int(time.time())
        candidates = [
            {
                "bvid": f"BV{index:010d}", "title": chr(0x5000 + index),
                "views": 6000, "pubdate": now - 3600, "pic": "https://example.test/cover.jpg",
                "source_bucket": "zone_new", "fetched_at": now - 86400,
            }
            for index in range(2000)
        ]
        snap = {
            "now": now, "intervention_level": "balanced", "all_watched_bvids": set(),
            "feedback": [], "daily_watches": [], "watches": [], "candidates": candidates,
        }
        prefix = "miku.reco.ranker"
        original_state = random.getstate()
        try:
            with (
                patch(f"{prefix}.fetch_ranker_snapshot", return_value=snap),
                patch(f"{prefix}.filter_videos", side_effect=lambda items, **kwargs: items),
                patch(f"{prefix}.predict_slate", return_value=None) as predict,
                patch(f"{prefix}.log_bandit_slate", return_value={}),
            ):
                random.seed(42)
                first_cards, _ = get_home_recommendations()
                first_batch = predict.call_args.kwargs["candidates"]
                self.assertEqual(len(first_batch), 160)
                self.assertEqual(len(first_cards), 28)
                self.assertTrue(any(int(c["bvid"][2:]) >= 160 for c in first_batch))
                for candidate in candidates[-30:]:
                    candidate.update(source_bucket="related", fetched_at=now)
                random.seed(42)
                second_cards, _ = get_home_recommendations()
                self.assertEqual(first_batch, predict.call_args.kwargs["candidates"])
                self.assertEqual([card["bvid"] for card in first_cards],
                                 [card["bvid"] for card in second_cards])
        finally:
            random.setstate(original_state)

    def test_embedding_does_not_override_explicit_topic_rules(self):
        left = {"title": "甲乙丙", "embedding": pack_vec([1, 0])}
        right = {"title": "天地人", "embedding": pack_vec([1, 0])}
        _content_features(left)
        _content_features(right)
        self.assertFalse(_same_topic(left, right))

    def test_moderate_embedding_similarity_does_not_merge_distinct_topics(self):
        left = {"title": "甲乙丙", "embedding": pack_vec([1, 0])}
        right = {"title": "天地人", "embedding": pack_vec([0.85, 0.5267827])}
        _content_features(left)
        _content_features(right)
        self.assertFalse(_same_topic(left, right))

    def test_only_acknowledged_events_are_marked_trained(self):
        events = [{"event_id": 1, "cost": -1}, {"event_id": 2, "cost": 0.1}]
        prefix = "miku.reco.training"
        with (
            patch(f"{prefix}.read_ready_bandit_training_batch", return_value=events),
            patch(f"{prefix}.learn_batch", side_effect=[None, {"accepted_event_ids": [1]}]),
            patch(f"{prefix}.mark_bandit_training_success") as mark,
        ):
            self.assertEqual(train_ready_events(user_id=5), 0)
            mark.assert_not_called()
            self.assertEqual(train_ready_events(user_id=5), 1)
            mark.assert_called_once_with(user_id=5, events=events[:1])
