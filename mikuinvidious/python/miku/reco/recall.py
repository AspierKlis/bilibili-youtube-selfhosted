# Copyright (c) 2023-2026 MikuInvidious Team
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Anonymous fresh candidate recall (popular + WBI ranking + regular creators)."""

from __future__ import annotations

import asyncio
import random
import re
import sys
import time
from typing import Any

from miku.api import homepage, search, user, video as api_video
from miku.api.client import Api
from miku.api.credential import Credential
from miku.api.exceptions import is_risk_error

from .db import CANDIDATE_TTL_SEC, CREATOR_FRESH_SEC
from .embedder import OLLAMA_EMBED_MODEL, embed_texts
from .store import (
    MIN_VIEWS_FLOOR,
    cleanup_expired,
    get_reco_stats,
    get_regular_creator_accounts,
    get_source_state,
    get_stable_l3_partition_gaps,
    get_unembedded_videos,
    get_videos_missing_tags,
    mark_source_error,
    mark_source_ok,
    record_watch_open,
    save_embeddings,
    save_video_tags,
    upsert_candidates_batch,
)
from .taxonomy import _TID_TO_DOMAIN

_fetch_sem = asyncio.Semaphore(1)
_wake_event: asyncio.Event | None = None
_worker_task: asyncio.Task | None = None
_last_replenish_at = 0.0
_global_risk_until = 0.0
_pop_cursor = 1
_creator_cursor = 0
_zone_cursor = 0
_ZONE_BATCH_SIZE = 8


def _log(msg: str) -> None:
    print(f"[Reco] {msg}", file=sys.stderr, flush=True)


def wake_worker() -> None:
    """Signal the background worker to replenish fresh videos."""
    if _wake_event is not None:
        _wake_event.set()


def ingest_watch_event(
    bvid: str,
    vinfo: dict[str, Any] | None,
    vtags: list[dict[str, Any]] | None = None,
    vrelated: list[dict[str, Any]] | None = None,
    *,
    user_id: int = 1,
) -> None:
    """Record the opened video and collect its related videos for homepage ranking."""
    if not bvid or not isinstance(vinfo, dict):
        return
    record_watch_open(bvid, vinfo, vtags, user_id=user_id)
    if vrelated:
        upsert_candidates_batch(
            vrelated,
            source_bucket="related",
            user_id=user_id,
            ttl_sec=CANDIDATE_TTL_SEC,
            seed_bvid=bvid,
            seed_title=vinfo.get("title") or "",
            min_views=0,
        )


async def _safe_fetch_source(
    source_key: str,
    cooldown_sec: int,
    coro_fn,
    *,
    force: bool = False,
) -> tuple[bool, Any]:
    global _global_risk_until
    now = int(time.time())
    if time.monotonic() < _global_risk_until:
        return False, None
    state = await asyncio.to_thread(get_source_state, source_key)
    if not force:
        if now < state["circuit_open_until"] or now < state["next_allowed_at"]:
            return False, None
    async with _fetch_sem:
        if time.monotonic() < _global_risk_until:
            return False, None
        try:
            async with asyncio.timeout(8.0):
                res = await coro_fn()
            await asyncio.to_thread(mark_source_ok, source_key, cooldown_sec)
            return True, res
        except Exception as exc:
            risk = is_risk_error(exc)
            await asyncio.to_thread(mark_source_error, source_key, is_risk=risk)
            if risk:
                _log(f"Risk signal on {source_key}: {exc}")
                _global_risk_until = time.monotonic() + 300.0
            else:
                _log(f"Fetch error on {source_key}: {exc}")
            return False, None


async def _fetch_wbi_overall_ranking() -> dict[str, Any]:
    return await Api(
        url="https://api.bilibili.com/x/web-interface/ranking/v2",
        method="GET",
        verify=False,
        wbi=True,
        params={"rid": 0, "type": "all"},
        credential=Credential(),
    ).result


async def _fetch_zone_new(rid: int) -> dict[str, Any]:
    return await Api(
        url="https://api.bilibili.com/x/web-interface/newlist",
        method="GET",
        verify=False,
        send_cookies=False,
        params={"rid": rid, "pn": 1, "ps": 50, "type": 0},
        credential=Credential(),
    ).result


async def replenish_once(*, force: bool = False) -> dict[str, int]:
    """Run one gentle replenishment cycle from verified fresh Bilibili endpoints."""
    global _last_replenish_at, _pop_cursor, _zone_cursor
    now_mono = time.monotonic()
    if not force and (now_mono - _last_replenish_at) < 45.0:
        return {"added": 0}

    _last_replenish_at = now_mono
    added = 0

    # Rotate through every known legacy partition without sending a burst of requests.
    zone_rids = sorted(_TID_TO_DOMAIN)
    zone_batch = zone_rids[_zone_cursor : _zone_cursor + _ZONE_BATCH_SIZE]
    if len(zone_batch) < _ZONE_BATCH_SIZE:
        zone_batch += zone_rids[: _ZONE_BATCH_SIZE - len(zone_batch)]
    _zone_cursor = (_zone_cursor + len(zone_batch)) % len(zone_rids)
    for rid in zone_batch:
        ok_zone, zone_data = await _safe_fetch_source(
            f"zone:new:{rid}",
            4 * 3600,
            lambda zone=rid: _fetch_zone_new(zone),
            force=force,
        )
        if ok_zone and isinstance(zone_data, dict):
            items = zone_data.get("archives") or []
            zone_added = await asyncio.to_thread(
                upsert_candidates_batch,
                items,
                source_bucket="zone_new",
                ttl_sec=CANDIDATE_TTL_SEC,
                min_views=MIN_VIEWS_FLOOR,
            )
            added += zone_added
            _log(f"Partition rid={rid}: fetched {len(items)} videos, refreshed {zone_added} candidates")
        await asyncio.sleep(random.uniform(0.8, 1.4))

    # 1. Popular pages 1..12 (rotating 4 pages per cycle when normal, 1..6 when forced)
    if force:
        pages = [1, 2, 3, 4, 5, 6]
    else:
        pages = [((_pop_cursor - 1 + i) % 12) + 1 for i in range(4)]
        _pop_cursor = ((_pop_cursor + 3) % 12) + 1

    for pn in pages:
        ok, data = await _safe_fetch_source(
            f"pop:p{pn}",
            900,
            lambda p=pn: homepage.get_popular_videos(pn=p, ps=50),
            force=force,
        )
        if ok and isinstance(data, dict):
            items = data.get("list") or []
            added += await asyncio.to_thread(
                upsert_candidates_batch,
                items,
                source_bucket="popular",
                ttl_sec=CANDIDATE_TTL_SEC,
                min_views=MIN_VIEWS_FLOOR,
            )
            await asyncio.sleep(random.uniform(0.8, 1.6))

    # 2. WBI overall ranking (rid=0)
    ok, data = await _safe_fetch_source(
        "rank:wbi:0",
        3600,
        _fetch_wbi_overall_ranking,
        force=force,
    )
    if ok and isinstance(data, dict):
        items = data.get("list") or []
        added += await asyncio.to_thread(
            upsert_candidates_batch,
            items,
            source_bucket="ranking",
            ttl_sec=CANDIDATE_TTL_SEC,
            min_views=MIN_VIEWS_FLOOR,
        )
        await asyncio.sleep(random.uniform(0.8, 1.5))

    # 3. Latest weekly series (filtered by view count)
    ok_list, list_data = await _safe_fetch_source(
        "weekly:list",
        6 * 3600,
        homepage.get_weekly_series_list,
        force=force,
    )
    if ok_list and isinstance(list_data, dict):
        series = list_data.get("list") or []
        if series and isinstance(series[0], dict) and series[0].get("number"):
            num = int(series[0]["number"])
            ok_w, w_data = await _safe_fetch_source(
                f"weekly:{num}",
                6 * 3600,
                lambda n=num: homepage.get_weekly_series(n),
                force=force,
            )
            if ok_w and isinstance(w_data, dict):
                added += await asyncio.to_thread(
                    upsert_candidates_batch,
                    w_data.get("list") or [],
                    source_bucket="weekly",
                    ttl_sec=CANDIDATE_TTL_SEC,
                    min_views=MIN_VIEWS_FLOOR,
                )

    added += await _replenish_stable_partitions(force=force)

    await asyncio.to_thread(cleanup_expired)
    if added:
        _log(f"Cycle complete: +{added} fresh candidates")
    return {"added": added}


_HTML_TAG_RE = re.compile(r"<[^>]+>")


async def _replenish_stable_partitions(*, force: bool = False) -> int:
    """Actively replenish high-view candidates for stable (>=3 UP) L3 partitions running low."""
    gaps = await asyncio.to_thread(get_stable_l3_partition_gaps, 40, 3)
    if not gaps:
        return 0
    added = 0
    seen_labels: set[str] = set()
    for gap in gaps:
        l3_label = (gap.get("l3_label") or "").strip()
        if not l3_label or l3_label in seen_labels:
            continue
        seen_labels.add(l3_label)
        if len(seen_labels) > 2:
            break
        ok, res = await _safe_fetch_source(
            f"l3search:{l3_label}",
            6 * 3600,
            lambda kw=l3_label: search.search_by_type(
                kw,
                search_type=search.SearchObjectType.VIDEO,
                order_type=search.OrderVideo.CLICK,
                page=1,
                page_size=30,
            ),
            force=force,
        )
        if not ok or not isinstance(res, dict):
            continue
        raw_items = res.get("result") or []
        norm_items = []
        for it in raw_items:
            if not isinstance(it, dict) or not it.get("bvid"):
                continue
            title = _HTML_TAG_RE.sub("", str(it.get("title") or "")).strip()
            pic = str(it.get("pic") or "")
            if pic.startswith("//"):
                pic = "https:" + pic
            norm_items.append(
                {
                    "bvid": it["bvid"],
                    "title": title,
                    "pic": pic,
                    "duration": it.get("duration") or 0,
                    "author_id": it.get("mid") or 0,
                    "author_name": it.get("author") or "",
                    "tname": it.get("typename") or l3_label,
                    "views": it.get("play") or 0,
                    "danmaku": it.get("video_review") or it.get("danmaku") or 0,
                    "pubdate": it.get("pubdate") or 0,
                    "tags": [t.strip() for t in str(it.get("tag") or "").split(",") if t.strip()],
                }
            )
        if norm_items:
            added += await asyncio.to_thread(
                upsert_candidates_batch,
                norm_items,
                source_bucket="popular",
                ttl_sec=CANDIDATE_TTL_SEC,
                min_views=MIN_VIEWS_FLOOR,
            )
        await asyncio.sleep(random.uniform(1.0, 1.8))
    return added


async def _replenish_creators() -> int:
    global _creator_cursor
    creator_accounts = await asyncio.to_thread(get_regular_creator_accounts)
    mids = list(creator_accounts)
    if not mids:
        return 0

    batch_size = min(4, len(mids))
    batch = [mids[(_creator_cursor + offset) % len(mids)] for offset in range(batch_size)]
    _creator_cursor = (_creator_cursor + batch_size) % len(mids)
    added = 0
    for mid in batch:
        ok, data = await _safe_fetch_source(
            f"creator:{mid}", 300, lambda m=mid: user.User(m).get_videos(pn=1, ps=30),
        )
        if not ok or not isinstance(data, dict):
            continue
        uploads = ((data.get("list") or {}).get("vlist")) or []
        items = [
            dict(upload, author_id=mid, duration=upload.get("duration") or upload.get("length") or 0,
                 tid=upload.get("typeid") or 0, views=upload.get("play") or 0,
                 pubdate=upload.get("created") or 0)
            for upload in uploads if isinstance(upload, dict) and upload.get("bvid")
        ]
        for uid in creator_accounts[mid]:
            added += await asyncio.to_thread(
                upsert_candidates_batch, items, source_bucket="creator_update", user_id=uid,
                ttl_sec=CREATOR_FRESH_SEC, max_age_sec=CREATOR_FRESH_SEC, min_views=0,
            )
        await asyncio.sleep(random.uniform(1.0, 1.8))
    return added


async def _creator_loop() -> None:
    await asyncio.sleep(1.0)
    while True:
        try:
            added = await _replenish_creators()
            if added:
                _log(f"Creator refresh: +{added} candidates")
        except Exception as exc:
            _log(f"Creator refresh failed: {exc}")
        await asyncio.sleep(120.0)


async def _background_loop() -> None:
    global _wake_event
    _wake_event = asyncio.Event()
    await asyncio.sleep(3.0)
    try:
        stats = await asyncio.to_thread(get_reco_stats)
        if stats["pool_count"] < 150 or stats.get("v2_tagged_pool_count", 0) < 100:
            await replenish_once(force=True)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        _log(f"Initial warm-up failed: {exc}")

    while True:
        try:
            try:
                await asyncio.wait_for(_wake_event.wait(), timeout=900.0)
                _wake_event.clear()
                stats = await asyncio.to_thread(get_reco_stats)
                if stats["pool_count"] < 150:
                    await replenish_once(force=False)
            except TimeoutError:
                await replenish_once(force=False)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            _log(f"Background loop error: {exc}")
            await asyncio.sleep(30.0)


_tag_tried: set[str] = set()


async def _backfill_tags_batch(limit: int = 12) -> int:
    bvids = await asyncio.to_thread(get_videos_missing_tags, limit, _tag_tried)
    if not bvids:
        return 0
    import json as _json
    updates: list[tuple[str, str]] = []
    for bv in bvids:
        if len(_tag_tried) > 5000:
            _tag_tried.clear()
        _tag_tried.add(bv)
        try:
            raw_tags = await api_video.Video(bv).get_tags()
            tags = [
                str(t.get("tag_name") or "").strip()
                for t in (raw_tags or [])
                if isinstance(t, dict) and str(t.get("tag_name") or "").strip()
            ]
            if tags:
                updates.append((bv, _json.dumps(tags[:10], ensure_ascii=False)))
        except Exception:
            pass
        await asyncio.sleep(0.2)
    if updates:
        await asyncio.to_thread(save_video_tags, updates)
    return len(updates)


async def _embed_loop() -> None:
    await asyncio.sleep(2.0)
    while True:
        try:
            tagged = await _backfill_tags_batch(6)
            rows = await asyncio.to_thread(get_unembedded_videos, 32)
            if rows:
                vectors = await embed_texts([message for _, message in rows])
                updates = [(bvid, vector) for (bvid, _), vector in zip(rows, vectors, strict=True) if vector]
                if updates:
                    await asyncio.to_thread(save_embeddings, updates, OLLAMA_EMBED_MODEL)
                    await asyncio.sleep(15.0 if tagged else 2.0)
                    continue
            if tagged:
                await asyncio.sleep(15.0)
                continue
            await asyncio.sleep(60.0)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            _log(f"Embed loop error: {exc}")
            await asyncio.sleep(30.0)


async def _run_background_workers() -> None:
    async with asyncio.TaskGroup() as group:
        group.create_task(_creator_loop(), name="reco-creator-worker")
        group.create_task(_background_loop(), name="reco-public-worker")
        group.create_task(_embed_loop(), name="reco-embed-worker")


def start_background_worker() -> None:
    global _worker_task
    if _worker_task is not None and not _worker_task.done():
        return
    _worker_task = asyncio.create_task(_run_background_workers(), name="reco-background-worker")


async def stop_background_worker() -> None:
    global _worker_task
    if _worker_task is None:
        return
    _worker_task.cancel()
    try:
        await _worker_task
    except asyncio.CancelledError:
        pass
    _worker_task = None
