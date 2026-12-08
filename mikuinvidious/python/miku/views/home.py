# Copyright (c) 2023-2026 MikuInvidious Team
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
import random
import re
from urllib.parse import urlparse

from quart import Response, g, jsonify, redirect, request, session, url_for

import miku.media.transformers as transformers
from miku.api import ResponseCodeException, homepage, search, video, video_zone
from miku.api.exceptions import NetworkException, is_risk_error
from miku.core.csrf import csrf_protect
from miku.core.rate_limit import RATE_LIMITS, ip_family_key, rate_limit
from miku.media.b23_resolver import extract_b23_or_bili_url, resolve_b23_target
from miku.state import (
    account_cred,
    app,
    appredis,
    cache_get,
    cache_get_stale,
    cache_minutes,
    cache_set,
    get_account_cred,
    render_template_with_theme,
)


@app.route("/licenses")
async def static_licenses_view():
    return await render_template_with_theme("licenses.html")


@app.route("/")
@rate_limit(**RATE_LIMITS["normal"])
async def home_view():
    from miku.core.keyword_filter import filter_videos, get_keywords

    tab = request.args.get("tab", "rcmd")
    if tab not in ("rcmd", "popular"):
        tab = "rcmd"
    refresh = request.args.get("refresh") in ("1", "true")
    fresh_idx = request.args.get("fresh_idx", type=int) or 1
    pn = max(1, request.args.get("pn", type=int) or 1)
    uid = int(session.get("user_id") or 1)
    has_cred = bool(get_account_cred(user_id=uid))

    if tab == "rcmd":
        from miku.reco.home_feed import read_home_feed

        if refresh or request.args.get("undo") in ("1", "true"):
            return redirect("/?tab=rcmd")

        processed_videos, reco_meta, has_prev_feed, feed_revision = await asyncio.to_thread(
            read_home_feed, uid
        )
        message = "" if processed_videos else "暂无符合条件的未推荐视频，可以稍后换一换。"
        html = await render_template_with_theme(
            "home.html",
            videos=processed_videos,
            tab=tab,
            pn=pn,
            fresh_idx=fresh_idx,
            has_cred=has_cred,
            kw_count=len(get_keywords(user_id=uid)),
            hidden_count=reco_meta.get("hidden_count", 0),
            intervention_level=reco_meta.get("intervention_level", "balanced"),
            reco_pool_count=reco_meta.get("pool_count", 0),
            has_reco_profile=reco_meta.get("has_profile", False),
            message=message,
            has_prev_feed=has_prev_feed,
            feed_revision=feed_revision,
        )
        return Response(
            html,
            status=200,
            content_type="text/html",
            headers={"X-Cache": "LOCAL", "Cache-Control": "private, no-cache"},
        )

    cache_ttl = cache_minutes("home_minutes") * 60
    cache_hit = False
    api_res = None
    cache_key = f"home:popular:{pn}"
    if cache_ttl > 0 and not refresh:
        data = await cache_get(cache_key, cache_ttl)
        if isinstance(data, dict) and isinstance(data.get("payload"), (dict, list)):
            api_res = data["payload"]
            cache_hit = True
    if not cache_hit:
        try:
            api_res = await homepage.get_popular_videos(pn=pn, ps=40)
        except Exception:
            if cache_ttl > 0:
                stale_data, is_stale = await cache_get_stale(cache_key, cache_ttl)
                if is_stale and isinstance(stale_data, dict) and isinstance(stale_data.get("payload"), (dict, list)):
                    api_res = stale_data["payload"]
                    cache_hit = "STALE"
            if cache_hit != "STALE":
                raise
        if cache_hit != "STALE" and cache_ttl > 0 and isinstance(api_res, (dict, list)):
            raw_probe = api_res.get("list") if isinstance(api_res, dict) else api_res
            if isinstance(raw_probe, list) and raw_probe:
                await cache_set(cache_key, {"payload": api_res}, cache_ttl)
    processed_videos = []
    raw_list = []
    if isinstance(api_res, dict):
        raw_list = api_res.get("list") or []
    elif isinstance(api_res, list):
        raw_list = api_res
    for v in raw_list:
        card = transformers.transform_video_card(v)
        if card:
            processed_videos.append(card)
    before_count = len(processed_videos)
    processed_videos = filter_videos(processed_videos, user_id=uid)
    hidden_count = before_count - len(processed_videos)
    html = await render_template_with_theme(
        "home.html",
        videos=processed_videos,
        tab=tab,
        pn=pn,
        fresh_idx=fresh_idx,
        has_cred=has_cred,
        kw_count=len(get_keywords(user_id=uid)),
        hidden_count=hidden_count,
    )
    if cache_ttl > 0:
        return Response(
            html,
            status=200,
            content_type="text/html",
            headers={"X-Cache": "STALE" if cache_hit == "STALE" else ("HIT" if cache_hit else "MISS")},
        )
    return html














