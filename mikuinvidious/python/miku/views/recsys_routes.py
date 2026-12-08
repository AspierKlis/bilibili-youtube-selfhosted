"""Route handlers split from the legacy home view module.

The compatibility namespace is populated after ``home`` has loaded its shared
application and helper dependencies.
"""
from __future__ import annotations

from miku.views import home as _home

for _name, _value in vars(_home).items():
    if not _name.startswith("__"):
        globals()[_name] = _value


@app.route("/history")
async def history_view():
    from miku.reco import list_user_watch_history

    uid = int(session.get("user_id") or 1)
    items = await asyncio.to_thread(list_user_watch_history, 80, user_id=uid)
    if items:
        videos = []
        for it in items:
            if not isinstance(it, dict) or not it.get("bvid"):
                continue
            dur = it.get("duration")
            if isinstance(dur, int) and dur > 0:
                h, rem = divmod(dur, 3600)
                m, s = divmod(rem, 60)
                dur_str = f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"
            else:
                dur_str = dur or ""
            videos.append(
                {
                    "title": it.get("title") or it["bvid"],
                    "bvid": it["bvid"],
                    "pic": it.get("pic") or "",
                    "duration": dur_str,
                    "author": it.get("author") or "",
                    "author_id": it.get("author_id") or 0,
                    "views": it.get("views") or 0,
                    "published": it.get("published") or 0,
                }
            )
        return await render_template_with_theme("home.html", videos=videos, tab="history", title="Browsing history")

    return await render_template_with_theme(
        "home.html",
        videos=[],
        tab="history",
        title="Browsing history",
        message="暂无当前账号的观看历史（仅保存在 NAS 本地，各家庭账号完全隔离，不同步给 B 站）。",
    )


@app.route("/history/clear", methods=["POST"])
@csrf_protect()
async def history_clear_view():
    from miku.reco import clear_user_watch_history

    uid = int(session.get("user_id") or 1)
    await asyncio.to_thread(clear_user_watch_history, user_id=uid)
    return redirect("/history")


@app.route("/api/recsys/history/delete", methods=["POST"])
@rate_limit(**RATE_LIMITS["normal"])
@csrf_protect()
async def api_recsys_history_delete():
    from miku.reco import delete_user_watch_history_item

    uid = int(session.get("user_id") or 1)
    data = await request.get_json(silent=True) or {}
    bvid = str(data.get("bvid") or "").strip()
    if not bvid:
        return jsonify({"ok": False, "message": "Invalid bvid"}), 400
    ok = await asyncio.to_thread(delete_user_watch_history_item, bvid, user_id=uid)
    return jsonify({"ok": ok})


@app.route("/api/recsys/watch-resume")
@rate_limit(**RATE_LIMITS["normal"])
async def api_recsys_watch_resume():
    from miku.reco import get_watch_resume

    uid = int(session.get("user_id") or 1)
    bvid = (request.args.get("bvid") or "").strip()
    if not bvid:
        return jsonify({"ok": False, "resume_sec": 0}), 400
    try:
        page = max(1, int(request.args.get("p") or 1))
    except (TypeError, ValueError):
        page = 1
    sec = await asyncio.to_thread(get_watch_resume, bvid, page=page, user_id=uid)
    return jsonify({"ok": True, "resume_sec": sec, "p": page})


@app.route("/api/local/follow", methods=["POST"])
@rate_limit(**RATE_LIMITS["normal"])
@csrf_protect()
async def api_local_follow():
    from miku.reco import toggle_user_following

    uid = int(session.get("user_id") or 1)
    data = await request.get_json(silent=True) or {}
    mid = int(data.get("mid") or 0)
    if mid <= 0:
        return jsonify({"ok": False, "message": "Invalid mid"}), 400
    follow = bool(data.get("follow", True))
    following = await asyncio.to_thread(
        toggle_user_following,
        uid,
        mid,
        uname=str(data.get("uname") or ""),
        face=str(data.get("face") or ""),
        sign=str(data.get("sign") or ""),
        follow=follow,
    )
    return jsonify({"ok": True, "following": following})


