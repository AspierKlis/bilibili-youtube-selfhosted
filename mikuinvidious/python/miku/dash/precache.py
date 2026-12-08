# Copyright (c) 2023-2026 MikuInvidious Team
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
import os
import time
from urllib.parse import urlparse

import orjson

from miku.dash.common import (
    DASH_ATTEMPT_TIMEOUT,
    _build_dash_cdn_headers,
    _is_safe_dash_url_async,
    _is_valid_vid,
    _note_mirror_bad,
    _order_urls_by_health,
    _parse_content_range_full,
)
from miku.dash.fetch import _load_dash_data, _lookup_track, _normalize_track_urls
from miku.state import Network

DASH_CACHE_DIR = os.environ.get("DASH_CACHE_DIR", "/app/data/dash_cache")
DASH_CACHE_MAX_BYTES = int(os.environ.get("DASH_CACHE_MAX_BYTES", str(4 * 1024 * 1024 * 1024)))
DASH_PRECACHE_MAX_BYTES_PER_TRACK = int(
    os.environ.get("DASH_PRECACHE_MAX_BYTES_PER_TRACK", str(64 * 1024 * 1024))
)
# Hard ceiling on how far one track may be walked, whatever the meta says.
# The meta can claim a 12GB track when the CDN never reported a total (see
# _next_uncached_range with total=None); without this the worker races past
# EOF forever, holds a semaphore slot and hammers the CDN.
DASH_PRECACHE_MAX_TRACK_BYTES = int(
    os.environ.get("DASH_PRECACHE_MAX_TRACK_BYTES", str(2 * 1024 * 1024 * 1024))
)
PRECACHE_CHUNK_BYTES = 2 * 1024 * 1024
PRECACHE_MAX_CONCURRENT_TRACKS = 2
# Precache must never compete with the fragment the user is watching. The
# proxy stamps note_playback() on every fragment request; the worker parks
# while that stamp is fresh and gives the slot back if playback is busy.
PLAYBACK_QUIET_WINDOW = 8.0
PLAYBACK_YIELD_MAX = 20.0
_last_playback_at = 0.0

_meta_lock = asyncio.Lock()
_meta_cache: dict[str, dict] = {}
_active_tasks: dict[str, asyncio.Task] = {}
_video_tasks: dict[tuple[str, int], dict[str, tuple[int, int]]] = {}
_precache_sem = asyncio.Semaphore(PRECACHE_MAX_CONCURRENT_TRACKS)


def note_playback() -> None:
    """Stamp "the user is watching right now" for the precache worker."""
    global _last_playback_at
    _last_playback_at = time.monotonic()


def _playback_active() -> bool:
    return (time.monotonic() - _last_playback_at) < PLAYBACK_QUIET_WINDOW


async def _yield_to_playback() -> bool:
    """Wait while playback is active. False means give the slot back."""
    waited = 0.0
    while _playback_active():
        if waited >= PLAYBACK_YIELD_MAX:
            return False
        await asyncio.sleep(0.5)
        waited += 0.5
    return True


def _track_key(vid: str, idx: int, media_type: str, qn: int, cid: int) -> str:
    return f"{vid}_{idx}_{media_type}_{qn}_{cid}"


def _bin_path(key: str) -> str:
    return os.path.join(DASH_CACHE_DIR, f"{key}.bin")


def _meta_path(key: str) -> str:
    return os.path.join(DASH_CACHE_DIR, f"{key}.json")


def _merge_ranges(ranges: list[list[int]]) -> list[list[int]]:
    if not ranges:
        return []
    ordered = sorted((int(r[0]), int(r[1])) for r in ranges if len(r) == 2 and r[1] >= r[0])
    merged: list[list[int]] = []
    for s, e in ordered:
        if not merged or s > merged[-1][1] + 1:
            merged.append([s, e])
        elif e > merged[-1][1]:
            merged[-1][1] = e
    return merged


def _ranges_cover(ranges: list[list[int]], start: int, end: int) -> bool:
    for s, e in ranges:
        if s <= start and e >= end:
            return True
        if s > start:
            break
    return False


def _next_uncached_range(
    ranges: list[list[int]], cursor: int, total: int | None, chunk_size: int
) -> tuple[int, int] | None:
    pos = cursor
    for s, e in ranges:
        if e < pos:
            continue
        if s <= pos <= e:
            pos = e + 1
        elif s > pos:
            end = min(s - 1, pos + chunk_size - 1)
            if total is not None:
                end = min(end, total - 1)
            return (pos, end) if end >= pos else None
    if total is not None and pos >= total:
        return None
    end = pos + chunk_size - 1
    if total is not None:
        end = min(end, total - 1)
    return (pos, end) if end >= pos else None