@app.route("/vv/<zid>")
@app.route("/vv/<zid>/")
@rate_limit(**RATE_LIMITS["normal"], key_func=ip_family_key("zone"))
async def zone_id_view(zid):
    from miku.core.keyword_filter import filter_videos

    pn = request.args.get("i") or 1
    info = await video_zone.get_zone_new_videos(zid, pn)
    if isinstance(info, dict) and isinstance(info.get("archives"), list):
        info["archives"] = filter_videos(info["archives"])
    return await render_template_with_theme("zone.html", info=info)


@app.route("/search")
@rate_limit(**RATE_LIMITS["search"])
async def search_view():
    from miku.core.keyword_filter import matches_blocked

    q = request.args.get("q")
    i = request.args.get("i") or 1
    if not q:
        return await render_template_with_theme(
            "error.html",
            status="Search failed",
            desc="No search keyword provided.",
            suggest="Please enter a search keyword and try again.",
        ), 400
    if matches_blocked(q):
        return await render_template_with_theme(
            "search.html",
            q=q,
            sinfo={"numResults": 0, "numPages": 0, "page": 1},
            rs=[],
            sort=request.args.get("sort"),
        )

    # URL Jump logic
    b23_link = extract_b23_or_bili_url(q)
    b23_host = (urlparse(b23_link).hostname or "").lower() if b23_link else ""
    if b23_host == "b23.tv" or b23_host.endswith(".b23.tv"):
        res = await resolve_b23_target(q)
        if res.get("status") == "ok" and res.get("local_path"):
            return redirect(res["local_path"])

    # 1. Video (BV/av)
    m = re.search(r"(BV[a-zA-Z0-9]{10}|av\d+)", q, re.I)
    if m:
        return redirect(url_for("video_view", vid=m.group(0)))

    # 2. Article (cv/opus)
    m = re.search(r"cv(\d+)", q, re.I)
    if m:
        return redirect(url_for("read_view", cid=f"cv{m.group(1)}"))

    m = re.search(r"opus(\d+)", q, re.I)
    if m:
        return redirect(url_for("opus_view", cid=m.group(1)))

    m = re.search(r"bilibili\.com/read/mobile/(\d+)", q, re.I)
    if m:
        return redirect(url_for("read_view", cid=f"cv{m.group(1)}"))

    m = re.search(r"bilibili\.com/opus/(\d+)", q, re.I)
    if m:
        return redirect(url_for("opus_view", cid=m.group(1)))

    # 3. Live
    m = re.search(r"live\.bilibili\.com/(\d+)", q)
    if m:
        return redirect(url_for("live_room_view", room_id=m.group(1)))

    # 4. Space / Author
    m = re.search(r"space\.bilibili\.com/(\d+)", q)
    if m:
        return redirect(url_for("space_view", mid=m.group(1)))

    order_map = {
        "rank": search.OrderVideo.TOTALRANK,
        "click": search.OrderVideo.CLICK,
        "pubdate": search.OrderVideo.PUBDATE,
        "dm": search.OrderVideo.DM,
        "stow": search.OrderVideo.STOW,
        "scores": search.OrderVideo.SCORES,
        "attention": search.OrderArticle.ATTENTION,
        "fans": search.OrderUser.FANS,
        "level": search.OrderUser.LEVEL,
    }
    if request.args.get("t") == "article":
        search_type, tmpl = search.SearchObjectType.ARTICLE, "search_article.html"
    elif request.args.get("t") == "user":
        search_type, tmpl = search.SearchObjectType.USER, "search_user.html"
    elif request.args.get("t") == "live":
        search_type, tmpl = search.SearchObjectType.LIVE, "search.html"
    else:
        search_type, tmpl = search.SearchObjectType.VIDEO, "search.html"

    sort_param = request.args.get("sort") or ""
    page_num = max(1, int(i or 1))
    uid = int(session.get("user_id") or 1)
    if search_type == search.SearchObjectType.VIDEO and sort_param in ("", "rank") and page_num <= 5:
        from miku.core.keyword_filter import filter_videos
        from miku.core.search_rerank import search_grouped_rrf

        rrf_sinfo, rrf_results, grouped = await search_grouped_rrf(q, page=page_num, page_size=42)
        grouped = dict(grouped or {})
        rrf_results = filter_videos(rrf_results, user_id=uid)
        if grouped.get("creator_videos"):
            grouped["creator_videos"] = filter_videos(grouped["creator_videos"], user_id=uid)
        if grouped.get("clip_videos"):
            grouped["clip_videos"] = filter_videos(grouped["clip_videos"], user_id=uid)
        has_grouped = bool(
            grouped.get("users")
            or grouped.get("bangumi")
            or grouped.get("ft")
            or grouped.get("creator_videos")
            or grouped.get("clip_videos")
        )
        if rrf_results or has_grouped:
            return await render_template_with_theme(
                tmpl,
                q=q,
                sinfo=rrf_sinfo,
                rs=rrf_results,
                grouped=grouped if page_num == 1 else {},
                sort=sort_param or None,
            )

    try:
        sinfo = await search.search_by_type(
            q, page=i, search_type=search_type, order_type=order_map.get(sort_param)
        )
    except (NetworkException, ResponseCodeException) as exc:
        if not is_risk_error(exc) and getattr(exc, "code", None) != 412:
            raise
        sinfo = None
    # Bilibili's search endpoint is subject to risk control (HTTP 412 / v_voucher)
    # that can return `{'v_voucher': ...}` instead of a proper result dict. The
    # templates assume `page`/`numPages`/`numResults`/`result` exist, so normalise
    # any unexpected/empty payload to a safe shape to avoid a 500 error page.
    if not isinstance(sinfo, dict) or "result" not in sinfo or "page" not in sinfo:
        _try_page = sinfo.get("page") if isinstance(sinfo, dict) else None
        sinfo = {
            "result": {"live_room": []} if search_type == search.SearchObjectType.LIVE else [],
            "page": _try_page if isinstance(_try_page, int) else 0,
            "numPages": 0,
            "numResults": 0,
        }
    results = []
    if search_type == search.SearchObjectType.VIDEO:
        for item in sinfo.get("result", []):
            item_type = str(item.get("type") or "")
            if item_type in ("ketang", "pugv") or item_type.startswith("video_ad") or not item.get("bvid"):
                continue
            card = transformers.transform_video_card(item)
            if card:
                results.append(card)
    elif search_type == search.SearchObjectType.LIVE:
        for item in sinfo.get("result", {}).get("live_room", []):
            card = transformers.transform_live_card(item)
            if card:
                results.append(card)
    elif search_type == search.SearchObjectType.ARTICLE:
        for item in sinfo.get("result", []):
            card = transformers.transform_article_card(item)
            if card:
                results.append(card)
        art_ttl = cache_minutes("article_minutes") * 60
        if art_ttl > 0 and results:
            cards_with_id = [card for card in results if card.get("id")]
            if cards_with_id:
                cached_maps = await asyncio.gather(
                    *(cache_get(f"cv:opus:{card['id']}", art_ttl) for card in cards_with_id),
                    return_exceptions=True,
                )
                for card, cached_map in zip(cards_with_id, cached_maps, strict=True):
                    mapped = cached_map.get("opus_id") if isinstance(cached_map, dict) else None
                    if isinstance(mapped, str) and mapped.isdigit():
                        card["opus_id"] = mapped
    elif search_type == search.SearchObjectType.USER:
        for item in sinfo.get("result", []):
            card = transformers.transform_user_card(item)
            if card:
                results.append(card)
    else:
        results = sinfo.get("result", [])
    from miku.core.keyword_filter import filter_videos

    if isinstance(results, list):
        results = filter_videos(results)
    return await render_template_with_theme(tmpl, q=q, sinfo=sinfo, rs=results, sort=request.args.get("sort"))