@app.route("/api/recsys/watch-ping", methods=["POST"])
@rate_limit(**RATE_LIMITS["normal"])
async def api_recsys_watch_ping():
    from miku.core.csrf import validate_csrf_token
    from miku.reco import process_watch_ping, train_ready_events

    try:
        data = await request.get_json(force=True)
    except Exception:
        data = None
    if not isinstance(data, dict):
        return jsonify({"ok": False, "message": "Invalid JSON"}), 400

    token = request.headers.get("X-CSRF-Token") or str(data.get("csrf_token") or "")
    if not await validate_csrf_token(token):
        return jsonify({"ok": False, "message": "Invalid CSRF token"}), 403

    uid = int(session.get("user_id") or 1)
    bvid = str(data.get("bvid") or "").strip()
    if not bvid or not bvid.startswith("BV"):
        return jsonify({"ok": False, "message": "Invalid bvid"}), 400
    payload = dict(data)
    payload["bvid"] = bvid
    weight = await asyncio.to_thread(process_watch_ping, user_id=uid, data=payload)
    if weight is None:
        return jsonify({"ok": False, "message": "Invalid watch-ping values"}), 400
    if weight >= 1.0:
        await asyncio.to_thread(train_ready_events, user_id=uid, limit=16)
    return jsonify({"ok": True, "weight": weight})


@app.route("/api/recsys/impressions/visible", methods=["POST"])
@rate_limit(**RATE_LIMITS["normal"])
async def api_recsys_impressions_visible():
    from miku.core.csrf import validate_csrf_token
    from miku.reco import mark_bandit_visible

    try:
        data = await request.get_json(force=True)
    except Exception:
        data = None
    if not isinstance(data, dict):
        return jsonify({"ok": False, "message": "Invalid JSON"}), 400

    token = request.headers.get("X-CSRF-Token") or str(data.get("csrf_token") or "")
    if not await validate_csrf_token(token):
        return jsonify({"ok": False, "message": "Invalid CSRF token"}), 403

    uid = int(session.get("user_id") or 1)
    raw_ids = data.get("event_ids") or []
    if not isinstance(raw_ids, list):
        return jsonify({"ok": False, "message": "Invalid event_ids"}), 400
    event_ids = [int(x) for x in raw_ids[:64] if isinstance(x, (int, str)) and str(x).isdigit()]
    marked = await asyncio.to_thread(mark_bandit_visible, user_id=uid, event_ids=event_ids)
    return jsonify({"ok": True, "marked": marked})


@app.route("/api/recsys/home-feed", methods=["POST"])
@rate_limit(**RATE_LIMITS["normal"])
@csrf_protect()
async def api_recsys_home_feed():
    from miku.reco.home_feed import change_home_feed

    data = await request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"ok": False, "message": "Invalid request"}), 400

    action = data.get("action")
    revision = data.get("revision")
    operation_id = data.get("operation_id")
    if (
        action not in ("refresh", "restore")
        or type(revision) is not int
        or not 0 <= revision < (1 << 63)
        or not isinstance(operation_id, str)
        or re.fullmatch(r"[a-f0-9]{32}", operation_id) is None
    ):
        return jsonify({"ok": False, "message": "Invalid request"}), 400

    uid = int(session.get("user_id") or 1)
    status, revision = await asyncio.to_thread(change_home_feed, uid, action, operation_id, revision)
    if status == "empty":
        return jsonify({"ok": False, "message": "No previous batch", "revision": revision}), 409
    if status == "conflict":
        return jsonify({"ok": False, "message": "Request ID already used", "revision": revision}), 409
    return jsonify({"ok": True, "revision": revision, "stale": status == "stale"})


