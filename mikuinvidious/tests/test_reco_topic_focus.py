import random
import time
import unittest
from unittest.mock import patch

from miku.reco.head_order import reorder_head
from miku.reco.ranker import get_home_recommendations
from miku.reco.topic_focus import personal_focus_enabled


class TopicFocusTests(unittest.TestCase):
    def test_legacy_enabled_preference_uses_personal_focus(self):
        self.assertTrue(personal_focus_enabled("minecraft"))
        self.assertTrue(personal_focus_enabled("personal"))
        self.assertFalse(personal_focus_enabled(""))

    def test_both_head_slots_rotate_without_changing_membership(self):
        cards = [
            {"bvid": "a", "tname": "动漫", "_head_interest": True},
            {"bvid": "b", "tname": "AI", "_head_interest": True},
            {"bvid": "c", "tname": "电脑", "_head_interest": True},
            {"bvid": "d", "tname": "单机", "_head_interest": True},
        ]
        result = reorder_head(cards, cards[:2], [])
        self.assertEqual([card["bvid"] for card in result[:2]], ["b", "a"])
        self.assertCountEqual(result, cards)

    def test_head_rotates_beyond_top_three_and_uses_longer_history(self):
        anime = [{"bvid": str(i), "tname": "动漫", "_head_interest": True} for i in range(7)]
        weak = {"bvid": "weak", "tname": "美食", "_head_interest": False}
        ai = {"bvid": "ai", "tname": "AI", "_head_interest": True}
        game = {"bvid": "game", "tname": "单机", "_head_interest": True}
        cards = [*anime, weak, ai, game]
        history = [{"tname": topic, "slate_pos": 0} for topic in ("动漫", "AI", "动漫", "AI")]
        result = reorder_head(cards, [anime[0], ai], history)
        self.assertEqual([card["tname"] for card in result[:2]], ["单机", "动漫"])
        self.assertCountEqual(result, cards)

    def test_head_does_not_promote_a_weak_card_just_to_rotate(self):
        anime = {"bvid": "anime", "tname": "动漫", "_head_interest": True, "_score": 0.5}
        weak = {"bvid": "weak", "tname": "AI", "_head_interest": True, "_score": 0.12}
        self.assertEqual(reorder_head([anime, weak], [anime], [])[0], anime)

    def test_head_rotates_across_domains_as_well_as_partitions(self):
        ai = {"tname": "AI杂谈", "_domain": "tech_digital", "_head_interest": True, "_score": 0.52}
        tech = {"tname": "电脑", "_domain": "tech_digital", "_head_interest": True, "_score": 0.53}
        game = {"tname": "单机", "_domain": "game", "_head_interest": True, "_score": 0.49}
        cards = reorder_head([tech, ai, game], [ai], [])
        self.assertEqual(cards[:2], [game, tech])

    def test_personal_focus_prioritizes_current_interests_with_exploration(self):
        now = int(time.time())
        zones = ("动漫剪辑", "AI杂谈", "美食制作")
        candidates = [
            {"bvid": f"BV{zone}{i}", "title": f"{zone} 新稿 {i}", "author_id": 10 * i + zidx + 1,
             "tname": zone, "pubdate": now - 1800, "views": 10000, "pic": ""}
            for zidx, zone in enumerate(zones)
            for i in range(30)
        ]
        snapshot = {
            "now": now, "intervention_level": "balanced", "topic_focus": "personal",
            "candidates": candidates, "all_watched_bvids": set(), "feedback": [],
            "delivered_bvids": {"BV动漫剪辑0", "BVAI杂谈0"}, "watches": [],
        }
        with patch("miku.reco.ranker.filter_videos", side_effect=lambda rows, **kwargs: rows):
            for interest in zones[:2]:
                history = [
                    {"bvid": f"BVhistory{zone}{n}", "author_id": 800 + n,
                     "tname": zone, "signal_weight": 1.0,
                     "last_watched_at": now if interest == zone else now - 120 * 86400}
                    for zone in zones[:2] for n in range(6)
                ]
                random.seed(7)
                cards, _ = get_home_recommendations(
                    28, snap_override={**snapshot, "effective_watches": history}, dry_run=True,
                )
                self.assertEqual(len(cards), 28)
                self.assertEqual(cards[0]["tname"], interest)
                self.assertGreater(sum(c["tname"] == interest for c in cards), 14)
                self.assertTrue(any(c["tname"] == "美食制作" for c in cards))
                self.assertFalse({c["bvid"] for c in cards} & snapshot["delivered_bvids"])

    def test_personal_focus_handles_missing_interests_and_keeps_author_limit(self):
        now = int(time.time())
        snapshot = {
            "now": now, "intervention_level": "focused", "topic_focus": "personal",
            "candidates": [
                {"bvid": f"BVother{i}", "title": f"绘画教程 {i}",
                 "author_id": 42 if i < 10 else i+100,
                 "tname": "同人绘画", "pubdate": now - 1800, "views": 10000, "pic": ""}
                for i in range(40)
            ],
            "all_watched_bvids": set(), "feedback": [], "watches": [],
        }
        with patch("miku.reco.ranker.filter_videos", side_effect=lambda rows, **kwargs: rows):
            cards, _ = get_home_recommendations(28, snap_override=snapshot, dry_run=True)
        self.assertEqual(len(cards), 28)
        self.assertLessEqual(sum(card["author_id"] == 42 for card in cards), 2)
