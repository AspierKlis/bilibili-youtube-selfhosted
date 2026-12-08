"""Invidious Multi-User Recommendation, Filtering & Subscription Frequency Proxy Sidecar (port 8086)."""

from __future__ import annotations

import base64
import concurrent.futures
import hashlib
import hmac
import html as _html
import http.cookies
import json
import os
import re
import secrets
import socket
import struct
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as _ET
from collections import OrderedDict
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from embedder import OLLAMA_MODEL, check_ollama_health, embed_texts
from filters import (
    add_keyword,
    clear_keywords,
    filter_comments,
    filter_videos,
    get_keywords,
    matches_blocked,
    remove_keyword,
)
from events import process_watch_ping, train_ready_events
from feedback import filter_related_items
from home_feed import change_home_feed, read_home_feed
from service import apply_feedback
from ranker import get_home_recommendations
from topic_focus import BLOCK_HOME_GAME_PREF, TOPIC_FOCUS_PREF
from store import (
    GLOBAL_USER,
    LEGACY_OWNER,
    cleanup_expired,
    clear_nas_history,
    clear_user_data,
    create_user_fav_folder,
    deal_user_fav_resource,
    delete_nas_history_items,
    delete_user_fav_folder,
    fetch_feedback_rows,
    get_account_summary,
    get_channel_watch_scores,
    get_nas_history_item,
    get_pref,
    get_reco_stats,
    get_top_watched_authors,
    get_unembedded_videos,
    get_user_kv,
    is_author_blocked,
    list_feedback,
    list_nas_history,
    list_nas_history_by_ids,
    list_recent_profile_watches,
    list_user_fav_folders,
    list_user_fav_items,
    list_user_favourites,
    mark_bandit_visible,
    mute_watch_from_recsys,
    normalize_user,
    patch_user_kv,
    record_history_confirm,
    record_impressions,
    record_watch_open,
    remove_feedback,
    reset_reco_memory,
    save_embeddings,
    set_pref,
    set_user_favourite,
    update_watch_ping,
    upsert_nas_history_item,
    upsert_candidates_batch,
)
from vw_client import check_vw_health
from ui import (
    render_account_page,
    render_favorites_page,
    render_filters_page,
    render_gate_handoff_page,
    render_gate_logout_page,
    render_gate_page,
    render_login_required_page,
)

from background import start_workers
from runtime import comments_cache as _comments_cache, search_cache as _search_cache, video_cache as _video_cache
from proxy import (
    _localize_published_recursive,
    _prefer_zh_adaptive_formats,
    _proxy_invidious,
    _rewrite_dash_manifest_audio,
)

from auth import (
    SITE_ACCESS_PASSWORD,
    _GATE_COOKIE_NAME,
    _GATE_REMEMBER_TTL,
    _extract_cookie_value,
    _gate_cookie_header,
    _make_gate_token,
    _safe_next,
    _extract_next_from_query,
    _verify_gate_token,
)

def _is_gate_authorized(handler: BaseHTTPRequestHandler) -> bool:
    raw_cookie = handler.headers.get("Cookie", "")
    if SITE_ACCESS_PASSWORD:
        token = _extract_cookie_value(raw_cookie, _GATE_COOKIE_NAME)
        if not _verify_gate_token(token):
            return False
    cookies = _parse_cookies(raw_cookie)
    sid = (cookies.get("SID") or "").strip()
    if sid:
        return True
    reco_auth = (cookies.get("yt_reco_auth") or "").strip()
    if reco_auth:
        decoded = urllib.parse.unquote(reco_auth).strip()
        if decoded and decoded != _GUEST_SENTINEL:
            return True
    return False


LISTEN_PORT = int(os.environ.get("LISTEN_PORT", "8086"))
INVIDIOUS_URL = os.environ.get("INVIDIOUS_URL", "http://invidious:3000").rstrip("/")
STREAM_CACHE_URL = os.environ.get("STREAM_CACHE_URL", "http://stream-cache:8085").rstrip("/")
NGINX_URL = os.environ.get("NGINX_URL", "http://nginx:80").rstrip("/")
DATA_DIR = Path(os.environ.get("DATA_DIR", "/data"))