def _load_meta_sync(key: str) -> dict:
    mp = _meta_path(key)
    bp = _bin_path(key)
    if not os.path.exists(mp) or not os.path.exists(bp):
        return {"total": None, "ranges": [], "updated_at": time.time()}
    try:
        with open(mp, "rb") as f:
            data = orjson.loads(f.read())
        if isinstance(data, dict):
            return {
                "total": data.get("total"),
                "ranges": _merge_ranges(data.get("ranges") or []),
                "updated_at": float(data.get("updated_at") or time.time()),
            }
    except Exception:
        pass
    return {"total": None, "ranges": [], "updated_at": time.time()}


def _save_meta_sync(key: str, meta: dict) -> None:
    os.makedirs(DASH_CACHE_DIR, exist_ok=True)
    mp = _meta_path(key)
    tmp = mp + ".tmp"
    with open(tmp, "wb") as f:
        f.write(orjson.dumps(meta))
    os.replace(tmp, mp)


def _pwrite_sync(key: str, offset: int, data: bytes) -> None:
    os.makedirs(DASH_CACHE_DIR, exist_ok=True)
    bp = _bin_path(key)
    fd = os.open(bp, os.O_CREAT | os.O_RDWR, 0o644)
    try:
        os.pwrite(fd, data, offset)
    finally:
        os.close(fd)


def _pread_sync(key: str, offset: int, length: int) -> bytes:
    bp = _bin_path(key)
    fd = os.open(bp, os.O_RDONLY)
    try:
        out = bytearray()
        while len(out) < length:
            chunk = os.pread(fd, length - len(out), offset + len(out))
            if not chunk:
                break
            out.extend(chunk)
        return bytes(out)
    finally:
        os.close(fd)


def _evict_if_needed_sync() -> None:
    if not os.path.isdir(DASH_CACHE_DIR):
        return
    entries = []
    total_bytes = 0
    try:
        for name in os.listdir(DASH_CACHE_DIR):
            if not name.endswith(".bin"):
                continue
            p = os.path.join(DASH_CACHE_DIR, name)
            try:
                st = os.stat(p)
                sz = st.st_blocks * 512 if st.st_blocks else st.st_size
                entries.append((st.st_mtime, p, sz))
                total_bytes += sz
            except OSError:
                continue
    except OSError:
        return
    if total_bytes <= DASH_CACHE_MAX_BYTES:
        return
    target = int(DASH_CACHE_MAX_BYTES * 0.8)
    entries.sort(key=lambda x: x[0])
    for _mtime, p, sz in entries:
        if total_bytes <= target:
            break
        key = os.path.basename(p)[:-4]
        if key in _active_tasks:
            continue
        try:
            os.remove(p)
            total_bytes -= sz
        except OSError:
            pass
        for ext in (".json", ".json.tmp"):
            try:
                os.remove(os.path.join(DASH_CACHE_DIR, key + ext))
            except OSError:
                pass
        _meta_cache.pop(key, None)


async def _get_meta(key: str) -> dict:
    async with _meta_lock:
        meta = _meta_cache.get(key)
        if meta is None:
            meta = await asyncio.to_thread(_load_meta_sync, key)
            _meta_cache[key] = meta
        return meta


async def get_cached_range(
    vid: str, idx: int, media_type: str, qn: int, cid: int, start: int, end: int
) -> tuple[bytes, int] | None:
    if not _is_valid_vid(vid):
        return None
    key = _track_key(vid, idx, media_type, qn, cid)
    meta = await _get_meta(key)
    total = meta.get("total")
    if total is None or not _ranges_cover(meta.get("ranges") or [], start, end):
        return None
    length = end - start + 1
    try:
        data = await asyncio.to_thread(_pread_sync, key, start, length)
    except OSError:
        return None
    if len(data) != length:
        return None
    meta["updated_at"] = time.time()
    return data, int(total)


async def store_range(
    vid: str,
    idx: int,
    media_type: str,
    qn: int,
    cid: int,
    start: int,
    data: bytes,
    total_size: int | None,
    flush_meta: bool = True,
) -> None:
    if not data or not _is_valid_vid(vid):
        return
    key = _track_key(vid, idx, media_type, qn, cid)
    try:
        await asyncio.to_thread(_pwrite_sync, key, start, data)
    except OSError as exc:
        print(f"[DashPrecache] pwrite failed for {key}: {exc}")
        return

    end = start + len(data) - 1
    async with _meta_lock:
        meta = _meta_cache.get(key)
        if meta is None:
            meta = await asyncio.to_thread(_load_meta_sync, key)
            _meta_cache[key] = meta
        if total_size is not None and total_size > 0:
            meta["total"] = int(total_size)
        meta["ranges"] = _merge_ranges([*(meta.get("ranges") or []), [start, end]])
        meta["updated_at"] = time.time()
        snapshot = {
            "total": meta["total"],
            "ranges": [list(r) for r in meta["ranges"]],
            "updated_at": meta["updated_at"],
        }
    if flush_meta:
        try:
            await asyncio.to_thread(_save_meta_sync, key, snapshot)
        except OSError:
            pass


