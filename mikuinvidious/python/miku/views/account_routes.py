"""Route handlers split from the legacy home view module.

The compatibility namespace is populated after ``home`` has loaded its shared
application and helper dependencies.
"""
from __future__ import annotations

import asyncio
import time

from miku.reco.user_store import get_author_watch_scores
from miku.views import home as _home

for _name, _value in vars(_home).items():
    if not _name.startswith("__"):
        globals()[_name] = _value


_FOLLOW_CACHE: dict[int, tuple[float, list[dict]]] = {}


def _sort_followings_by_watch(users: list[dict], uid: int) -> list[dict]:
    scores = get_author_watch_scores(uid)

    def key(u: dict):
        mid = int(u.get("mid") or 0)
        score, ts = scores.get(mid, (0.0, 0))
        followed_at = int(u.get("mtime") or u.get("created_at") or 0)
        return (-float(score), -int(ts), -followed_at)

    return sorted(users, key=key)


async def _all_followings(cred, mid: int, uid: int) -> list[dict]:
    from miku.api.account import get_followings

    now = time.monotonic()
    cached = _FOLLOW_CACHE.get(uid)
    if cached and now - cached[0] < 300:
        return cached[1]
    users: list[dict] = []
    pn = 1
    while pn <= 20:
        data = await get_followings(cred, mid, pn=pn, ps=50, order_type="")
        batch = (data or {}).get("list") or []
        total = int((data or {}).get("total") or 0)
        users.extend(batch)
        if not batch or len(users) >= total:
            break
        pn += 1
        await asyncio.sleep(0.15)
    _FOLLOW_CACHE[uid] = (now, users)
    return users


@app.route("/following")
@rate_limit(**RATE_LIMITS["normal"])
async def following_view():
    uid = int(session.get("user_id") or 1)
    cred = get_account_cred(user_id=uid)
    order = request.args.get("order", "attention")
    if order not in ("time", "attention"):
        order = "attention"
    tagid = request.args.get("tagid", type=int)
    pn = max(1, request.args.get("i", type=int) or 1)
    ps = 24
    if not cred:
        from miku.reco import list_user_followings

        users = await asyncio.to_thread(list_user_followings, uid, order="attention")
        users = _sort_followings_by_watch(users, uid)
        return await render_template_with_theme(
            "following.html",
            has_cred=True,
            is_local_following=True,
            cred_expired=False,
            users=users,
            tags=[],
            order=order,
            tagid=None,
            page=1,
            total=len(users),
            has_next=False,
        )
    from miku.api.account import get_followings, get_my_mid, get_relation_tags, get_tag_followings

    try:
        mid = await get_my_mid(cred)
        tags_task = get_relation_tags(cred)
        if tagid is not None:
            tags, tag_users = await asyncio.gather(tags_task, get_tag_followings(cred, tagid, pn=pn, ps=ps))
            users = _sort_followings_by_watch(tag_users, uid)
            matched = next((t for t in tags if isinstance(t, dict) and t.get("tagid") == tagid), None)
            total = int((matched or {}).get("count") or len(users))
            has_next = pn * ps < total
        else:
            tags = await tags_task
            if order == "time":
                data = await get_followings(cred, mid, pn=pn, ps=ps, order_type="")
                users = (data or {}).get("list") or []
                total = int((data or {}).get("total") or 0)
                has_next = pn * ps < total
            else:
                all_users = await _all_followings(cred, mid, uid)
                all_users = _sort_followings_by_watch(all_users, uid)
                total = len(all_users)
                users = all_users[(pn - 1) * ps : pn * ps]
                has_next = pn * ps < total
    except ResponseCodeException as exc:
        if exc.code == -101:
            return await render_template_with_theme(
                "following.html",
                has_cred=False,
                cred_expired=True,
                users=[],
                tags=[],
                order=order,
                tagid=tagid,
                page=1,
                total=0,
                has_next=False,
            )
        raise
    return await render_template_with_theme(
        "following.html",
        has_cred=True,
        cred_expired=False,
        users=users,
        tags=tags,
        order=order,
        tagid=tagid,
        page=pn,
        total=total,
        has_next=has_next,
    )


