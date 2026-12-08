import importlib
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from miku.app import app
from miku.reco import db, home_feed, service, store
from miku.reco.ranker import get_home_recommendations

home = importlib.import_module("miku.views.home")
VIDEO = "BVfeedFixture"
TOKEN = "fixture-token"


class TestHomeFeed(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.enterContext(patch.object(db, "_DB_PATH", Path(self.temp.name) / "recsys.db"))
        self.enterContext(patch.object(db, "_conn", None))
        self.enterContext(patch.object(service, "train_ready_events", return_value=None))
        self.enterContext(patch.object(home, "get_account_cred", return_value=None))
        self.enterContext(patch("miku.core.keyword_filter.get_keywords", return_value=[]))
        self.enterContext(patch.object(home_feed, "filter_videos", side_effect=lambda cards, **kwargs: cards))
        self.enterContext(patch.dict(app.config, {"TESTING": True, "SECRET_KEY": TOKEN}))
        self.addCleanup(self.close_connection)

        self.generation_count = 0
        self.generation_lock = threading.Lock()

        def generate(limit, *, user_id, persist_slate, previous_head):
            with self.generation_lock:
                self.generation_count += 1
                batch = self.generation_count
            cards = [{"bvid": f"BVfixture{user_id}{batch}", "author_id": 3, "tname": "动漫"}]
            delivered = db._get_conn().execute(
                "SELECT 1 FROM home_feed_delivered WHERE user_id = ? AND bvid = ?", (user_id, VIDEO)
            ).fetchone()
            if not delivered:
                cards.insert(0, {"bvid": VIDEO, "author_id": 2, "tname": "日常"})
            persist_slate(
                user_id=user_id,
                slate_id=f"test-slate-{batch}",
                shared_features={},
                candidates_features=[{} for card in cards],
                selected_records=[
                    {"bvid": card["bvid"], "domain": "other", "tname": card["tname"],
                     "slate_idx": index, "features": {}, "chosen_prob": 1.0, "slate_pos": index}
                    for index, card in enumerate(cards)
                ],
            )
            return cards, {}

        async def render(template, **context):
            return json.dumps({
                "videos": context["videos"], "revision": context.get("feed_revision"),
                "message": context.get("message"),
            })

        self.enterContext(patch.object(home_feed, "get_home_recommendations", side_effect=generate))
        self.enterContext(patch.object(home, "render_template_with_theme", side_effect=render))
        self.clients = {}
        for uid in (1, 4):
            client = app.test_client()
            async with client.session_transaction() as session:
                session.update(user_id=uid, site_authed=True, csrf_token=TOKEN)
            self.clients[uid] = client

    def close_connection(self):
        if db._conn is not None and db._DB_PATH.parent == Path(self.temp.name):
            db._conn.close()
            db._conn = None

    async def homepage(self, uid=1):
        response = await self.clients[uid].get("/")
        self.assertEqual(response.status_code, 200)
        return json.loads(await response.get_data())

    async def change(self, action, revision, id_tail, uid=1):
        return await self.clients[uid].post(
            "/api/recsys/home-feed", headers={"X-CSRF-Token": TOKEN},
            json={"action": action, "revision": revision, "operation_id": f"{id_tail:032x}"},
        )

    async def feedback(self, **payload):
        return await self.clients[1].post(
            "/api/recsys/feedback", headers={"X-CSRF-Token": TOKEN}, json=payload,
        )

    async def test_popular_page_filters_keywords_for_current_account(self):
        store.set_pref("blocked_keywords", '["blocked-fixture"]', user_id=1)
        payload = {"list": [
            {"bvid": "BVpopular1", "title": "热门视频"},
            {"bvid": "BVpopular2", "title": "blocked-fixture"},
        ]}
        with (
            patch.object(home, "cache_minutes", return_value=1),
            patch.object(home, "cache_get", new=AsyncMock(return_value={"payload": payload})),
        ):
            for uid, expected in ((1, ["BVpopular1"]), (4, ["BVpopular1", "BVpopular2"])):
                response = await self.clients[uid].get("/?tab=popular")
                self.assertEqual(response.status_code, 200)
                cards = json.loads(await response.get_data())["videos"]
                self.assertEqual([card["bvid"] for card in cards], expected)

    async def test_commit_failure_retries_and_records_one_batch(self):
        initial = await self.homepage()
        version = initial["revision"]
        expected_bands = db._get_conn().execute("SELECT COUNT(*) FROM bandit_slates").fetchone()[0]
        original = home_feed.write_bandit_slate

        def fail_after_log(*args, **kwargs):
            original(*args, **kwargs)
            raise RuntimeError("fixture failure")

        with patch.object(home_feed, "write_bandit_slate", side_effect=fail_after_log):
            with self.assertRaisesRegex(RuntimeError, "fixture failure"):
                home_feed.change_home_feed(1, "refresh", f"{5:032x}", version)
        self.assertEqual((await self.homepage())["revision"], version)
        self.assertEqual(db._get_conn().execute("SELECT COUNT(*) FROM bandit_slates").fetchone()[0], expected_bands)
        self.assertEqual((await self.change("refresh", version, 5)).status_code, 200)

    async def test_reducing_a_topic_hides_the_trigger_card_until_feedback_is_undone(self):
        before = await self.homepage()
        video = before["videos"][0]
        response = await self.feedback(
            action="reduce", target_type="tname", target_key=video["tname"],
            bvid=VIDEO, event_id=video["reco_event_id"],
        )
        self.assertEqual(response.status_code, 200)
        feedback_id = (await response.get_json())["id"]
        self.assertEqual((await self.homepage())["videos"], before["videos"][1:])
        await self.feedback(action="undo", id=feedback_id)
        self.assertEqual((await self.homepage())["videos"], before["videos"])
        row = db._get_conn().execute(
            "SELECT feedback_action FROM bandit_events WHERE event_id = ?", (video["reco_event_id"],),
        ).fetchone()
        self.assertEqual(row[0], "")

    async def test_same_request_records_one_batch_and_legacy_urls_are_read_only(self):
        previous = await self.homepage()
        response = await self.clients[1].get("/?tab=rcmd&refresh=1")
        self.assertEqual(response.status_code, 302)
        self.assertEqual((await self.homepage())["revision"], previous["revision"])
        first = await self.change("refresh", previous["revision"], 1)
        duplicate = await self.change("refresh", previous["revision"], 1)
        self.assertEqual(await first.get_json(), await duplicate.get_json())
        stale = await self.change("refresh", previous["revision"], 2)
        self.assertTrue((await stale.get_json())["stale"])
        conflict = await self.change("restore", previous["revision"], 1)
        self.assertEqual(conflict.status_code, 409)
        self.assertEqual(self.generation_count, 2)
        self.assertEqual(db._get_conn().execute("SELECT COUNT(*) FROM bandit_slates").fetchone()[0], 2)
        self.assertEqual((await self.homepage())["revision"], previous["revision"] + 1)

    async def test_feedback_filters_reloaded_and_restored_batch_for_the_owner(self):
        before = await self.homepage()
        other = await self.homepage(4)
        video = before["videos"][0]
        self.assertGreater(video["reco_event_id"], 0)
        result = await self.feedback(
            action="dislike", target_type="video", target_key=VIDEO, event_id=video["reco_event_id"])
        self.assertEqual(result.status_code, 200)
        self.assertNotIn(VIDEO, {c["bvid"] for c in (await self.homepage())["videos"]})
        self.assertEqual(other, await self.homepage(4))
        refresh = await self.change("refresh", before["revision"], 1)
        restore = await self.change("restore", (await refresh.get_json())["revision"], 2)
        self.assertEqual(restore.status_code, 200)
        restored = await self.homepage()
        self.assertEqual(restored["videos"], before["videos"][1:])
        self.assertEqual(other, await self.homepage(4))
        await self.feedback(action="undo", id=(await result.get_json())["id"])
        self.assertEqual((await self.homepage())["videos"], before["videos"])

    async def test_focus_preferences_invalidate_only_current_account(self):
        before = await self.homepage()
        second = await self.homepage(4)
        response = await self.clients[4].post(
            "/api/recsys/pref", headers={"X-CSRF-Token": TOKEN},
            json={"topic_focus": "personal"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(store.get_pref("topic_focus", user_id=4), "personal")
        self.assertEqual(store.get_pref("topic_focus", user_id=1), "")
        self.assertEqual(await self.homepage(), before)
        updated = await self.homepage(4)
        self.assertGreater(updated["revision"], second["revision"])
        self.assertEqual([card["tname"] for card in updated["videos"]], ["动漫"])
        self.assertTrue({c["bvid"] for c in updated["videos"]}.isdisjoint(
            {c["bvid"] for c in second["videos"]}
        ))

    async def test_delivered_ids_survive_many_batches_and_reopening_database(self):
        first = await self.homepage()
        self.assertIn(VIDEO, {card["bvid"] for card in first["videos"]})
        other = await self.homepage(4)
        self.assertIn(VIDEO, {card["bvid"] for card in other["videos"]})
        seen = {card["bvid"] for card in first["videos"]}
        current = first
        for index in range(1, 5):
            response = await self.change("refresh", current["revision"], index)
            self.assertEqual(response.status_code, 200)
            current = await self.homepage()
            fresh = {card["bvid"] for card in current["videos"]}
            self.assertFalse(seen & fresh)
            seen.update(fresh)
        self.close_connection()
        self.assertEqual(await self.homepage(), current)
        self.assertEqual(await self.homepage(4), other)
        snapshot = store.fetch_ranker_snapshot(user_id=1)
        self.assertEqual(snapshot["delivered_bvids"], seen)
        self.assertIn(VIDEO, snapshot["delivered_bvids"])

    async def test_inventory_exhaustion_never_recycles_and_retains_previous_batch(self):
        first = await self.homepage()
        with patch.object(home_feed, "get_home_recommendations", return_value=([], {})):
            revision = first["revision"]
            for request_id in (18, 19, 20):
                response = await self.change("refresh", revision, request_id)
                revision = (await response.get_json())["revision"]
                empty = await self.homepage()
                self.assertEqual(empty["videos"], [])
                self.assertIn("暂无", empty["message"])
            restored = await self.change("restore", revision, 21)
            self.assertEqual(restored.status_code, 200)
        self.assertEqual((await self.homepage())["videos"], first["videos"])

    async def test_focused_feed_can_resume_when_new_eligible_stock_arrives(self):
        uid = 4
        store.set_pref("topic_focus", "personal", user_id=uid)
        now = int(time.time())

        def add_stock(bvid):
            conn = db._get_conn()
            with conn:
                conn.execute(
                    """
                    INSERT INTO videos
                        (bvid, title, author_id, tname, pubdate, views, updated_at)
                    VALUES (?, ?, 22, '沙盒类', ?, 8000, ?)
                    """,
                    (bvid, f"我的世界 生存 {bvid}", now - 600, now),
                )
                conn.execute(
                    """
                    INSERT INTO candidate_pool (user_id, bvid, source_bucket, fetched_at, expires_at)
                    VALUES (0, ?, 'popular', ?, ?)
                    """,
                    (bvid, now, now + 3600),
                )

        with (
            patch.object(home_feed, "get_home_recommendations", get_home_recommendations),
            patch("miku.reco.ranker.filter_videos", side_effect=lambda cards, **kwargs: cards),
        ):
            add_stock("BVfirstStock")
            first = await self.homepage(uid)
            self.assertEqual([c["bvid"] for c in first["videos"]], ["BVfirstStock"])
            response = await self.change("refresh", first["revision"], 25, uid)
            self.assertEqual(response.status_code, 200)
            empty = await self.homepage(uid)
            self.assertEqual(empty["videos"], [])
            add_stock("BVsecondStock")
            response = await self.change("refresh", empty["revision"], 26, uid)
            self.assertEqual(response.status_code, 200)
            restarted = await self.homepage(uid)
            self.assertEqual([c["bvid"] for c in restarted["videos"]], ["BVsecondStock"])