def _pick_default_tracks(dash_data: dict) -> tuple[tuple[int, int] | None, tuple[int, int] | None]:
    dash = (dash_data or {}).get("dash") or {}
    videos = _normalize_track_urls(dash.get("video"))
    audios = _normalize_track_urls(dash.get("audio"))
    if not audios:
        audios = _normalize_track_urls((dash.get("dolby") or {}).get("audio"))
    if not audios:
        audios = _normalize_track_urls((dash.get("flac") or {}).get("audio"))

    audio_pick = None
    if audios:
        audios_sorted = sorted(audios, key=lambda a: int(a.get("bandwidth") or 0), reverse=True)
        top_a = audios_sorted[0]
        if top_a.get("id") is not None:
            audio_pick = (int(top_a["id"]), int(top_a.get("codecid") or 0))

    video_pick = None
    valid_videos = [v for v in videos if v.get("id") is not None and isinstance(v.get("SegmentBase"), dict)]
    if valid_videos:
        avc_videos = [v for v in valid_videos if int(v.get("codecid") or 0) == 7]
        pool = avc_videos or valid_videos
        under_1080 = [v for v in pool if int(v.get("id") or 0) <= 80]
        candidates = under_1080 or pool
        candidates.sort(key=lambda v: (int(v.get("id") or 0), int(v.get("bandwidth") or 0)), reverse=True)
        top_v = candidates[0]
        video_pick = (int(top_v["id"]), int(top_v.get("codecid") or 0))

    return video_pick, audio_pick


async def _store_total(key: str, total: int) -> None:
    if total <= 0:
        return
    async with _meta_lock:
        meta = _meta_cache.get(key)
        if meta is None:
            meta = await asyncio.to_thread(_load_meta_sync, key)
            _meta_cache[key] = meta
        if meta.get("total"):
            return
        meta["total"] = int(total)
        meta["updated_at"] = time.time()
        snapshot = {
            "total": meta["total"],
            "ranges": [list(r) for r in meta.get("ranges") or []],
            "updated_at": meta["updated_at"],
        }
    try:
        await asyncio.to_thread(_save_meta_sync, key, snapshot)
    except OSError:
        pass


async def _probe_total_size(urls: list, proxy_url: str, label: str) -> int | None:
    """Ask the CDN for the track's real byte length with a bytes=0-0 range.

    Content-Range carries the total as its third field, and that is the only
    reliable size signal here: playurl does not include one, and a 206 without
    a total leaves the worker walking past EOF. Best-effort — a failed probe
    just means the worker treats a short read as EOF instead.
    """
    from miku.dash.stream import _DashUpstreamError, _fetch_dash_track, _quiet_close

    headers = await _build_dash_cdn_headers()
    headers["range"] = "bytes=0-0"
    try:
        conn, _resp_headers, _url, _cl, content_range = await _fetch_dash_track(
            urls, headers, proxy_url, f"{label} size probe", attempt_timeout=DASH_ATTEMPT_TIMEOUT
        )
    except _DashUpstreamError as exc:
        print(f"[DashPrecache] {label} size probe failed: {exc}")
        return None
    try:
        parsed = _parse_content_range_full(content_range)
        return parsed[2] if parsed else None
    finally:
        await _quiet_close(conn)


