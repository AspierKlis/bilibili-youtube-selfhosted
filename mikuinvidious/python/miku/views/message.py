# Copyright (c) 2023-2026 MikuInvidious Team
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Message center & private DM routes."""

from __future__ import annotations

import json
import time

from quart import jsonify, request

from miku.api import ResponseCodeException, comment
from miku.api.account import get_my_mid
from miku.api.message import (
    get_at_notifications,
    get_like_notifications,
    get_reply_notifications,
    get_session_messages,
    get_sessions,
    get_unread_counts,
    get_user_cards,
    send_private_message,
    update_session_ack,
)
from miku.core.csrf import validate_csrf_token
from miku.core.rate_limit import RATE_LIMITS, rate_limit
from miku.state import app, get_account_cred, render_template_with_theme


def _parse_dm_content(raw_content: str, msg_type: int) -> str:
    if not raw_content:
        return ""
    try:
        obj = json.loads(raw_content)
        if isinstance(obj, dict):
            if "content" in obj:
                return str(obj["content"])
            if "title" in obj:
                return str(obj["title"])
            if "url" in obj:
                return f"[图片] {obj['url']}"
    except Exception:
        pass
    if msg_type == 2:
        return "[图片]"
    return str(raw_content)


@app.route("/messages")
@rate_limit(**RATE_LIMITS["normal"])
async def messages_view():
    cred = get_account_cred()
    tab = request.args.get("tab", "reply")
    if tab not in ("reply", "like", "at", "dm"):
        tab = "reply"
    talker_id = request.args.get("talker_id", type=int) or 0
    if not cred:
        return await render_template_with_theme(
            "messages.html",
            has_cred=False,
            cred_expired=False,
            tab=tab,
            unread={},
            items=[],
            sessions=[],
            dm_messages=[],
            talker_id=0,
            talker_info={},
            my_mid=0,
        )

    try:
        my_mid = await get_my_mid(cred)
        unread = await get_unread_counts(cred)
        items: list[dict] = []
        sessions: list[dict] = []
        dm_messages: list[dict] = []
        talker_info: dict = {}

        if tab == "reply":
            data = await get_reply_notifications(cred)
            items = data.get("items") or []
        elif tab == "like":
            data = await get_like_notifications(cred)
            total_obj = data.get("total") or {}
            items = total_obj.get("items") or []
        elif tab == "at":
            data = await get_at_notifications(cred)
            items = data.get("items") or []
        elif tab == "dm":
            sdata = await get_sessions(cred)
            raw_sessions = sdata.get("session_list") or []
            talker_ids = [int(s["talker_id"]) for s in raw_sessions if isinstance(s, dict) and s.get("talker_id")]
            if talker_id and talker_id not in talker_ids:
                talker_ids.append(talker_id)
            cards = await get_user_cards(cred, talker_ids)
            for s in raw_sessions:
                if not isinstance(s, dict):
                    continue
                tid = int(s.get("talker_id") or 0)
                if not tid:
                    continue
                acct = s.get("account_info") or {}
                card = cards.get(tid) or {}
                last_msg = s.get("last_msg") or {}
                sessions.append(
                    {
                        "talker_id": tid,
                        "name": card.get("name") or acct.get("name") or f"UID {tid}",
                        "face": card.get("face") or acct.get("pic_url") or "",
                        "unread_count": int(s.get("unread_count") or 0),
                        "last_text": _parse_dm_content(
                            last_msg.get("content") or "",
                            int(last_msg.get("msg_type") or 1),
                        ),
                        "last_ts": int(last_msg.get("timestamp") or 0),
                    }
                )
            if not talker_id and sessions:
                talker_id = sessions[0]["talker_id"]
            if talker_id:
                talker_info = cards.get(talker_id) or {"mid": talker_id, "name": f"UID {talker_id}", "face": ""}
                mdata = await get_session_messages(cred, talker_id)
                raw_msgs = mdata.get("messages") or []
                for m in reversed(raw_msgs):
                    if not isinstance(m, dict):
                        continue
                    dm_messages.append(
                        {
                            "sender_uid": int(m.get("sender_uid") or 0),
                            "receiver_id": int(m.get("receiver_id") or 0),
                            "text": _parse_dm_content(m.get("content") or "", int(m.get("msg_type") or 1)),
                            "timestamp": int(m.get("timestamp") or 0),
                            "msg_seqno": int(m.get("msg_seqno") or 0),
                            "is_self": int(m.get("sender_uid") or 0) == my_mid,
                        }
                    )
                max_seq = max((m["msg_seqno"] for m in dm_messages), default=0)
                if max_seq > 0:
                    try:
                        await update_session_ack(cred, talker_id, max_seq)
                    except Exception:
                        pass

        return await render_template_with_theme(
            "messages.html",
            has_cred=True,
            cred_expired=False,
            tab=tab,
            unread=unread,
            items=items,
            sessions=sessions,
            dm_messages=dm_messages,
            talker_id=talker_id,
            talker_info=talker_info,
            my_mid=my_mid,
        )
    except ResponseCodeException as exc:
        if exc.code == -101:
            return await render_template_with_theme(
                "messages.html",
                has_cred=False,
                cred_expired=True,
                tab=tab,
                unread={},
                items=[],
                sessions=[],
                dm_messages=[],
                talker_id=0,
                talker_info={},
                my_mid=0,
            )
        raise


_UNREAD_CACHE: dict[str, tuple[float, dict]] = {}
_UNREAD_TTL = 30.0


@app.route("/api/account/messages/unread")
@rate_limit(**RATE_LIMITS["normal"])
async def api_account_messages_unread():
    cred = get_account_cred()
    if not cred:
        return jsonify({"ok": False, "unread": {"total": 0}})
    uid = str(getattr(cred, "dedeuserid", "") or "default")
    now = time.monotonic()
    cached = _UNREAD_CACHE.get(uid)
    if cached and (now - cached[0]) < _UNREAD_TTL:
        return jsonify({"ok": True, "unread": cached[1]})
    try:
        unread = await get_unread_counts(cred)
        _UNREAD_CACHE[uid] = (now, unread)
        return jsonify({"ok": True, "unread": unread})
    except ResponseCodeException as exc:
        if exc.code == -101:
            _UNREAD_CACHE.pop(uid, None)
            return jsonify({"ok": False, "expired": True, "unread": {"total": 0}})
        return jsonify({"ok": False, "message": exc.msg, "unread": {"total": 0}})
    except Exception:
        return jsonify({"ok": False, "unread": {"total": 0}})


@app.route("/api/account/messages/reply", methods=["POST"])
@rate_limit(**RATE_LIMITS["normal"])
async def api_account_messages_reply():
    token = request.headers.get("X-CSRF-Token") or ""
    if not await validate_csrf_token(token):
        return jsonify({"ok": False, "message": "Invalid CSRF token"}), 403
    cred = get_account_cred()
    if not cred:
        return jsonify({"ok": False, "message": "请先绑定 B 站账号"}), 401
    data = await request.get_json(silent=True) or {}
    oid = data.get("oid")
    ctype = int(data.get("type") or 1)
    root = int(data.get("root") or 0)
    parent = int(data.get("parent") or 0)
    message = (data.get("message") or "").strip()
    if not oid or not message:
        return jsonify({"ok": False, "message": "参数不完整"}), 400
    try:
        res = await comment.add_comment(
            int(oid),
            message,
            cred,
            type_=ctype,
            root=root or None,
            parent=parent or None,
        )
        return jsonify({"ok": True, "reply": res.get("reply") or res})
    except ResponseCodeException as exc:
        return jsonify({"ok": False, "code": exc.code, "message": exc.msg}), 400
    except Exception as exc:
        return jsonify({"ok": False, "message": str(exc)}), 500


@app.route("/api/account/dm/send", methods=["POST"])
@rate_limit(**RATE_LIMITS["normal"])
async def api_account_dm_send():
    token = request.headers.get("X-CSRF-Token") or ""
    if not await validate_csrf_token(token):
        return jsonify({"ok": False, "message": "Invalid CSRF token"}), 403
    cred = get_account_cred()
    if not cred:
        return jsonify({"ok": False, "message": "请先绑定 B 站账号"}), 401
    data = await request.get_json(silent=True) or {}
    receiver_id = data.get("receiver_id")
    content = (data.get("content") or "").strip()
    if not receiver_id or not content:
        return jsonify({"ok": False, "message": "接收者或内容不能为空"}), 400
    try:
        my_mid = await get_my_mid(cred)
        res = await send_private_message(cred, my_mid, int(receiver_id), content)
        return jsonify({"ok": True, "data": res})
    except ResponseCodeException as exc:
        return jsonify({"ok": False, "code": exc.code, "message": exc.msg}), 400
    except Exception as exc:
        return jsonify({"ok": False, "message": str(exc)}), 500
