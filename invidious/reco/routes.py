"""HTTP route mixin for the recommendation proxy.

The mixin keeps request routing separate from transport helpers and server
startup. It receives the server module namespace after the HTTP module has
initialized its dependencies.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import html as _html
import http.cookies
import json
import re
import secrets
import socket
import struct
import time
import uuid
import urllib.error
import urllib.parse
import urllib.request
from http import HTTPStatus

def bind_server_namespace(namespace: dict[str, object]) -> None:
    """Bind route globals after the transport module has initialized."""
    for _name, _value in namespace.items():
        if not _name.startswith("__"):
            globals()[_name] = _value


class RecoRoutesMixin:
    def do_OPTIONS(self) -> None:
        self.send_response(HTTPStatus.NO_CONTENT)
        self._send_cors_headers()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        if path == "/_gate_check":
            if _is_gate_authorized(self):
                self._send_bytes(200, b"ok", "text/plain; charset=utf-8", cors=False)
            else:
                self._send_bytes(401, b"unauthorized", "text/plain; charset=utf-8", cors=False)
            return

        if path == "/gate":
            next_url = _extract_next_from_query(parsed.query, qs)
            tab = (qs.get("tab") or ["login"])[0]
            force_switch = (qs.get("switch") or [""])[0] == "1"
            if not force_switch and _is_gate_authorized(self) and _resolve_user_id(self):
                self._send_bytes(
                    302,
                    b"",
                    "text/plain; charset=utf-8",
                    cors=False,
                    extra_headers=[("Location", next_url)],
                )
                return
            html_doc = render_gate_page(next_url=next_url, error="", tab=tab)
            self._send_bytes(200, html_doc.encode("utf-8"), "text/html; charset=utf-8", cors=False)
            return

        if path == "/gate-logout":
            self._send_bytes(
                200,
                render_gate_logout_page().encode("utf-8"),
                "text/html; charset=utf-8",
                cors=False,
                extra_headers=[
                    ("Clear-Site-Data", '"cache", "storage"'),
                    ("Set-Cookie", _gate_cookie_header("", max_age=0)),
                    ("Set-Cookie", "SID=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0"),
                    ("Set-Cookie", "yt_reco_auth=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0"),
                ],
            )
            return

        if path == "/account":
            uid = _resolve_user_id(self)
            if not uid:
                html_doc = render_login_required_page()
                self._send_bytes(200, html_doc.encode("utf-8"), "text/html; charset=utf-8", cors=False)
                return
            notice = (qs.get("msg") or [""])[0]
            err_msg = (qs.get("err") or [""])[0]
            html_doc = render_account_page(
                username=uid,
                is_primary=(uid.lower() == LEGACY_OWNER),
                stats=get_account_summary(uid),
                notice=notice,
                error=err_msg,
            )
            self._send_bytes(200, html_doc.encode("utf-8"), "text/html; charset=utf-8", cors=False)
            return

        if path == "/filters":
            uid = _resolve_user_id(self)
            if not uid:
                html_doc = render_login_required_page()
                self._send_bytes(200, html_doc.encode("utf-8"), "text/html; charset=utf-8", cors=False)
                return
            notice = (qs.get("msg") or [""])[0]
            stats = get_reco_stats(uid)
            html_doc = render_filters_page(
                user_id=uid,
                keywords=get_keywords(uid),
                feedback=list_feedback(uid),
                watches=list_recent_profile_watches(uid, 15),
                history=list_nas_history(uid, 40),
                top_authors=get_top_watched_authors(uid, 12),
                stats=stats,
                ollama=check_ollama_health(1.5),
                notice=notice,
            )
            self._send_bytes(200, html_doc.encode("utf-8"), "text/html; charset=utf-8", cors=False)
            return

        if path == "/api/recsys/status":
            uid = _resolve_user_id(self)
            ollama = check_ollama_health(1.5)
            vw = check_vw_health(user_id=uid)
            if not uid:
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "authenticated": False,
                        "user": None,
                        "home_mode": "popular",
                        "intervention_level": "balanced",
                        "keyword_count": 0,
                        "pool_count": 0,
                        "embedded_count": 0,
                        "top_authors": [],
                        **ollama,
                        **vw,
                    },
                )
                return
            stats = get_reco_stats(uid)
            self._send_json(
                200,
                {
                    "ok": True,
                    "authenticated": True,
                    "user": uid,
                    **stats,
                    **ollama,
                    **vw,
                    "home_mode": get_pref(uid, "home_mode", "rcmd"),
                    "topic_focus": get_pref(uid, TOPIC_FOCUS_PREF, ""),
                    "block_home_game": get_pref(uid, BLOCK_HOME_GAME_PREF, "") == "1",
                    "keyword_count": len(get_keywords(uid)),
                    "top_authors": get_top_watched_authors(uid, 10),
                },
            )
            return

        if path == "/api/recsys/latest-slate":
            uid = _resolve_user_id(self)
            if not uid:
                self._send_json(200, {"ok": True, "events": {}})
                return
            from store import _get_conn
            conn = _get_conn()
            row = conn.execute(
                "SELECT slate_id FROM bandit_events WHERE user_id = ? ORDER BY event_id DESC LIMIT 1",
                (uid,),
            ).fetchone()
            ev_map = {}
            if row:
                for r in conn.execute(
                    "SELECT video_id, event_id FROM bandit_events WHERE user_id = ? AND slate_id = ?",
                    (uid, row["slate_id"]),
                ).fetchall():
                    ev_map[str(r["video_id"])] = int(r["event_id"])
            self._send_json(200, {"ok": True, "events": ev_map})
            return

        if path == "/api/recsys/keywords":
            uid = _resolve_user_id(self)
            self._send_json(200, {"ok": True, "authenticated": bool(uid), "keywords": get_keywords(uid)})
            return

        if path == "/api/recsys/watched-ids":
            uid = _resolve_user_id(self)
            if not uid:
                self._send_json(200, {"ok": True, "ids": []})
                return
            from store import _get_conn

            conn = _get_conn()
            rows = conn.execute(
                """
                SELECT video_id FROM watch_events
                WHERE user_id = ? AND (max_progress >= 0.9 OR dwell_sec >= 600)
                ORDER BY last_watched_at DESC LIMIT 1000
                """,
                (uid,),
            ).fetchall()
            self._send_json(200, {"ok": True, "ids": [str(r["video_id"]) for r in rows]})
            return

        if path == "/api/recsys/channel-watch":
            uid = _resolve_user_id(self)
            if not uid:
                self._send_json(200, {"ok": True, "authenticated": False, "scores": {}})
                return
            from store import get_channel_watch_scores

            from store import _get_conn

            scores = get_channel_watch_scores(uid)
            conn = _get_conn()
            names: dict[str, float] = {}
            for row in conn.execute(
                "SELECT DISTINCT author_id, author_name FROM channel_watches WHERE user_id = ?",
                (uid,),
            ).fetchall():
                aid = str(row["author_id"] or "")
                name = str(row["author_name"] or "").strip()
                if not aid or not name:
                    continue
                sc = float((scores.get(aid) or (0.0, 0))[0])
                if sc > names.get(name, 0.0):
                    names[name] = round(sc, 2)
            self._send_json(
                200,
                {
                    "ok": True,
                    "authenticated": True,
                    "scores": {str(k): round(float(v[0]), 2) for k, v in scores.items()},
                    "names": names,
                },
            )
            return

        if path == "/api/recsys/account-state":
            uid = _resolve_user_id(self, ignore_guest_cookie=True)
            if not uid:
                self._send_json(401, {"ok": False, "authenticated": False, "user": None})
                return
            cred = _extract_raw_credential(self, ignore_guest_cookie=True)
            tok = ""
            if cred:
                if cred[0] == "bearer":
                    tok = cred[1][7:].strip() if cred[1].lower().startswith("bearer ") else cred[1].strip()
                elif cred[0] == "sid":
                    tok = cred[1].strip()
            auth_tok_json = json.dumps({"username": uid, "token": tok}, ensure_ascii=False) if tok else ""
            self._send_json(
                200,
                {
                    "ok": True,
                    "authenticated": True,
                    "user": uid,
                    "authToken": auth_tok_json,
                    "kv": get_user_kv(uid),
                    "favourites": list_user_favourites(uid),
                    "history": list_nas_history(uid, 120),
                },
            )
            return

        if path == "/favorites":
            uid = _resolve_user_id(self)
            if not uid:
                html_doc = render_login_required_page()
                self._send_bytes(200, html_doc.encode("utf-8"), "text/html; charset=utf-8", cors=False)
                return
            folders = list_user_fav_folders(uid)
            raw_fid = (qs.get("folder_id") or [""])[0].strip()
            try:
                fid = int(raw_fid) if raw_fid else int(folders[0]["id"])
            except Exception:
                fid = int(folders[0]["id"])
            if not any(int(f["id"]) == fid for f in folders):
                fid = int(folders[0]["id"])
            items = list_user_fav_items(uid, fid, 120)
            notice = (qs.get("msg") or [""])[0]
            html_doc = render_favorites_page(
                username=uid,
                folders=folders,
                active_folder_id=fid,
                items=items,
                notice=notice,
            )
            self._send_bytes(200, html_doc.encode("utf-8"), "text/html; charset=utf-8", cors=False)
            return

        if path == "/api/recsys/fav-folders":
            uid = _resolve_user_id(self)
            if not uid:
                self._send_json(401, {"ok": False, "authenticated": False, "folders": []})
                return
            vid = (qs.get("video_id") or [""])[0].strip() or None
            self._send_json(200, {"ok": True, "authenticated": True, "folders": list_user_fav_folders(uid, video_id=vid)})
            return

        if path == "/api/recsys/fav-items":
            uid = _resolve_user_id(self)
            if not uid:
                self._send_json(401, {"ok": False, "authenticated": False, "items": []})
                return
            raw_fid = (qs.get("folder_id") or [""])[0].strip()
            try:
                fid = int(raw_fid) if raw_fid else None
            except Exception:
                fid = None
            self._send_json(200, {"ok": True, "authenticated": True, "items": list_user_fav_items(uid, fid, 120)})
            return

        if path == "/api/recsys/favourites":
            uid = _resolve_user_id(self)
            self._send_json(200, {"ok": True, "authenticated": bool(uid), "favourites": list_user_favourites(uid) if uid else []})
            return

        if path == "/api/recsys/history":
            uid = _resolve_user_id(self)
            vid = (qs.get("video_id") or [""])[0].strip()
            if vid:
                item = get_nas_history_item(uid, vid) if uid else None
                self._send_json(200, {"ok": True, "authenticated": bool(uid), "item": item})
                return
            vids_raw = (qs.get("video_ids") or [""])[0].strip()
            if vids_raw:
                ids = [x.strip() for x in vids_raw.split(",") if x.strip()]
                items = list_nas_history_by_ids(uid, ids) if uid else []
                self._send_json(200, {"ok": True, "authenticated": bool(uid), "items": items})
                return
            try:
                lim = max(1, min(120, int((qs.get("limit") or ["100"])[0])))
            except Exception:
                lim = 100
            items = list_nas_history(uid, lim) if uid else []
            self._send_json(200, {"ok": True, "authenticated": bool(uid), "items": items})
            return

        if path == "/api/v1/popular":
            uid = _resolve_user_id(self)
            if not uid:
                mode = "popular"
            else:
                mode = (qs.get("mode") or [get_pref(uid, "home_mode", "rcmd")])[0]

            force_refresh = (qs.get("refresh") or [""])[0] in ("1", "true")
            undo_refresh = (qs.get("undo") or [""])[0] in ("1", "true")
            if mode == "popular":
                now_mono = time.monotonic()
                with _popular_lock:
                    cached_items = list(_popular_cache["items"]) if (now_mono - float(_popular_cache["ts"])) < 600.0 else []
                if cached_items:
                    if uid:
                        filtered = [
                            it
                            for it in filter_videos(uid, cached_items)
                            if not is_author_blocked(uid, str(it.get("authorId") or ""))
                        ]
                    else:
                        filtered = list(cached_items)
                    if force_refresh and len(filtered) > 1:
                        import random as _rnd
                        _rnd.shuffle(filtered)
                    self._send_json(200, filtered)
                    return

                status, _, raw = _proxy_invidious(self, "GET", f"/api/v1/popular?region={(qs.get('region') or ['TW'])[0]}")
                if status == 200:
                    try:
                        upstream = json.loads(raw.decode("utf-8"))
                        if isinstance(upstream, list):
                            with _popular_lock:
                                _popular_cache["items"] = upstream
                                _popular_cache["ts"] = time.monotonic()
                            if uid:
                                filtered = [
                                    it
                                    for it in filter_videos(uid, upstream)
                                    if not is_author_blocked(uid, str(it.get("authorId") or ""))
                                ]
                            else:
                                filtered = list(upstream)
                            if force_refresh and len(filtered) > 1:
                                import random as _rnd
                                _rnd.shuffle(filtered)
                            self._send_json(200, filtered)
                            return
                    except Exception:
                        pass
                self._send_bytes(status, raw)
                return

            if undo_refresh:
                _, _, _, rev = read_home_feed(uid, limit=36)
                change_home_feed(uid, "restore", f"restore:{uuid.uuid4().hex}", rev, limit=36)
                items, _, _, _ = read_home_feed(uid, limit=36)
                self._send_json(200, items)
                return

            if force_refresh:
                _, _, _, rev = read_home_feed(uid, limit=36)
                change_home_feed(uid, "refresh", f"refresh:{uuid.uuid4().hex}", rev, limit=36)
                items, _, has_prev, _ = read_home_feed(uid, limit=36)
                if items or has_prev:
                    self._send_json(200, items)
                    return

            items, _, has_prev, _ = read_home_feed(uid, limit=36)
            if not items and not has_prev:
                status, _, raw = _proxy_invidious(self, "GET", self.path)
                if status == 200:
                    try:
                        upstream = json.loads(raw.decode("utf-8"))
                        if isinstance(upstream, list):
                            self._send_json(200, filter_videos(uid, upstream))
                            return
                    except Exception:
                        pass
                self._send_bytes(status, raw)
                return
            self._send_json(200, items)
            return

        if path == "/api/v1/auth/subscriptions":
            uid = _resolve_user_id(self)
            status, _, raw = _proxy_invidious(self, "GET", self.path)
            if status == 200 and uid:
                try:
                    subs = json.loads(raw.decode("utf-8"))
                    if isinstance(subs, list):
                        scores = get_channel_watch_scores(uid)
                        indexed = list(enumerate(subs))
                        indexed.sort(
                            key=lambda pair: (
                                -scores.get(str((pair[1] or {}).get("authorId") or ""), (0.0, 0))[0],
                                -scores.get(str((pair[1] or {}).get("authorId") or ""), (0.0, 0))[1],
                                pair[0],
                            )
                        )
                        self._send_json(200, [pair[1] for pair in indexed])
                        return
                except Exception:
                    pass
            self._send_bytes(status, raw)
            return

        if path == "/api/v1/auth/feed":
            uid = _resolve_user_id(self)
            status, _, raw = _proxy_invidious(self, "GET", self.path)
            if status == 200 and uid:
                try:
                    feed = json.loads(raw.decode("utf-8"))
                    if isinstance(feed, dict):
                        now = int(time.time())
                        scores = get_channel_watch_scores(uid)
                        all_sub_items = []
                        for key in ("notifications", "videos"):
                            lst = feed.get(key)
                            if isinstance(lst, list):
                                lst = [
                                    it
                                    for it in filter_videos(uid, lst)
                                    if not is_author_blocked(uid, str(it.get("authorId") or ""))
                                ]
                                feed[key] = lst
                                all_sub_items.extend(lst)
                        if all_sub_items:
                            _bg_exec.submit(
                                upsert_candidates_batch,
                                all_sub_items,
                                user_id=uid,
                                source_bucket="subs",
                                ttl_sec=14 * 86400,
                            )
                        vids = feed.get("videos")
                        if isinstance(vids, list) and vids:
                            recent_cut = now - 7 * 86400
                            vids.sort(
                                key=lambda it: (
                                    int(it.get("published") or 0)
                                    + (
                                        min(scores.get(str(it.get("authorId") or ""), (0.0, 0))[0], 5.0)
                                        * 8
                                        * 3600
                                        if int(it.get("published") or 0) >= recent_cut
                                        else 0
                                    )
                                ),
                                reverse=True,
                            )
                        self._send_json(200, feed)
                        return
                except Exception:
                    pass
            self._send_bytes(status, raw)
            return

        if path == "/api/v1/search":
            uid = _resolve_user_id(self)
            q = (qs.get("q") or [""])[0]
            if uid and q and matches_blocked(uid, q):
                self._send_json(200, [])
                return
            cached = _search_cache.get(self.path)
            if isinstance(cached, list):
                self._send_json(200, filter_videos(uid, cached) if uid else cached)
                return
            status, _, raw = _proxy_invidious(self, "GET", self.path)
            if status == 200:
                try:
                    res = json.loads(raw.decode("utf-8"))
                    if isinstance(res, list):
                        _search_cache.set(self.path, res)
                        if (qs.get("page") or ["1"])[0] == "1":
                            _bg_exec.submit(_warm_search_page2, parsed.query)
                        self._send_json(200, filter_videos(uid, res) if uid else res)
                        return
                except Exception:
                    pass
            self._send_bytes(status, raw)
            return

        if path.startswith("/api/manifest/dash/") or path.startswith("/companion/api/manifest/dash/"):
            target_base = "http://companion:8282" if path.startswith("/companion/") else INVIDIOUS_URL
            status, hdrs, raw = _proxy_invidious(self, "GET", self.path, base_url=target_base)
            if status == 200 and raw:
                raw = _rewrite_dash_manifest_audio(raw)
            ctype = (hdrs.get("Content-Type") if isinstance(hdrs, dict) else None) or "application/dash+xml"
            self._send_bytes(status, raw, content_type=ctype)
            return

        if path.startswith("/api/v1/videos/"):
            uid = _resolve_user_id(self)
            vid = path.split("/api/v1/videos/", 1)[1].split("/", 1)[0]
            is_prefetch = (qs.get("prefetch") or [""])[0] == "1"
            local_flag = (qs.get("local") or ["true"])[0]
            vcache_key = f"{vid}:{local_flag}"
            cached_data = _video_cache.get(vcache_key) if vid else None
            if isinstance(cached_data, dict) and cached_data.get("title"):
                out = dict(cached_data)
                rec = out.get("recommendedVideos")
                if isinstance(rec, list) and uid:
                    rec_filtered = filter_related_items(rec, fetch_feedback_rows(uid), now=int(time.time()))
                    out["recommendedVideos"] = [
                        it
                        for it in filter_videos(uid, rec_filtered)
                        if not is_author_blocked(uid, str(it.get("authorId") or ""))
                    ]
                if is_prefetch:
                    _bg_exec.submit(_precache_video_streams, cached_data)
                else:
                    _bg_exec.submit(_ingest_video_view_async, uid, vid, cached_data)
                _bg_exec.submit(_warm_comments_async, vid)
                self._send_json(200, out)
                return

            clean_params = {k: v for k, v in qs.items() if k != "prefetch"}
            clean_path = path + (("?" + urllib.parse.urlencode(clean_params, doseq=True)) if clean_params else "")
            status, _, raw = _proxy_invidious(self, "GET", clean_path)
            if status == 200 and vid:
                try:
                    data = json.loads(raw.decode("utf-8"))
                    if isinstance(data, dict) and data.get("title"):
                        _prefer_zh_adaptive_formats(data)
                        _localize_published_recursive(data)
                        _video_cache.set(vcache_key, data)
                        out = dict(data)
                        rec = out.get("recommendedVideos")
                        if isinstance(rec, list) and uid:
                            rec_filtered = filter_related_items(rec, fetch_feedback_rows(uid), now=int(time.time()))
                            out["recommendedVideos"] = [
                                it
                                for it in filter_videos(uid, rec_filtered)
                                if not is_author_blocked(uid, str(it.get("authorId") or ""))
                            ]
                        if is_prefetch:
                            _bg_exec.submit(_precache_video_streams, data)
                        else:
                            _bg_exec.submit(_ingest_video_view_async, uid, vid, data)
                        _bg_exec.submit(_warm_comments_async, vid)
                        self._send_json(200, out)
                        return
                except Exception:
                    pass
            self._send_bytes(status, raw)
            return

        if path.startswith("/api/v1/comments/"):
            uid = _resolve_user_id(self)
            vid = path.split("/api/v1/comments/", 1)[1].split("/", 1)[0]
            norm_key = (
                f"/api/v1/comments/{vid}?region=TW&hl=zh-CN"
                if ("continuation" not in qs and "sort_by" not in qs)
                else self.path
            )
            cached = _comments_cache.get(norm_key) or _comments_cache.get(self.path)
            if isinstance(cached, dict):
                self._send_json(200, filter_comments(uid, cached) if uid else cached)
                return
            status, _, raw = _proxy_invidious(self, "GET", self.path)
            if status == 200:
                try:
                    data = json.loads(raw.decode("utf-8"))
                    if isinstance(data, dict):
                        _localize_published_recursive(data)
                        _comments_cache.set(norm_key, data)
                    self._send_json(200, filter_comments(uid, data) if uid else data)
                    return
                except Exception:
                    pass
            self._send_bytes(status, raw)
            return

        status, headers, raw = _proxy_invidious(self, "GET", self.path)
        self._send_bytes(status, raw, headers.get("Content-Type", "application/json; charset=utf-8"))

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == "/gate":
            raw = self._read_body()
            ctype = (self.headers.get("Content-Type") or "").lower()
            mode = "login"
            uname = ""
            pw = ""
            invite = ""
            raw_next = "/"
            remember = True
            if "application/json" in ctype:
                try:
                    data = json.loads(raw.decode("utf-8")) if raw else {}
                    if isinstance(data, dict):
                        mode = str(data.get("mode") or "login").strip().lower()
                        uname = str(data.get("username") or "").strip()
                        pw = str(data.get("password") or "")
                        invite = str(data.get("invite") or "")
                        raw_next = str(data.get("next") or "/")
                        if "remember" in data:
                            remember = str(data.get("remember")).lower() in ("1", "true", "on", "yes")
                except Exception:
                    pass
            else:
                form = urllib.parse.parse_qs(raw.decode("utf-8", errors="ignore"), keep_blank_values=True)
                mode = str((form.get("mode") or ["login"])[0]).strip().lower()
                uname = str((form.get("username") or [""])[0]).strip()
                pw = str((form.get("password") or [""])[0])
                invite = str((form.get("invite") or [""])[0])
                raw_next = str((form.get("next") or ["/"])[0])
                if "_form" in form or "remember" in form:
                    remember = any(
                        str(v).lower() in ("1", "true", "on", "yes")
                        for v in form.get("remember", [])
                    )
            if mode not in ("login", "register"):
                mode = "login"
            next_url = _safe_next(raw_next)

            if mode == "register":
                if not SITE_ACCESS_PASSWORD or not hmac.compare_digest(invite.strip(), SITE_ACCESS_PASSWORD):
                    html_doc = render_gate_page(next_url=next_url, error="邀请码错误", tab="register", username=uname)
                    self._send_bytes(401, html_doc.encode("utf-8"), "text/html; charset=utf-8", cors=False)
                    return
                if not re.fullmatch(r"[A-Za-z0-9_.-]{2,32}", uname):
                    html_doc = render_gate_page(
                        next_url=next_url,
                        error="用户名需为 2-32 位字母、数字或 _ . -",
                        tab="register",
                        username=uname,
                    )
                    self._send_bytes(400, html_doc.encode("utf-8"), "text/html; charset=utf-8", cors=False)
                    return
                if len(pw) < 4:
                    html_doc = render_gate_page(
                        next_url=next_url,
                        error="密码长度至少为 4 位",
                        tab="register",
                        username=uname,
                    )
                    self._send_bytes(400, html_doc.encode("utf-8"), "text/html; charset=utf-8", cors=False)
                    return
                if _pg_user_exists(uname):
                    html_doc = render_gate_page(
                        next_url=next_url,
                        error="该用户名已被注册，请直接登录",
                        tab="login",
                        username=uname,
                    )
                    self._send_bytes(409, html_doc.encode("utf-8"), "text/html; charset=utf-8", cors=False)
                    return
            else:
                if not uname or not pw:
                    html_doc = render_gate_page(
                        next_url=next_url,
                        error="请输入用户名和密码",
                        tab="login",
                        username=uname,
                    )
                    self._send_bytes(400, html_doc.encode("utf-8"), "text/html; charset=utf-8", cors=False)
                    return
                if not _pg_user_exists(uname):
                    html_doc = render_gate_page(
                        next_url=next_url,
                        error="账号不存在，请检查用户名或切换到「注册新账号」",
                        tab="login",
                        username=uname,
                    )
                    self._send_bytes(401, html_doc.encode("utf-8"), "text/html; charset=utf-8", cors=False)
                    return

            sid, signed_tok, auth_err = _invidious_auth_and_mint_token(uname, pw)
            if not sid:
                html_doc = render_gate_page(
                    next_url=next_url,
                    error=auth_err or "用户名或密码错误，请重试",
                    tab=mode,
                    username=uname,
                )
                self._send_bytes(401, html_doc.encode("utf-8"), "text/html; charset=utf-8", cors=False)
                return

            max_age = _GATE_REMEMBER_TTL if remember else None
            max_age_part = f"; Max-Age={max_age}" if max_age is not None else ""
            is_https = (
                (self.headers.get("X-Forwarded-Proto") or "").strip().lower() == "https"
                or (self.headers.get("Origin") or "").strip().lower().startswith("https://")
                or (self.headers.get("Referer") or "").strip().lower().startswith("https://")
            )
            secure_part = "; Secure" if is_https else ""
            gate_tok = _make_gate_token(username=uname, remember=remember)
            reco_val = f"Bearer {signed_tok}" if signed_tok else f"SID={sid}"
            encoded_reco = urllib.parse.quote(reco_val, safe="")
            handoff_html = render_gate_handoff_page(
                username=uname,
                token=signed_tok or f"SID={sid}",
                next_url=next_url,
            )
            self._send_bytes(
                200,
                handoff_html.encode("utf-8"),
                "text/html; charset=utf-8",
                cors=False,
                extra_headers=[
                    ("Set-Cookie", _gate_cookie_header(gate_tok, max_age=max_age, secure=is_https)),
                    ("Set-Cookie", f"SID={sid}; Path=/; HttpOnly; SameSite=Lax{secure_part}{max_age_part}"),
                    ("Set-Cookie", f"yt_reco_auth={encoded_reco}; Path=/; HttpOnly; SameSite=Lax{secure_part}{max_age_part}"),
                ],
            )
            return

        if path == "/api/recsys/session":
            data = self._read_json()
            if data.get("logout"):
                cookie = f"yt_reco_auth={_GUEST_SENTINEL}; Path=/; HttpOnly; SameSite=Lax; Max-Age=2592000"
                self._send_json(
                    200,
                    {"ok": True, "authenticated": False, "user": None},
                    extra_headers=[("Set-Cookie", cookie)],
                )
                return
            tok_override = str(data.get("token") or "")
            cred = _extract_raw_credential(self, token_override=tok_override, ignore_guest_cookie=True)
            uid = _resolve_user_id(self, token_override=tok_override, ignore_guest_cookie=True)
            if uid and cred and cred[0] in ("bearer", "sid"):
                encoded = urllib.parse.quote(cred[1], safe="")
                cookie = f"yt_reco_auth={encoded}; Path=/; HttpOnly; SameSite=Lax; Max-Age=2592000"
                self._send_json(
                    200,
                    {"ok": True, "authenticated": True, "user": uid},
                    extra_headers=[("Set-Cookie", cookie)],
                )
                return
            cookie = f"yt_reco_auth={_GUEST_SENTINEL}; Path=/; HttpOnly; SameSite=Lax; Max-Age=2592000"
            self._send_json(
                200,
                {"ok": True, "authenticated": False, "user": None},
                extra_headers=[("Set-Cookie", cookie)],
            )
            return

        if path == "/account/logout":
            self._read_body()
            self.send_response(303)
            self.send_header("Location", "/gate-logout")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        if path == "/account/password":
            uid = _resolve_user_id(self)
            raw = self._read_body().decode("utf-8", errors="ignore")
            if not uid:
                self._send_bytes(401, render_login_required_page().encode("utf-8"), "text/html; charset=utf-8", cors=False)
                return
            form = urllib.parse.parse_qs(raw, keep_blank_values=True)
            old_pw = (form.get("old_password") or [""])[0]
            new_pw = (form.get("new_password") or [""])[0]
            cfm_pw = (form.get("confirm_password") or [""])[0]
            if len(new_pw) < 4:
                loc = f"/account?err={urllib.parse.quote('新密码至少需要 4 位')}"
                self.send_response(303)
                self.send_header("Location", loc)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if new_pw != cfm_pw:
                loc = f"/account?err={urllib.parse.quote('两次输入的新密码不一致')}"
                self.send_response(303)
                self.send_header("Location", loc)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            new_sid, new_tok, err_msg = _invidious_change_password(uid, old_pw, new_pw)
            if not new_sid:
                loc = f"/account?err={urllib.parse.quote(err_msg or '修改密码失败')}"
                self.send_response(303)
                self.send_header("Location", loc)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            max_age_part = f"; Max-Age={_GATE_REMEMBER_TTL}"
            gate_tok = _make_gate_token(username=uid, remember=True)
            reco_val = f"Bearer {new_tok}" if new_tok else f"SID={new_sid}"
            encoded_reco = urllib.parse.quote(reco_val, safe="")
            self.send_response(303)
            self.send_header("Location", f"/account?msg={urllib.parse.quote('密码已更新')}")
            self.send_header("Set-Cookie", _gate_cookie_header(gate_tok, max_age=_GATE_REMEMBER_TTL))
            self.send_header("Set-Cookie", f"SID={new_sid}; Path=/; HttpOnly; SameSite=Lax{max_age_part}")
            self.send_header("Set-Cookie", f"yt_reco_auth={encoded_reco}; Path=/; HttpOnly; SameSite=Lax{max_age_part}")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        if path == "/account/clear":
            uid = _resolve_user_id(self)
            self._read_body()
            if not uid:
                self._send_bytes(401, render_login_required_page().encode("utf-8"), "text/html; charset=utf-8", cors=False)
                return
            clear_user_data(uid)
            _bump_epoch(uid)
            self.send_response(303)
            self.send_header("Location", f"/account?msg={urllib.parse.quote('已清空当前账号的全部个人数据')}")
            self.send_header("Clear-Site-Data", '"cache"')
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        if path == "/account/delete":
            uid = _resolve_user_id(self)
            raw = self._read_body().decode("utf-8", errors="ignore")
            if not uid:
                self._send_bytes(401, render_login_required_page().encode("utf-8"), "text/html; charset=utf-8", cors=False)
                return
            if uid.lower() == LEGACY_OWNER:
                loc = f"/account?err={urllib.parse.quote('主账号受保护，不可注销')}"
                self.send_response(303)
                self.send_header("Location", loc)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            form = urllib.parse.parse_qs(raw, keep_blank_values=True)
            pw = (form.get("password") or [""])[0]
            ok, err_msg = _invidious_delete_account(uid, pw)
            if not ok:
                loc = f"/account?err={urllib.parse.quote(err_msg or '注销账号失败')}"
                self.send_response(303)
                self.send_header("Location", loc)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            _bump_epoch(uid)
            self.send_response(303)
            self.send_header("Location", "/gate-logout")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        if path == "/filters":
            uid = _resolve_user_id(self)
            raw = self._read_body().decode("utf-8", errors="ignore")
            if not uid:
                self._send_bytes(
                    401,
                    render_login_required_page().encode("utf-8"),
                    "text/html; charset=utf-8",
                    cors=False,
                )
                return
            form = urllib.parse.parse_qs(raw)
            action = (form.get("action") or ["add"])[0]
            notice = ""
            if action == "add":
                kw = (form.get("keyword") or [""])[0]
                for part in [x.strip() for x in kw.replace("，", ",").replace("\n", ",").split(",")]:
                    if part:
                        add_keyword(uid, part)
                notice = "已添加屏蔽关键词"
            elif action == "remove":
                kw = (form.get("keyword") or [""])[0]
                remove_keyword(uid, kw)
                notice = f"已移除屏蔽词：{kw}"
            elif action == "clear_all":
                clear_keywords(uid)
                notice = "已清空全部屏蔽词"
            elif action == "reco_level":
                lvl = (form.get("level") or ["balanced"])[0]
                if lvl in ("explore", "balanced", "focused"):
                    set_pref(uid, "intervention_level", lvl)
                    notice = "已切换推荐贴合度"
            elif action == "reco_replenish":
                _force_replenish.set()
                _wake_event.set()
                notice = "已触发后台刷新候选池"
            elif action == "reco_remove_fb":
                fb_id = int((form.get("fb_id") or ["0"])[0] or 0)
                if fb_id > 0:
                    remove_feedback(uid, fb_id)
                notice = "已恢复推荐"
            elif action == "reco_mute_watch":
                vid = (form.get("video_id") or [""])[0].strip()
                if vid:
                    mute_watch_from_recsys(uid, vid, True)
                notice = "已从近期画像移出该视频"
            elif action == "reco_reset":
                reset_reco_memory(uid)
                notice = "已重置当前账号推荐曝光与记忆"
            elif action == "history_clear":
                clear_nas_history(uid)
                notice = "已清空当前账号 NAS 观看历史"

            _bump_epoch(uid)
            loc = "/filters" + (f"?msg={urllib.parse.quote(notice)}" if notice else "")
            self.send_response(303)
            self.send_header("Location", loc)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        if path == "/api/recsys/watch-ping":
            uid = self._require_user()
            if not uid:
                return
            data = self._read_json()
            vid = str(data.get("videoId") or data.get("bvid") or "").strip()
            if not vid:
                self._send_json(400, {"ok": False, "message": "Missing videoId"})
                return
            payload = dict(data)
            payload["videoId"] = vid
            w = process_watch_ping(user_id=uid, data=payload)
            if w is None:
                self._send_json(400, {"ok": False, "message": "Invalid watch-ping values"})
                return
            if w >= 0.5:
                _bump_epoch(uid)
            if w >= 1.0:
                _bg_exec.submit(train_ready_events, user_id=uid, limit=16)
            self._send_json(200, {"ok": True, "weight": w})
            return

        if path == "/api/recsys/impressions/visible":
            uid = self._require_user()
            if not uid:
                return
            data = self._read_json()
            raw_ids = data.get("event_ids") or []
            if not isinstance(raw_ids, list):
                self._send_json(400, {"ok": False, "message": "Invalid event_ids"})
                return
            event_ids = [int(x) for x in raw_ids[:64] if isinstance(x, (int, str)) and str(x).isdigit()]
            marked = mark_bandit_visible(user_id=uid, event_ids=event_ids)
            self._send_json(200, {"ok": True, "marked": marked})
            return

        if path == "/api/recsys/pref":
            uid = self._require_user()
            if not uid:
                return
            data = self._read_json()
            lvl = str(data.get("intervention_level") or "").strip()
            mode = str(data.get("home_mode") or "").strip()
            has_topic = TOPIC_FOCUS_PREF in data
            has_block_game = BLOCK_HOME_GAME_PREF in data
            if not lvl and not mode and not has_topic and not has_block_game:
                self._send_json(400, {"ok": False, "message": "Missing preference field"})
                return
            if lvl:
                if lvl not in ("explore", "balanced", "focused"):
                    self._send_json(400, {"ok": False, "message": "Invalid intervention_level"})
                    return
                set_pref(uid, "intervention_level", lvl)
            if mode:
                if mode not in ("rcmd", "popular"):
                    self._send_json(400, {"ok": False, "message": "Invalid home_mode"})
                    return
                set_pref(uid, "home_mode", mode)
            if has_topic:
                tf = str(data.get(TOPIC_FOCUS_PREF) or "").strip()
                if tf not in ("", "personal", "minecraft"):
                    self._send_json(400, {"ok": False, "message": "Invalid topic_focus"})
                    return
                set_pref(uid, TOPIC_FOCUS_PREF, tf)
            if has_block_game:
                bg = data.get(BLOCK_HOME_GAME_PREF)
                set_pref(uid, BLOCK_HOME_GAME_PREF, "1" if bg in (True, 1, "1", "true") else "0")
            ep = _bump_epoch(uid)
            cur_lvl = get_pref(uid, "intervention_level", "balanced")
            _bg_exec.submit(_precompute_home, uid, cur_lvl, ep)
            self._send_json(
                200,
                {
                    "ok": True,
                    "intervention_level": cur_lvl,
                    "home_mode": get_pref(uid, "home_mode", "rcmd"),
                    TOPIC_FOCUS_PREF: get_pref(uid, TOPIC_FOCUS_PREF, ""),
                    BLOCK_HOME_GAME_PREF: get_pref(uid, BLOCK_HOME_GAME_PREF, "") == "1",
                },
            )
            return

        if path == "/api/recsys/home-feed":
            uid = self._require_user()
            if not uid:
                return
            data = self._read_json()
            action = str(data.get("action") or "").strip()
            op_id = str(data.get("operation_id") or "").strip()
            if action not in ("initialize", "refresh", "restore") or not op_id:
                self._send_json(400, {"ok": False, "message": "Invalid home-feed action or operation_id"})
                return
            try:
                expected = int(data.get("revision"))
            except (TypeError, ValueError):
                self._send_json(400, {"ok": False, "message": "Invalid revision"})
                return
            status_code, rev = change_home_feed(uid, action, op_id, expected, limit=36)
            if status_code == "conflict":
                self._send_json(409, {"ok": False, "conflict": True, "revision": rev})
                return
            if status_code == "stale":
                self._send_json(200, {"ok": True, "stale": True, "revision": rev})
                return
            if status_code in ("empty", "empty_pool"):
                self._send_json(200, {"ok": True, "empty": True, "revision": rev})
                return
            self._send_json(200, {"ok": True, "revision": rev})
            return

        if path == "/api/recsys/keywords":
            uid = self._require_user()
            if not uid:
                return
            data = self._read_json()
            action = str(data.get("action") or "add").strip()
            kw = str(data.get("keyword") or "").strip()
            if action == "add" and kw:
                for part in [x.strip() for x in kw.replace("，", ",").replace("\n", ",").split(",")]:
                    if part:
                        add_keyword(uid, part)
            elif action == "remove" and kw:
                remove_keyword(uid, kw)
            elif action == "clear_all":
                clear_keywords(uid)
            else:
                self._send_json(400, {"ok": False, "message": "Invalid action or keyword"})
                return
            _bump_epoch(uid)
            self._send_json(200, {"ok": True, "keywords": get_keywords(uid)})
            return

        if path == "/api/recsys/feedback":
            uid = self._require_user()
            if not uid:
                return
            data = self._read_json()
            action = str(data.get("action") or "").strip()
            if action == "undo":
                fb_id = int(data.get("id") or 0)
                if fb_id > 0:
                    remove_feedback(uid, fb_id)
                _bump_epoch(uid)
                self._send_json(200, {"ok": True})
                return
            if action == "reset":
                reset_reco_memory(uid)
                _bump_epoch(uid)
                self._send_json(200, {"ok": True})
                return
            if action == "watched":
                from store import mark_video_watched
                vid = str(data.get("video_id") or data.get("target_key") or "").strip()
                ev_id = int(data.get("event_id") or 0) or None
                ok = mark_video_watched(uid, vid, event_id=ev_id)
                _bump_epoch(uid)
                self._send_json(200, {"ok": ok, "id": 0})
                return
            tt = str(data.get("target_type") or "").strip()
            tk = str(data.get("target_key") or "").strip()
            tl = str(data.get("target_label") or "").strip()
            if tt not in ("video", "author", "genre", "tname") or not tk:
                self._send_json(400, {"ok": False, "message": "Invalid target"})
                return
            if action not in ("dislike", "reduce", "block"):
                self._send_json(400, {"ok": False, "message": "Invalid action"})
                return
            ttl_days = 14 if action == "reduce" else None
            fb_id = apply_feedback(
                user_id=uid,
                target_type=tt,
                target_key=tk,
                action=action,
                target_label=tl,
                ttl_days=ttl_days,
                video_id=str(data.get("video_id") or "").strip(),
                event_id=int(data.get("event_id") or 0) or None,
            )
            _bump_epoch(uid)
            self._send_json(200, {"ok": True, "id": fb_id})
            return

        if path == "/api/recsys/replenish":
            uid = self._require_user()
            if not uid:
                return
            _force_replenish.set()
            _wake_event.set()
            self._send_json(200, {"ok": True})
            return

        if path == "/api/recsys/history/clear":
            uid = self._require_user()
            if not uid:
                return
            clear_nas_history(uid)
            self._send_json(200, {"ok": True})
            return

        if path == "/api/recsys/history/delete":
            uid = self._require_user()
            if not uid:
                return
            data = self._read_json()
            ids: list[str] = []
            if isinstance(data.get("videoIds"), list):
                ids.extend(str(x).strip() for x in data["videoIds"] if str(x).strip())
            if data.get("videoId"):
                ids.append(str(data["videoId"]).strip())
            deleted = delete_nas_history_items(uid, ids)
            self._send_json(200, {"ok": True, "deleted": deleted})
            return

        if path == "/api/recsys/account-state":
            uid = self._require_user()
            if not uid:
                return
            data = self._read_json()
            ephemeral = {
                "authToken",
                "invidiousInstance",
                "materialiousBackendUrl",
                "materialiousAuthToken",
                "rawMasterKey",
                "yt_boot_reload",
            }
            raw_set = data.get("set")
            clean_set = (
                {str(k): str(v) for k, v in raw_set.items() if str(k) not in ephemeral}
                if isinstance(raw_set, dict)
                else None
            )
            raw_rm = data.get("remove")
            clean_rm = (
                [str(k) for k in raw_rm if str(k) not in ephemeral]
                if isinstance(raw_rm, list)
                else None
            )
            patch_user_kv(
                uid,
                set_map=clean_set,
                remove_keys=clean_rm,
                clear=bool(data.get("clear")),
            )
            self._send_json(200, {"ok": True})
            return

        if path == "/favorites":
            uid = _resolve_user_id(self)
            raw = self._read_body().decode("utf-8", errors="ignore")
            if not uid:
                self._send_bytes(401, render_login_required_page().encode("utf-8"), "text/html; charset=utf-8", cors=False)
                return
            form = urllib.parse.parse_qs(raw)
            action = (form.get("action") or [""])[0]
            notice = ""
            fid_redirect = (form.get("folder_id") or [""])[0]
            if action == "create_folder":
                title = (form.get("title") or [""])[0].strip()
                if title:
                    created = create_user_fav_folder(uid, title)
                    fid_redirect = str(created["id"])
                    notice = f"已创建收藏夹：{created['title']}"
            elif action == "delete_folder":
                try:
                    fid_int = int((form.get("folder_id") or ["0"])[0])
                    if delete_user_fav_folder(uid, fid_int):
                        fid_redirect = ""
                        notice = "已删除收藏夹"
                except Exception:
                    pass
            elif action == "remove_item":
                vid = (form.get("video_id") or [""])[0].strip()
                try:
                    fid_int = int((form.get("folder_id") or ["0"])[0])
                    if vid and fid_int > 0:
                        deal_user_fav_resource(uid, vid, None, del_ids=[fid_int])
                        notice = "已移出收藏夹"
                except Exception:
                    pass
            loc = "/favorites"
            qparts = []
            if fid_redirect:
                qparts.append(f"folder_id={urllib.parse.quote(fid_redirect)}")
            if notice:
                qparts.append(f"msg={urllib.parse.quote(notice)}")
            if qparts:
                loc += "?" + "&".join(qparts)
            self.send_response(303)
            self.send_header("Location", loc)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        if path == "/api/recsys/fav-folders":
            uid = self._require_user()
            if not uid:
                return
            data = self._read_json()
            action = str(data.get("action") or "create").strip()
            if action == "delete":
                fid = int(data.get("folder_id") or 0)
                ok = delete_user_fav_folder(uid, fid) if fid > 0 else False
                self._send_json(200, {"ok": ok, "folders": list_user_fav_folders(uid)})
                return
            title = str(data.get("title") or "").strip()
            if not title:
                self._send_json(400, {"ok": False, "message": "收藏夹名称不能为空"})
                return
            folder = create_user_fav_folder(uid, title)
            self._send_json(200, {"ok": True, "folder": folder, "folders": list_user_fav_folders(uid)})
            return

        if path == "/api/recsys/fav-deal":
            uid = self._require_user()
            if not uid:
                return
            data = self._read_json()
            vid = str(data.get("videoId") or data.get("video_id") or "").strip()
            if not vid:
                self._send_json(400, {"ok": False, "message": "Missing videoId"})
                return
            add_ids = [int(x) for x in (data.get("add_ids") or []) if str(x).isdigit()]
            del_ids = [int(x) for x in (data.get("del_ids") or []) if str(x).isdigit()]
            meta = {
                "title": str(data.get("title") or ""),
                "thumbnail": str(data.get("thumbnail") or ""),
                "duration": int(float(data.get("duration") or 0)),
                "author": str(data.get("author") or ""),
                "author_id": str(data.get("authorId") or data.get("author_id") or ""),
            }
            deal_user_fav_resource(uid, vid, meta, add_ids=add_ids, del_ids=del_ids)
            self._send_json(200, {"ok": True, "folders": list_user_fav_folders(uid, video_id=vid)})
            return

        if path == "/api/recsys/favourites":
            uid = self._require_user()
            if not uid:
                return
            data = self._read_json()
            cid = str(data.get("channelId") or "").strip()
            if not cid:
                self._send_json(400, {"ok": False, "message": "Missing channelId"})
                return
            set_user_favourite(uid, cid, bool(data.get("fav")))
            self._send_json(200, {"ok": True, "favourites": list_user_favourites(uid)})
            return

        if path == "/api/recsys/history/upsert":
            uid = self._require_user()
            if not uid:
                return
            data = self._read_json()
            vid = str(data.get("videoId") or data.get("video_id") or "").strip()
            if not vid:
                self._send_json(400, {"ok": False, "message": "Missing videoId"})
                return
            prog_raw = data.get("progress")
            prog_sec = int(float(prog_raw)) if prog_raw is not None else None
            upsert_nas_history_item(
                uid,
                vid,
                title=str(data.get("title") or ""),
                author=str(data.get("author") or ""),
                author_id=str(data.get("authorId") or data.get("author_id") or ""),
                thumbnail=str(data.get("thumbnail") or ""),
                duration=int(float(data.get("lengthSeconds") or data.get("duration") or 0)),
                views=int(float(data.get("viewCount") or data.get("views") or 0)),
                published=int(float(data.get("published") or 0)),
                progress_sec=prog_sec,
            )
            self._send_json(200, {"ok": True})
            return

        if path.startswith("/api/v1/auth/history/"):
            uid = _resolve_user_id(self)
            vid = path.split("/api/v1/auth/history/", 1)[1].split("/", 1)[0]
            body = self._read_body()
            status, headers, raw = _proxy_invidious(self, "POST", self.path, body=body if body else None)
            if 200 <= status < 300 and vid and uid:
                _bg_exec.submit(record_history_confirm, uid, vid)
            self._send_bytes(status, raw, headers.get("Content-Type", "application/json; charset=utf-8"))
            return

        body = self._read_body()
        status, headers, raw = _proxy_invidious(self, "POST", self.path, body=body)
        self._send_bytes(status, raw, headers.get("Content-Type", "application/json; charset=utf-8"))