async def _precache_track_worker(
    vid: str, idx: int, media_type: str, qn: int, cid: int, start_offset: int = 0
) -> None:
    from miku.dash.stream import (
        _DashUpstreamError,
        _dash_candidate_urls,
        _fetch_dash_track,
        _quiet_close,
        _yield_dash_body,
    )

    key = _track_key(vid, idx, media_type, qn, cid)
    try:
        await asyncio.to_thread(_evict_if_needed_sync)
        dash_data = await _load_dash_data(vid, idx)
        if not dash_data:
            return
        track = _lookup_track(dash_data, media_type, qn, cid)
        if not track:
            return
        urls = _dash_candidate_urls(track)
        if not urls:
            return
        verdicts = await asyncio.gather(*(_is_safe_dash_url_async(u) for u in urls))
        urls = _order_urls_by_health([u for u, ok in zip(urls, verdicts, strict=False) if ok])
        if not urls:
            return

        proxy_url = Network.get_proxy()
        label = f"precache:{vid}:{idx} {media_type}/{qn}/{cid}"
        cursor = max(0, int(start_offset))
        cached_bytes = 0

        total = (await _get_meta(key)).get("total")
        if not total:
            probed = await _probe_total_size(urls, proxy_url, label)
            if probed:
                await _store_total(key, probed)
                total = probed

        async with _precache_sem:
            while cached_bytes < DASH_PRECACHE_MAX_BYTES_PER_TRACK:
                if not await _yield_to_playback():
                    print(f"[DashPrecache] {label} parked for playback, releasing slot")
                    return
                if total is not None and cursor >= total:
                    break
                if cursor >= DASH_PRECACHE_MAX_TRACK_BYTES:
                    print(f"[DashPrecache] {label} cursor {cursor} past hard cap, stopping")
                    break
                meta = await _get_meta(key)
                total = meta.get("total") or total
                rng = _next_uncached_range(
                    meta.get("ranges") or [], cursor, total, PRECACHE_CHUNK_BYTES
                )
                if rng is None:
                    break
                r_start, r_end = rng
                if total is not None and r_start >= total:
                    break
                cursor = r_end + 1

                headers = await _build_dash_cdn_headers()
                headers["range"] = f"bytes={r_start}-{r_end}"
                try:
                    conn, _resp_headers, used_url, _cl, content_range = await _fetch_dash_track(
                        urls,
                        headers,
                        proxy_url,
                        label,
                        attempt_timeout=DASH_ATTEMPT_TIMEOUT,
                    )
                except _DashUpstreamError as exc:
                    print(f"[DashPrecache] {label} fetch failed at {r_start}-{r_end}: {exc}")
                    break

                parsed_cr = _parse_content_range_full(content_range)
                total_size = parsed_cr[2] if parsed_cr else total
                if parsed_cr and total is None:
                    total = parsed_cr[2]

                buf = bytearray()
                try:
                    async for chunk in _yield_dash_body(conn, label, floor_watchdog=(media_type == "video")):
                        buf.extend(chunk)
                    await _quiet_close(conn)
                except asyncio.CancelledError:
                    await _quiet_close(conn)
                    raise
                except Exception as exc:
                    host = urlparse(used_url).hostname or "-"
                    _note_mirror_bad(host)
                    await _quiet_close(conn)
                    print(f"[DashPrecache] {label} body error at {r_start}: {exc}")
                    if not buf:
                        break

                if buf:
                    await store_range(
                        vid, idx, media_type, qn, cid, r_start, bytes(buf), total_size, flush_meta=True
                    )
                    cached_bytes += len(buf)
                if not buf:
                    break
                # EOF means either the real total, or an edge that answered a
                # full-window request with a short body. Checking only the
                # first is what let a track with no reported total walk for
                # gigabytes past its end.
                if total_size is not None:
                    if r_start + len(buf) >= total_size:
                        break
                elif len(buf) < (r_end - r_start + 1):
                    print(f"[DashPrecache] {label} short read at {r_start}, treating as EOF")
                    break
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        print(f"[DashPrecache] unexpected error for {key}: {exc}")
    finally:
        cur = _active_tasks.get(key)
        if cur is asyncio.current_task():
            _active_tasks.pop(key, None)


def schedule_track(
    vid: str,
    idx: int,
    media_type: str,
    qn: int,
    cid: int,
    start_offset: int = 0,
    switch_media_type: bool = True,
) -> None:
    if not _is_valid_vid(vid) or media_type not in ("video", "audio") or qn <= 0:
        return
    key = _track_key(vid, idx, media_type, qn, cid)
    if key in _active_tasks and not _active_tasks[key].done():
        return

    vkey = (vid, idx)
    if switch_media_type:
        prev = _video_tasks.get(vkey, {}).get(media_type)
        if prev and prev != (qn, cid):
            prev_key = _track_key(vid, idx, media_type, prev[0], prev[1])
            old_task = _active_tasks.pop(prev_key, None)
            if old_task and not old_task.done():
                old_task.cancel()

    _video_tasks.setdefault(vkey, {})[media_type] = (qn, cid)
    task = asyncio.create_task(
        _precache_track_worker(vid, idx, media_type, qn, cid, start_offset=start_offset)
    )
    _active_tasks[key] = task


def schedule_video(vid: str, idx: int, dash_data: dict) -> None:
    if not _is_valid_vid(vid) or not isinstance(dash_data, dict):
        return
    video_pick, audio_pick = _pick_default_tracks(dash_data)
    if audio_pick:
        schedule_track(vid, idx, "audio", audio_pick[0], audio_pick[1], start_offset=0, switch_media_type=False)
    if video_pick:
        schedule_track(vid, idx, "video", video_pick[0], video_pick[1], start_offset=0, switch_media_type=False)