@app.route("/api/recsys/pref", methods=["POST"])
@rate_limit(**RATE_LIMITS["normal"])
@csrf_protect()
async def api_recsys_pref():
    from miku.reco import set_pref
    from miku.reco.topic_focus import PERSONAL_TOPIC_FOCUS, TOPIC_FOCUS_PREF

    uid = int(session.get("user_id") or 1)
    try:
        data = await request.get_json()
    except Exception:
        data = None
    if not isinstance(data, dict):
        return jsonify({"ok": False, "message": "Invalid preference"}), 400
    if TOPIC_FOCUS_PREF in data:
        focus = data[TOPIC_FOCUS_PREF]
        if focus not in ("", PERSONAL_TOPIC_FOCUS):
            return jsonify({"ok": False, "message": "Invalid topic focus"}), 400
        await asyncio.to_thread(set_pref, TOPIC_FOCUS_PREF, focus, user_id=uid)
        return jsonify({"ok": True, TOPIC_FOCUS_PREF: focus})
    level = str(data.get("intervention_level") or "").strip()
    if level not in ("explore", "balanced", "focused"):
        return jsonify({"ok": False, "message": "Invalid level"}), 400
    await asyncio.to_thread(set_pref, "intervention_level", level, user_id=uid)
    return jsonify({"ok": True, "intervention_level": level})


@app.route("/api/recsys/feedback", methods=["POST"])
@rate_limit(**RATE_LIMITS["normal"])
@csrf_protect()
async def api_recsys_feedback():
    from miku.reco import mark_video_watched, remove_feedback, reset_reco_memory
    from miku.reco.service import apply_feedback

    uid = int(session.get("user_id") or 1)
    try:
        data = await request.get_json()
    except Exception:
        data = None
    if not isinstance(data, dict):
        return jsonify({"ok": False, "message": "Invalid JSON"}), 400

    action = str(data.get("action") or "").strip()
    if action == "undo":
        fb_id = int(data.get("id") or 0)
        if fb_id > 0:
            await asyncio.to_thread(remove_feedback, fb_id, user_id=uid)
        return jsonify({"ok": True})
    if action == "reset":
        await asyncio.to_thread(reset_reco_memory, user_id=uid)
        return jsonify({"ok": True})
    if action == "watched":
        bvid = str(data.get("bvid") or data.get("target_key") or "").strip()
        event_id = int(data.get("event_id") or 0) or None
        ok = await asyncio.to_thread(mark_video_watched, bvid, user_id=uid, event_id=event_id)
        return jsonify({"ok": ok, "id": 0})

    target_type = str(data.get("target_type") or "").strip()
    target_key = str(data.get("target_key") or "").strip()
    target_label = str(data.get("target_label") or "").strip()
    if target_type not in ("video", "author", "tname") or not target_key:
        return jsonify({"ok": False, "message": "Invalid target"}), 400
    if action not in ("dislike", "reduce", "block"):
        return jsonify({"ok": False, "message": "Invalid action"}), 400

    ttl_days = 30 if action == "reduce" else None
    fb_id = await asyncio.to_thread(
        apply_feedback,
        user_id=uid,
        target_type=target_type,
        target_key=target_key,
        action=action,
        target_label=target_label,
        ttl_days=ttl_days,
        bvid=str(data.get("bvid") or "").strip(),
        event_id=int(data.get("event_id") or 0) or None,
    )
    return jsonify({"ok": True, "id": fb_id})


@app.route("/api/recsys/status")
@rate_limit(**RATE_LIMITS["normal"])
async def api_recsys_status():
    from miku.reco import check_vw_health, get_reco_stats

    uid = int(session.get("user_id") or 1)
    stats, vw = await asyncio.gather(
        asyncio.to_thread(get_reco_stats, user_id=uid),
        check_vw_health(user_id=uid),
    )
    return jsonify({"ok": True, **stats, **vw})