_GUEST_SENTINEL = "__guest__"
_USERNAME_RE = re.compile(r'<span[^>]*id=["\']user_name["\'][^>]*>([^<]+)</span>', re.IGNORECASE)

_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
_bg_exec = concurrent.futures.ThreadPoolExecutor(max_workers=6, thread_name_prefix="reco-bg")
_precache_exec = concurrent.futures.ThreadPoolExecutor(max_workers=2, thread_name_prefix="reco-precache")
_wake_event = threading.Event()
_force_replenish = threading.Event()
_seen_precache: dict[str, float] = {}
_precache_lock = threading.Lock()
_popular_cache: dict[str, Any] = {"ts": 0.0, "items": []}
_popular_lock = threading.Lock()

_auth_lock = threading.Lock()
_auth_cache: OrderedDict[str, tuple[float, str]] = OrderedDict()


_home_buf_lock = threading.Lock()
_home_buf: dict[tuple[str, str], tuple[int, list[dict[str, Any]], list[tuple[str, str, str]]]] = {}
_user_epochs: dict[str, int] = {}


def _get_epoch(user_id: str) -> int:
    with _home_buf_lock:
        return _user_epochs.get(user_id, 0)


def _bump_epoch(user_id: str) -> int:
    uid = normalize_user(user_id)
    with _home_buf_lock:
        ep = _user_epochs.get(uid, 0) + 1
        _user_epochs[uid] = ep
        stale = [k for k in _home_buf if k[0] == uid]
        for k in stale:
            _home_buf.pop(k, None)
        return ep


def _precompute_home(user_id: str, level: str, epoch: int) -> None:
    del level, epoch
    try:
        uid = normalize_user(user_id)
        read_home_feed(uid, limit=36)
    except Exception:
        pass


from identity import (
    _invidious_auth_and_mint_token,
    _invidious_change_password,
    _invidious_delete_account,
    _parse_cookies,
    _pg_user_exists,
    _extract_raw_credential,
    _resolve_user_id,
    _verify_bearer_with_invidious,
    _verify_sid_with_invidious,
)

def _warm_comments_async(video_id: str) -> None:
    key = f"/api/v1/comments/{video_id}?region=TW&hl=zh-CN"
    if _comments_cache.get(key) is not None:
        return
    try:
        data = _http_get_json(f"{INVIDIOUS_URL}/api/v1/comments/{video_id}?region=TW&hl=zh-CN", timeout=8.0)
        if isinstance(data, dict):
            _comments_cache.set(key, data)
    except Exception:
        pass


def _warm_search_page2(query_str: str) -> None:
    params = urllib.parse.parse_qs(query_str, keep_blank_values=True)
    params["page"] = ["2"]
    new_qs = urllib.parse.urlencode(params, doseq=True)
    target = f"/api/v1/search?{new_qs}"
    if _search_cache.get(target) is not None:
        return
    try:
        data = _http_get_json(f"{INVIDIOUS_URL}{target}", timeout=8.0)
        if isinstance(data, list):
            _search_cache.set(target, data)
    except Exception:
        pass


def _channel_warmer_loop() -> None:
    """Gently keep subscribed channels warm in Nginx's 60m SWR disk cache."""
    time.sleep(4.0)
    subs_seed = DATA_DIR / "seed_subs_videos.json"
    while True:
        try:
            channel_ids: list[str] = []
            if subs_seed.exists():
                items = json.loads(subs_seed.read_text(encoding="utf-8"))
                seen: set[str] = set()
                for it in items if isinstance(items, list) else []:
                    aid = str((it or {}).get("authorId") or "").strip()
                    if aid and aid not in seen:
                        seen.add(aid)
                        channel_ids.append(aid)
            scores = get_channel_watch_scores(LEGACY_OWNER)
            channel_ids.sort(key=lambda aid: scores.get(aid, (0.0, 0))[0], reverse=True)
            for aid in channel_ids:
                for path in (
                    f"/api/v1/channels/{aid}?region=TW&hl=zh-CN",
                    f"/api/v1/channels/{aid}/videos?region=TW&hl=zh-CN",
                ):
                    try:
                        hdrs = {}
                        gate_tok = _make_gate_token(remember=False)
                        if gate_tok:
                            hdrs["Cookie"] = f"{_GATE_COOKIE_NAME}={gate_tok}"
                        req = urllib.request.Request(f"{NGINX_URL}{path}", headers=hdrs, method="GET")
                        with _opener.open(req, timeout=8.0) as resp:
                            resp.read(4096)
                    except Exception:
                        pass
                time.sleep(0.9)
            if channel_ids:
                _log(f"Channel warmer finished sweep of {len(channel_ids)} channels")
        except Exception as exc:
            _log(f"Channel warmer error: {exc}")
        time.sleep(1800.0)