@app.route("/favorites")
@rate_limit(**RATE_LIMITS["normal"])
async def favorites_view():
    from miku.core.keyword_filter import filter_videos

    uid = int(session.get("user_id") or 1)
    cred = get_account_cred(user_id=uid)
    if not cred:
        from miku.reco import list_user_fav_folders, list_user_fav_items

        folders = await asyncio.to_thread(list_user_fav_folders, uid)
        if not folders:
            return await render_template_with_theme(
                "favorites.html",
                has_cred=True,
                cred_expired=False,
                folders=[],
                current_id=0,
                videos=[],
                page=1,
                has_more=False,
            )
        valid_ids = {int(f["id"]) for f in folders}
        req_id = request.args.get("media_id", type=int)
        current_id = req_id if req_id in valid_ids else int(folders[0]["id"])
        pn = max(1, request.args.get("i", type=int) or 1)
        videos, has_more = await asyncio.to_thread(list_user_fav_items, uid, current_id, pn=pn, ps=20)
        videos = filter_videos(videos, user_id=uid)
        return await render_template_with_theme(
            "favorites.html",
            has_cred=True,
            cred_expired=False,
            folders=folders,
            current_id=current_id,
            videos=videos,
            page=pn,
            has_more=has_more,
        )
    from miku.api.account import get_fav_folders, get_fav_resources, get_my_mid

    try:
        mid = await get_my_mid(cred)
        folders = await get_fav_folders(cred, mid)
        if not folders:
            return await render_template_with_theme(
                "favorites.html",
                has_cred=True,
                cred_expired=False,
                folders=[],
                current_id=0,
                videos=[],
                page=1,
                has_more=False,
            )
        current_id = request.args.get("media_id", type=int) or int(folders[0]["id"])
        pn = max(1, request.args.get("i", type=int) or 1)
        res = await get_fav_resources(cred, current_id, pn=pn, ps=20)
    except ResponseCodeException as exc:
        if exc.code == -101:
            return await render_template_with_theme(
                "favorites.html",
                has_cred=False,
                cred_expired=True,
                folders=[],
                current_id=0,
                videos=[],
                page=1,
                has_more=False,
            )
        raise
    medias = (res or {}).get("medias") or []
    has_more = bool((res or {}).get("has_more"))
    videos = []
    for m in medias:
        if not isinstance(m, dict) or not m.get("bvid"):
            continue
        upper = m.get("upper") or {}
        cnt = m.get("cnt_info") or {}
        videos.append(
            {
                "title": m.get("title") or "",
                "bvid": m.get("bvid"),
                "pic": m.get("cover") or "",
                "duration": m.get("duration") or 0,
                "author": upper.get("name") or "",
                "author_id": upper.get("mid") or 0,
                "views": cnt.get("play") or 0,
                "published": m.get("pubtime") or m.get("ctime") or 0,
            }
        )
    videos = filter_videos(videos, user_id=uid)
    return await render_template_with_theme(
        "favorites.html",
        has_cred=True,
        cred_expired=False,
        folders=folders,
        current_id=current_id,
        videos=videos,
        page=pn,
        has_more=has_more,
    )


@app.route("/filters", methods=["GET", "POST"])
async def filters_view():
    from miku.core.keyword_filter import add_keyword, get_keywords, merge_default_keywords, remove_keyword
    from miku.reco import (
        get_pref,
        list_feedback,
        list_recent_profile_watches,
        mute_watch_from_recsys,
        remove_feedback,
        reset_reco_memory,
    )

    uid = int(session.get("user_id") or 1)
    if request.method == "POST":
        form = await request.form
        action = form.get("action", "add")
        kw = form.get("keyword", "")
        if action == "remove":
            remove_keyword(kw, user_id=uid)
        elif action == "merge_defaults":
            merge_default_keywords(user_id=uid)
        elif action == "reco_remove_fb":
            fb_id = form.get("fb_id", type=int)
            if fb_id:
                await asyncio.to_thread(remove_feedback, fb_id, user_id=uid)
        elif action == "reco_mute_watch":
            bv = (form.get("bvid") or "").strip()
            if bv:
                await asyncio.to_thread(mute_watch_from_recsys, bv, True, user_id=uid)
        elif action == "reco_reset":
            await asyncio.to_thread(reset_reco_memory, user_id=uid)
        else:
            for part in re.split(r"[,，\n]+", kw):
                if part.strip():
                    add_keyword(part.strip(), user_id=uid)
        return redirect(url_for("filters_view"))

    reco_fb, reco_watches, reco_level = await asyncio.gather(
        asyncio.to_thread(list_feedback, user_id=uid),
        asyncio.to_thread(list_recent_profile_watches, 10, user_id=uid),
        asyncio.to_thread(get_pref, "intervention_level", "balanced", user_id=uid),
    )
    return await render_template_with_theme(
        "filters.html",
        keywords=get_keywords(user_id=uid),
        reco_feedback=reco_fb,
        reco_watches=reco_watches,
        intervention_level=reco_level,
    )


@app.route("/bili-login", methods=["GET", "POST"])
async def bili_login_view():
    from miku.core.bili_auth import save_manual_cookie

    if int(session.get("user_id") or 1) != 1:
        return await render_template_with_theme(
            "error.html",
            status="无权限",
            desc="仅主账号可管理 NAS 服务端 B 站登录凭证，家庭独立账号无需绑定 B 站即可使用本地收藏、历史与屏蔽词。",
            suggest="返回首页继续浏览。",
        ), 403

    msg = None
    ok = False
    if request.method == "POST":
        form = await request.form
        res = save_manual_cookie(form.get("cookie_text", ""), account_cred)
        ok = bool(res.get("ok"))
        msg = res.get("message")
        if ok:
            return redirect("/following")
    return await render_template_with_theme("bili_login.html", msg=msg, ok=ok)


@app.route("/api/bili-qr/generate")
async def api_bili_qr_generate():
    from miku.core.bili_auth import generate_qr

    if int(session.get("user_id") or 1) != 1:
        return jsonify({"code": -403, "message": "仅主账号可操作"}), 403
    return jsonify(await generate_qr())


@app.route("/api/bili-qr/poll")
async def api_bili_qr_poll():
    from miku.core.bili_auth import poll_qr

    if int(session.get("user_id") or 1) != 1:
        return jsonify({"code": -403, "message": "仅主账号可操作"}), 403
    qrcode_key = request.args.get("qrcode_key", "")
    if not qrcode_key:
        return jsonify({"code": -1, "message": "missing qrcode_key"}), 400
    return jsonify(await poll_qr(qrcode_key, account_cred))


