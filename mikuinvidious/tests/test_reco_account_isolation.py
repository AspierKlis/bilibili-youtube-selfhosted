import sqlite3
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from miku.reco import db, store
from miku.reco.recall import ingest_watch_event


class RecommendationAccountIsolationTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        path = Path(directory) / "recsys.db"
        self.enterContext(patch.object(db, "_DB_PATH", path))
        self.enterContext(patch.object(db, "_conn", None))
        self.enterContext(patch.object(db, "_LEGACY_WATCH_HISTORY", Path(directory) / "missing.json"))
        self.enterContext(patch.object(db, "_LEGACY_SEEN_RCMD", Path(directory) / "missing-seen.json"))
        self.addCleanup(self.close_db)
        self.now = int(time.time())

    def close_db(self):
        if db._conn is not None:
            db._conn.close()

    def video(self, name, *, author=0):
        return {"bvid": name, "title": name, "pubdate": self.now - 10, "views": 8000, "author_id": author}

    def create_other_account(self):
        user, error = store.register_user("xiaoxiao", "password")
        self.assertFalse(error)
        return user["id"]

    def sources(self, user_id):
        snapshot = store.fetch_ranker_snapshot(user_id=user_id)
        return {row["bvid"]: row["source_bucket"] for row in snapshot["candidates"]}

    def test_personal_sources_and_history_are_separate(self):
        other = self.create_other_account()
        db.upsert_candidates_batch([self.video("BVpublic")], source_bucket="popular", ttl_sec=60)
        ingest_watch_event(
            "BVwatchA", self.video("BVwatchA"), vrelated=[self.video("BVrelatedA"), self.video("BVpublic")],
            user_id=1,
        )
        ingest_watch_event(
            "BVwatchB", self.video("BVwatchB"), vrelated=[self.video("BVrelatedB")], user_id=other,
        )
        store.toggle_user_following(other, 42, follow=True)
        self.assertEqual(store.get_regular_creator_accounts(), {42: [other]})
        db.upsert_candidates_batch(
            [self.video("BVcreator", author=42)], source_bucket="creator_update", ttl_sec=60, user_id=other,
        )

        self.assertEqual(self.sources(1), {"BVpublic": "related", "BVrelatedA": "related"})
        self.assertEqual(self.sources(other), {
            "BVpublic": "popular", "BVrelatedB": "related", "BVcreator": "creator_update",
        })
        self.assertEqual(store.fetch_ranker_snapshot(user_id=1)["all_watched_bvids"], {"BVwatchA"})
        self.assertEqual(store.fetch_ranker_snapshot(user_id=other)["all_watched_bvids"], {"BVwatchB"})
        self.assertEqual(store.get_reco_stats(user_id=1)["related_pool_count"], 2)
        self.assertEqual(store.get_reco_stats(user_id=other)["related_pool_count"], 1)
        with self.assertRaises(ValueError):
            db.upsert_candidates_batch([self.video("BVunscoped")], source_bucket="related", ttl_sec=60)

        with patch("miku.reco.vw_client.reset_user_model"):
            store.clear_user_data(other)
        self.assertEqual(self.sources(other), {"BVpublic": "popular"})
        self.assertEqual(self.sources(1), {"BVpublic": "related", "BVrelatedA": "related"})

    def test_completion_is_scoped_and_seeking_does_not_qualify(self):
        other = self.create_other_account()
        for name in ("BVone", "BVtwo"):
            info = dict(self.video(name, author=42), duration=100)
            ingest_watch_event(name, info, user_id=1)
            ingest_watch_event(name, info, user_id=other)
            store.update_watch_ping(name, 10, 1, completed=True, user_id=other)
            store.update_watch_ping(name, 99, 1, user_id=1)
        self.assertTrue(all(not row["completed_at"]
                            for row in store.fetch_ranker_snapshot(user_id=1)["daily_watches"]))
        self.assertFalse(store.fetch_ranker_snapshot(user_id=other)["daily_watches"])
        self.assertEqual(store.get_regular_creator_accounts(), {42: [1]})

        store.update_watch_ping("BVtwo", 98, 1, completed=True, user_id=1)
        self.assertEqual([row["bvid"] for row in store.fetch_ranker_snapshot(user_id=1)["daily_watches"]
                          if row["completed_at"]], ["BVtwo"])
        self.assertFalse(store.fetch_ranker_snapshot(user_id=other)["daily_watches"])

    def test_watch_weights_and_legacy_backfill(self):
        other = self.create_other_account()
        info = dict(self.video("BVwatch"), duration=100)
        for uid in (1, other):
            ingest_watch_event("BVwatch", info, user_id=uid)
            self.assertFalse(store.fetch_ranker_snapshot(user_id=uid)["watches"])
        for dwell, progress, expected in ((20, 1, 0), (50, .5, 0), (60, .6, .2), (75, .75, .5), (95, .95, .9)):
            self.assertAlmostEqual(store.update_watch_ping("BVwatch", dwell, progress), expected)
        self.assertEqual(store.update_watch_ping("BVwatch", 100, 1, user_id=other), 1)

        conn = db._get_conn()
        conn.execute("UPDATE watch_events SET dwell_sec = 20, signal_weight = 1.5 WHERE user_id = ?", (other,))
        conn.execute("PRAGMA user_version = 0")
        conn.commit()
        db._migrate_watch_weights_locked(conn)
        evidence = store.fetch_ranker_snapshot()["daily_watches"]
        self.assertEqual(len(evidence), 1)
        self.assertGreater(evidence[0]["completed_at"], 0)
        self.assertAlmostEqual(evidence[0]["signal_weight"], .9)
        self.assertFalse(store.fetch_ranker_snapshot(user_id=other)["watches"])
        self.assertFalse(store.fetch_ranker_snapshot(user_id=other)["daily_watches"])
        db._migrate_watch_weights_locked(conn)
        self.assertEqual(store.fetch_ranker_snapshot()["daily_watches"], evidence)

    def test_long_viewing_earns_weight_and_backfills_version_one(self):
        info = dict(self.video("BVlong"), duration=3600)
        ingest_watch_event("BVlong", info)
        for seconds, expected in ((300, 0), (600, 0.25), (900, 0.5), (1200, 0.625), (1500, 0.75)):
            self.assertAlmostEqual(store.update_watch_ping("BVlong", seconds, seconds / 3600), expected)
        self.assertAlmostEqual(db.watch_interest_weight(0.95, 3420), 0.9)
        self.assertEqual(db.watch_interest_weight(0.6, 1800), 0.75)

        conn = db._get_conn()
        conn.execute("UPDATE watch_events SET signal_weight = 0")
        conn.execute("DELETE FROM watch_interest_days")
        conn.execute("PRAGMA user_version = 1")
        conn.commit()
        db._migrate_watch_weights_locked(conn)
        snapshot = store.fetch_ranker_snapshot()
        self.assertEqual(snapshot["watches"][0]["signal_weight"], 0.75)
        self.assertEqual(snapshot["daily_watches"][0]["signal_weight"], 0.75)
        self.assertEqual(snapshot["daily_watches"][0]["completed_at"], 0)

    def test_legacy_personal_candidates_are_excluded_after_migration(self):
        with closing(sqlite3.connect(db._DB_PATH)) as conn, conn:
            conn.execute(db._CANDIDATE_POOL_SCHEMA.replace("user_id       INTEGER NOT NULL,", "").replace(
                "PRIMARY KEY (user_id, bvid)", "PRIMARY KEY (bvid)",
            ))
            conn.executemany(
                "INSERT INTO candidate_pool (bvid, source_bucket, seed_bvid, fetched_at, expires_at) VALUES (?, ?, ?, ?, ?)",
                [(bvid, source, seed, self.now, self.now + 60) for bvid, source, seed in (
                    ("BVpublic", "popular", ""), ("BVrelated", "related", "BVseed"),
                    ("BVcreator", "creator_update", ""),
                )],
            )
        other = self.create_other_account()
        for name in ("BVpublic", "BVrelated", "BVcreator"):
            db._upsert_video_locked(db._get_conn(), self.video(name), self.now)
        db._get_conn().commit()
        self.assertEqual(self.sources(1), {"BVpublic": "popular"})
        self.assertEqual(self.sources(other), {"BVpublic": "popular"})
