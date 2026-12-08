import random
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import sys

REPO_RECO = Path(__file__).resolve().parent.parent / "reco"
if str(REPO_RECO) not in sys.path:
    sys.path.insert(0, str(REPO_RECO))

import db
import home_feed
import ranker
import service
import store
import training
from feedback import build_feedback_sets, filter_related_items
from head_order import reorder_head
from taxonomy import resolve_partition_info


class TestYouTubeUacMmr(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db_path = Path(self.temp.name) / "reco.db"
        self.p_path = patch.object(db, "_DB_PATH", self.db_path)
        self.p_conn = patch.object(db, "_conn", None)
        self.p_path.start()
        self.p_conn.start()
        self.addCleanup(self.p_path.stop)
        self.addCleanup(self.p_conn.stop)
        self.addCleanup(self._close_db)

    def _close_db(self):
        if db._conn is not None:
            db._conn.close()
            db._conn = None

    def test_taxonomy_unifies_watched_genre_and_empty_candidate_genre(self):
        watched = {"genre": "Gaming", "title": "Random Title"}
        cand = {"genre": "", "title": "Minecraft 生存攻略第1期"}
        self.assertEqual(resolve_partition_info(watched)["l3_label"], "游戏")
        self.assertEqual(resolve_partition_info(cand)["l3_label"], "游戏")

    def test_graded_feedback_soft_vs_hard_author_and_main_food(self):
        now = 1_800_000_000
        rows_one = [
            {"target_type": "video", "target_key": "vid1", "action": "dislike", "created_at": now - 10, "fb_author_id": "ch1"},
            {"target_type": "genre", "target_key": "科技数码", "action": "reduce", "created_at": now - 10},
        ]
        flt1 = build_feedback_sets(rows_one, now=now)
        self.assertIn("vid1", flt1["vids"])
        self.assertIn("ch1", flt1["soft_authors"])
        self.assertNotIn("ch1", flt1["authors"])
        self.assertEqual(flt1["tname_counts"]["科技数码"], 1)

        rows_two = rows_one + [
            {"target_type": "video", "target_key": "vid2", "action": "dislike", "created_at": now - 5, "fb_author_id": "ch1"},
        ]
        flt2 = build_feedback_sets(rows_two, now=now)
        self.assertIn("ch1", flt2["authors"])
        self.assertNotIn("ch1", flt2["soft_authors"])

        related = [
            {"videoId": "vid1", "authorId": "ch1", "genre": "Music"},
            {"videoId": "vid3", "authorId": "ch2", "genre": "科技数码"},
            {"videoId": "vid4", "authorId": "ch3", "genre": "Music"},
        ]
        kept = filter_related_items(related, rows_one, now=now)
        self.assertEqual([x["videoId"] for x in kept], ["vid4"])

    def test_head_order_rotates_first_two_slots(self):
        cards = [
            {"videoId": "a", "genre": "游戏", "_domain": "game", "_l3_label": "游戏", "_head_interest": True, "_score": 0.9},
            {"videoId": "b", "genre": "科技数码", "_domain": "tech_digital", "_l3_label": "科技数码", "_head_interest": True, "_score": 0.85},
            {"videoId": "c", "genre": "音乐", "_domain": "music", "_l3_label": "音乐", "_head_interest": True, "_score": 0.8},
        ]
        rotated = reorder_head(cards, cards[:2], [])
        self.assertEqual([c["videoId"] for c in rotated[:2]], ["b", "a"])
        self.assertCountEqual(rotated, cards)

    def test_uac_mmr_calibration_and_main_food_protection(self):
        now = int(time.time())
        def make_vec(seed: int, base_dim: int) -> bytes:
            vec = [0.0] * 32
            vec[base_dim] = 0.65
            vec[4 + (seed % 28)] = 0.75
            return db.pack_vec(vec)

        watches = [
            {"video_id": f"w_tech_{i}", "author_id": f"ch_tech_{i}", "genre": "Science & Technology",
             "title": f"芯片评测 {i}", "last_watched_at": now - 3600, "signal_weight": 1.0,
             "embedding": make_vec(i, 0)}
            for i in range(8)
        ] + [
            {"video_id": f"w_game_{i}", "author_id": f"ch_game_{i}", "genre": "Gaming",
             "title": f"Minecraft 生存 {i}", "last_watched_at": now - 3600, "signal_weight": 1.0,
             "embedding": make_vec(i, 1)}
            for i in range(3)
        ]
        candidates = [
            {"video_id": f"c_tech_{i}", "author_id": f"cand_t_{i}", "author": f"T{i}",
             "genre": "Science & Technology", "title": f"AI 芯片深度分析 {i}", "views": 80000,
             "published": now - 7200, "duration": 600,
             "embedding": make_vec(i, 0)}
            for i in range(25)
        ] + [
            {"video_id": f"c_game_{i}", "author_id": f"cand_g_{i}", "author": f"G{i}",
             "genre": "Gaming", "title": f"我的世界新版本实况 {i}", "views": 60000,
             "published": now - 7200, "duration": 600,
             "embedding": make_vec(i, 1)}
            for i in range(15)
        ] + [
            {"video_id": f"c_music_{i}", "author_id": f"cand_m_{i}", "author": f"M{i}",
             "genre": "Music", "title": f"独立音乐现场 {i}", "views": 50000,
             "published": now - 7200, "duration": 300,
             "embedding": make_vec(i, 2)}
            for i in range(15)
        ]
        snap = {
            "now": now,
            "intervention_level": "balanced",
            "candidates": candidates,
            "watches": watches,
            "effective_watches": watches,
            "fav_watches": [],
            "all_watched_ids": set(),
            "delivered_video_ids": set(),
            "followed_authors": set(),
            "regular_authors": set(),
            "creator_seen_before": {},
            "pinned_creators": set(),
            "recent_served": {},
            "served_3d": [],
            "recent_served_vecs": [],
            "feedback": [
                {"target_type": "genre", "target_key": "科技数码", "action": "reduce", "created_at": now - 10}
            ],
            "arms": {},
            "recent_heads": [],
            "topic_focus": "",
            "block_home_game": False,
        }
        with patch.object(ranker, "filter_videos", side_effect=lambda uid, items: items):
            cards, meta = ranker.get_home_recommendations("testuser", limit=24, snap_override=snap, dry_run=True)
        self.assertEqual(len(cards), 24)
        self.assertGreater(meta["fam_penalized"], 0)
        # Main food protection: tech is still present (not hard-wiped) despite 1 reduce
        self.assertTrue(any(c["recoZone"] == "科技数码" for c in cards))
        self.assertTrue(any(c["recoZone"] == "游戏" for c in cards))
        self.assertTrue(any(c["recoZone"] == "音乐" for c in cards))

    def test_home_feed_state_machine_and_feedback_undo(self):
        now = int(time.time())
        conn = db._get_conn()
        with conn:
            for i in range(45):
                vid = f"ytvid_{i:04d}"
                genre = ("Gaming", "Science & Technology", "Music", "News & Politics")[i % 4]
                conn.execute(
                    """
                    INSERT INTO videos (video_id, title, author, author_id, genre, duration, views, published, updated_at)
                    VALUES (?, ?, ?, ?, ?, 300, 50000, ?, ?)
                    """,
                    (vid, f"Video {genre} {i}", f"Author {i}", f"UC_{i}", genre, now - 3600, now),
                )
                conn.execute(
                    """
                    INSERT INTO candidate_pool (user_id, video_id, source_bucket, fetched_at, expires_at)
                    VALUES ('__global__', ?, 'explore', ?, ?)
                    """,
                    (vid, now, now + 86400),
                )

        batch1, _, has_prev1, rev1 = home_feed.read_home_feed("testuser", limit=20)
        self.assertEqual(len(batch1), 20)
        self.assertFalse(has_prev1)
        first_card = batch1[0]
        self.assertGreater(first_card["recoEventId"], 0)

        # Reduce trigger card hides only that trigger card, undo restores it
        fb_id = service.apply_feedback(
            user_id="testuser",
            target_type="genre",
            target_key=first_card["genre"],
            action="reduce",
            video_id=first_card["videoId"],
            event_id=first_card["recoEventId"],
        )
        after_reduce, _, _, _ = home_feed.read_home_feed("testuser", limit=20)
        self.assertNotIn(first_card["videoId"], [c["videoId"] for c in after_reduce])

        store.remove_feedback("testuser", fb_id)
        after_undo, _, _, _ = home_feed.read_home_feed("testuser", limit=20)
        self.assertEqual([c["videoId"] for c in after_undo], [c["videoId"] for c in batch1])

        # Refresh produces disjoint batch, restore goes back to batch1
        status, rev2 = home_feed.change_home_feed("testuser", "refresh", "op-refresh-1", rev1, limit=20)
        self.assertEqual(status, "ok")
        batch2, _, has_prev2, _ = home_feed.read_home_feed("testuser", limit=20)
        self.assertEqual(len(batch2), 20)
        self.assertTrue(has_prev2)
        self.assertTrue({c["videoId"] for c in batch1}.isdisjoint({c["videoId"] for c in batch2}))

        status, rev3 = home_feed.change_home_feed("testuser", "restore", "op-restore-1", rev2, limit=20)
        self.assertEqual(status, "ok")
        restored, _, _, _ = home_feed.read_home_feed("testuser", limit=20)
        self.assertEqual([c["videoId"] for c in restored], [c["videoId"] for c in batch1])

    def test_training_two_phase_ack(self):
        events = [{"event_id": 10, "cost": -1.0}, {"event_id": 11, "cost": 0.05}]
        with (
            patch.object(training, "read_ready_bandit_training_batch", return_value=events),
            patch.object(training, "learn_batch", side_effect=[None, {"accepted_event_ids": [10]}]),
            patch.object(training, "mark_bandit_training_success") as mark,
        ):
            self.assertEqual(training.train_ready_events(user_id="testuser"), 0)
            mark.assert_not_called()
            self.assertEqual(training.train_ready_events(user_id="testuser"), 1)
            mark.assert_called_once_with(user_id="testuser", events=events[:1])


if __name__ == "__main__":
    unittest.main()