def _log(msg: str) -> None:
    print(f"[Reco] {msg}", file=sys.stderr, flush=True)


def _http_get_json(url: str, timeout: float = 8.0) -> Any:
    req = urllib.request.Request(url, headers={"Accept": "application/json"}, method="GET")
    with _opener.open(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _embed_batch(limit: int = 16) -> int:
    items = get_unembedded_videos(limit)
    if not items:
        return 0
    texts = [t for _, t in items]
    vecs = embed_texts(texts, timeout=20.0)
    updates = [(vid, blob) for (vid, _), blob in zip(items, vecs) if blob is not None]
    if updates:
        save_embeddings(updates, OLLAMA_MODEL)
    return len(updates)


def _precache_url(raw_url: str) -> None:
    try:
        parsed = urllib.parse.urlparse(raw_url)
        if not parsed.path.endswith("/videoplayback") and parsed.path != "/videoplayback":
            return
        qs = parsed.query
        if not qs:
            return
        target = f"{STREAM_CACHE_URL}/videoplayback?{qs}"
        req = urllib.request.Request(
            target,
            headers={"Range": "bytes=0-4194303", "User-Agent": "InvidiousRecoPrecache/1.0"},
            method="GET",
        )
        with _opener.open(req, timeout=4.0) as resp:
            resp.read(65536)
    except Exception:
        pass


def _precache_video_streams(vinfo: dict[str, Any]) -> None:
    video_id = str(vinfo.get("videoId") or "")
    if not video_id:
        return
    now = time.monotonic()
    with _precache_lock:
        last = _seen_precache.get(video_id, 0.0)
        if now - last < 600.0:
            return
        _seen_precache[video_id] = now
        if len(_seen_precache) > 500:
            old_keys = [k for k, ts in _seen_precache.items() if now - ts > 1800.0]
            for k in old_keys:
                _seen_precache.pop(k, None)

    fmts = vinfo.get("adaptiveFormats")
    if not isinstance(fmts, list) or not fmts:
        return

    videos = []
    audios = []
    for f in fmts:
        if not isinstance(f, dict) or not f.get("url"):
            continue
        mime = str(f.get("type") or "")
        br = int(f.get("bitrate") or 0)
        if mime.startswith("video/"):
            qlabel = str(f.get("qualityLabel") or "")
            h = 0
            if "p" in qlabel:
                try:
                    h = int(qlabel.split("p", 1)[0])
                except ValueError:
                    h = 0
            if h == 0 and f.get("size") and "x" in str(f["size"]):
                try:
                    h = int(str(f["size"]).split("x")[1])
                except ValueError:
                    h = 0
            is_h264 = 1 if ("avc1" in mime or mime.startswith("video/mp4")) else 0
            if h <= 1080:
                videos.append((is_h264, h, br, str(f["url"])))
        elif mime.startswith("audio/"):
            is_aac = 1 if ("mp4a" in mime or mime.startswith("audio/mp4")) else 0
            audios.append((is_aac, br, str(f["url"])))

    if audios:
        audios.sort(reverse=True)
        _precache_exec.submit(_precache_url, audios[0][2])
    if videos:
        videos.sort(reverse=True)
        _precache_exec.submit(_precache_url, videos[0][3])


def _seed_cold_start() -> None:
    """Import global explore pool + legacy owner's initial seeds only when needed."""
    subs_seed = DATA_DIR / "seed_subs_videos.json"
    if subs_seed.exists():
        try:
            items = json.loads(subs_seed.read_text(encoding="utf-8"))
            if isinstance(items, list) and items:
                n = upsert_candidates_batch(
                    items, user_id=LEGACY_OWNER, source_bucket="subs", ttl_sec=14 * 86400
                )
                _log(f"Loaded {n} subscription seed videos for {LEGACY_OWNER}")
        except Exception as exc:
            _log(f"Failed loading seed_subs_videos.json: {exc}")

    for _ in range(8):
        try:
            data = _http_get_json(f"{INVIDIOUS_URL}/api/v1/popular?region=TW", timeout=5.0)
            if isinstance(data, list) and data:
                with _popular_lock:
                    _popular_cache["items"] = data
                    _popular_cache["ts"] = time.monotonic()
                upsert_candidates_batch(
                    data, user_id=GLOBAL_USER, source_bucket="explore", ttl_sec=7 * 86400
                )
                break
        except Exception:
            time.sleep(2.0)

    for url_path in (
        "/api/v1/trending?region=TW",
        "/api/v1/trending?region=TW&type=Music",
        "/api/v1/trending?region=TW&type=Gaming",
        "/api/v1/trending?region=TW&type=News",
    ):
        try:
            data = _http_get_json(f"{INVIDIOUS_URL}{url_path}", timeout=8.0)
            if isinstance(data, list) and data:
                upsert_candidates_batch(
                    data, user_id=GLOBAL_USER, source_bucket="explore", ttl_sec=10 * 86400
                )
        except Exception:
            pass

    stats = get_reco_stats(LEGACY_OWNER)
    pl_seed = DATA_DIR / "seed_playlist_videos.json"
    if stats["watched_count"] == 0 and pl_seed.exists():
        try:
            pl_items = json.loads(pl_seed.read_text(encoding="utf-8"))
            seen_vids: set[str] = set()
            for row in pl_items if isinstance(pl_items, list) else []:
                vid = str((row or {}).get("videoId") or "").strip()
                if not vid or vid in seen_vids:
                    continue
                seen_vids.add(vid)
                try:
                    vinfo = _http_get_json(f"{INVIDIOUS_URL}/api/v1/videos/{vid}", timeout=8.0)
                    if isinstance(vinfo, dict) and vinfo.get("title"):
                        record_watch_open(LEGACY_OWNER, vid, vinfo, is_seed=True)
                except Exception as exc:
                    _log(f"Playlist seed fetch failed for {vid}: {exc}")
            _log(f"Cold-start seeded profile with {len(seen_vids)} playlist videos for {LEGACY_OWNER}")
        except Exception as exc:
            _log(f"Failed loading seed_playlist_videos.json: {exc}")


def _replenish_explore() -> int:
    added = 0
    sources = (
        ("/api/v1/popular?region=TW", ""),
        ("/api/v1/trending?region=TW", ""),
        ("/api/v1/trending?region=TW&type=Music", "Music"),
        ("/api/v1/trending?region=TW&type=Gaming", "Gaming"),
        ("/api/v1/trending?region=TW&type=News", "News & Politics"),
        ("/api/v1/trending?region=TW&type=Movies", "Film & Animation"),
    )
    for url_path, default_genre in sources:
        try:
            data = _http_get_json(f"{INVIDIOUS_URL}{url_path}", timeout=8.0)
            if isinstance(data, list) and data:
                if default_genre:
                    for it in data:
                        if isinstance(it, dict) and not it.get("genre"):
                            it["genre"] = default_genre
                if url_path.startswith("/api/v1/popular"):
                    with _popular_lock:
                        _popular_cache["items"] = data
                        _popular_cache["ts"] = time.monotonic()
                added += upsert_candidates_batch(
                    data, user_id=GLOBAL_USER, source_bucket="explore", ttl_sec=14 * 86400
                )
        except Exception:
            pass
    return added


def _worker_loop() -> None:
    time.sleep(1.5)
    _seed_cold_start()
    cur_lvl = get_pref(LEGACY_OWNER, "intervention_level", "balanced")
    _bg_exec.submit(_precompute_home, LEGACY_OWNER, cur_lvl, _get_epoch(LEGACY_OWNER))
    last_replenish = time.monotonic()

    for _ in range(12):
        n = _embed_batch(16)
        if n < 16:
            break
        time.sleep(0.2)

    while True:
        _wake_event.wait(timeout=10.0)
        _wake_event.clear()
        try:
            if _force_replenish.is_set() or (time.monotonic() - last_replenish) >= 1800.0:
                _force_replenish.clear()
                added = _replenish_explore()
                cleanup_expired()
                last_replenish = time.monotonic()
                if added:
                    _log(f"Replenished +{added} explore candidates")

            for _ in range(6):
                n = _embed_batch(16)
                if n < 16:
                    break
                time.sleep(0.2)
        except Exception as exc:
            _log(f"Worker error: {exc}")


def _ingest_video_view_async(user_id: str | None, video_id: str, vinfo: dict[str, Any]) -> None:
    try:
        if user_id:
            record_watch_open(user_id, video_id, vinfo, is_seed=False)
        related = vinfo.get("recommendedVideos")
        if isinstance(related, list) and related:
            upsert_candidates_batch(
                related,
                user_id=user_id or GLOBAL_USER,
                source_bucket="related",
                ttl_sec=14 * 86400,
                seed_video_id=video_id if user_id else "",
                seed_title=vinfo.get("title", "") if user_id else "",
            )
        _wake_event.set()
        _precache_video_streams(vinfo)
    except Exception as exc:
        _log(f"Ingest error for {video_id}: {exc}")




from routes import RecoRoutesMixin, bind_server_namespace

bind_server_namespace(globals())


class RecoHandler(RecoRoutesMixin, BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _send_cors_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS, HEAD, PATCH, PUT, DELETE")
        self.send_header("Access-Control-Allow-Headers", "*")

    def _send_bytes(
        self,
        status: int,
        data: bytes,
        content_type: str = "application/json; charset=utf-8",
        *,
        cors: bool = True,
        cache_control: str = "no-store",
        extra_headers: list[tuple[str, str]] | None = None,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", cache_control)
        if cors:
            self._send_cors_headers()
        if extra_headers:
            for k, v in extra_headers:
                self.send_header(k, v)
        self.end_headers()
        if data:
            self.wfile.write(data)

    def _send_json(
        self,
        status: int,
        obj: Any,
        *,
        extra_headers: list[tuple[str, str]] | None = None,
    ) -> None:
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self._send_bytes(status, data, "application/json; charset=utf-8", extra_headers=extra_headers)

    def _require_user(self) -> str | None:
        uid = _resolve_user_id(self)
        if not uid:
            self._read_body()
            self._send_json(401, {"ok": False, "authenticated": False, "message": "请先登录 Invidious 账号"})
            return None
        return uid

    def _read_body(self) -> bytes:
        cl = int(self.headers.get("Content-Length") or "0")
        if cl <= 0 or cl > 2 * 1024 * 1024:
            return b""
        return self.rfile.read(cl)

    def _read_json(self) -> dict[str, Any]:
        raw = self._read_body()
        if not raw:
            return {}
        try:
            obj = json.loads(raw.decode("utf-8"))
            return obj if isinstance(obj, dict) else {}
        except Exception:
            return {}





class RecoHTTPServer(ThreadingHTTPServer):
    """Keep client disconnects from filling the service log with tracebacks."""

    def handle_error(self, request, client_address):
        exc_type, exc, _ = sys.exc_info()
        if isinstance(exc, (ConnectionResetError, BrokenPipeError, TimeoutError)):
            return
        super().handle_error(request, client_address)


def main() -> None:
    start_workers(_worker_loop, _channel_warmer_loop)
    server = RecoHTTPServer(("0.0.0.0", LISTEN_PORT), RecoHandler)
    _log(f"Listening on :{LISTEN_PORT} -> invidious={INVIDIOUS_URL} (strict multi-user isolation enabled)")
    server.serve_forever()


if __name__ == "__main__":
    main()