@app.route("/convert", methods=["GET", "POST"])
@rate_limit(**RATE_LIMITS["normal"])
@csrf_protect()
async def convert_view():
    url = request.args.get("url") or request.args.get("q") or ""
    result = None
    error = None

    if request.method == "POST":
        form = await request.form
        url = form.get("url", "").strip()
        if not url:
            error = "Please provide a Bilibili or b23.tv link"
        else:
            result = await resolve_b23_target(url)
            if result.get("status") == "error":
                error = result.get("error", "Failed to resolve URL")

    return await render_template_with_theme(
        "convert.html",
        url=url,
        result=result,
        error=error,
    )


@app.route("/api/convert", methods=["POST"])
@rate_limit(**RATE_LIMITS["normal"])
@csrf_protect()
async def api_convert():
    try:
        data = await request.get_json()
    except Exception:
        data = None

    if not isinstance(data, dict) or not str(data.get("url", "")).strip():
        return (
            jsonify(
                {
                    "status": "error",
                    "original": "",
                    "target_url": "",
                    "clean_url": "",
                    "local_path": "",
                    "type": "",
                    "id": "",
                    "error": "Missing or invalid 'url' parameter",
                }
            ),
            400,
        )

    url = str(data.get("url", "")).strip()
    result = await resolve_b23_target(url)
    if result.get("status") == "error":
        return jsonify(result), 400

    return jsonify(result), 200












__all__ = [
    "home_view",
    "zone_id_view",
    "search_view",
    "history_view",
    "convert_view",
    "api_convert",
    "static_licenses_view",
    "resolve_b23_target",
]


# Route modules are imported after shared helpers and the Quart app exist.
from miku.views.account_routes import (
    api_bili_qr_generate,
    api_bili_qr_poll,
    bili_login_view,
    favorites_view,
    filters_view,
    following_view,
)
from miku.views.recsys_routes import (
    api_local_follow,
    api_recsys_feedback,
    api_recsys_history_delete,
    api_recsys_impressions_visible,
    api_recsys_pref,
    api_recsys_status,
    api_recsys_watch_ping,
    api_recsys_watch_resume,
    history_clear_view,
    history_view,
)
