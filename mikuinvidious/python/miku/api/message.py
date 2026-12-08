# Copyright (c) 2023-2026 MikuInvidious Team
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Bilibili message center & private DM API wrappers."""

from __future__ import annotations

import asyncio
import json
import time
import uuid

from .client import Api, build_chrome_headers
from .exceptions import ArgsException

__all__ = [
    "get_at_notifications",
    "get_like_notifications",
    "get_reply_notifications",
    "get_session_messages",
    "get_sessions",
    "get_unread_counts",
    "get_user_cards",
    "send_private_message",
    "update_session_ack",
]

_MSG_ORIGIN = "https://message.bilibili.com"
_MSG_REFERER = "https://message.bilibili.com/"


def _msg_headers() -> dict[str, str]:
    return build_chrome_headers(origin=_MSG_ORIGIN, referer=_MSG_REFERER)


async def get_unread_counts(credential) -> dict:
    feed_api = Api(
        "https://api.bilibili.com/x/msgfeed/unread",
        "GET",
        verify=True,
        headers=_msg_headers(),
        credential=credential,
    )
    feed_api.params = {"build": 0, "mobi_app": "web"}

    dm_api = Api(
        "https://api.vc.bilibili.com/session_svr/v1/session_svr/single_unread",
        "GET",
        verify=True,
        headers=_msg_headers(),
        credential=credential,
    )
    dm_api.params = {"unread_type": 0, "show_unfollow_list": 1, "build": 0, "mobi_app": "web"}

    feed_res, dm_res = await asyncio.gather(feed_api.result, dm_api.result, return_exceptions=True)
    feed = feed_res if isinstance(feed_res, dict) else {}
    dm = dm_res if isinstance(dm_res, dict) else {}

    reply = int(feed.get("reply") or 0)
    like = int(feed.get("like") or 0)
    at = int(feed.get("at") or 0)
    sys_msg = int(feed.get("sys_msg") or 0)
    dm_count = int(dm.get("unfollow_unread") or 0) + int(dm.get("follow_unread") or 0)
    return {
        "reply": reply,
        "like": like,
        "at": at,
        "sys_msg": sys_msg,
        "dm": dm_count,
        "total": reply + like + at + dm_count,
    }


async def get_reply_notifications(credential, id_: int | None = None, reply_time: int | None = None) -> dict:
    api = Api(
        "https://api.bilibili.com/x/msgfeed/reply",
        "GET",
        verify=True,
        headers=_msg_headers(),
        credential=credential,
    )
    params: dict = {"build": 0, "mobi_app": "web"}
    if id_:
        params["id"] = int(id_)
    if reply_time:
        params["reply_time"] = int(reply_time)
    api.params = params
    data = await api.result
    return data if isinstance(data, dict) else {}


async def get_like_notifications(credential, id_: int | None = None, like_time: int | None = None) -> dict:
    api = Api(
        "https://api.bilibili.com/x/msgfeed/like",
        "GET",
        verify=True,
        headers=_msg_headers(),
        credential=credential,
    )
    params: dict = {"build": 0, "mobi_app": "web"}
    if id_:
        params["id"] = int(id_)
    if like_time:
        params["like_time"] = int(like_time)
    api.params = params
    data = await api.result
    return data if isinstance(data, dict) else {}


async def get_at_notifications(credential, id_: int | None = None, at_time: int | None = None) -> dict:
    api = Api(
        "https://api.bilibili.com/x/msgfeed/at",
        "GET",
        verify=True,
        headers=_msg_headers(),
        credential=credential,
    )
    params: dict = {"build": 0, "mobi_app": "web"}
    if id_:
        params["id"] = int(id_)
    if at_time:
        params["at_time"] = int(at_time)
    api.params = params
    data = await api.result
    return data if isinstance(data, dict) else {}


async def get_user_cards(credential, uids: list[int]) -> dict[int, dict]:
    clean_ids = sorted({int(u) for u in uids if u and int(u) > 0})
    if not clean_ids:
        return {}
    api = Api(
        "https://api.vc.bilibili.com/account/v1/user/cards",
        "GET",
        verify=True,
        headers=_msg_headers(),
        credential=credential,
    )
    api.params = {"uids": ",".join(str(u) for u in clean_ids[:50])}
    data = await api.result
    result: dict[int, dict] = {}
    if isinstance(data, list):
        for item in data:
            if isinstance(item, dict) and item.get("mid"):
                result[int(item["mid"])] = item
    return result


async def get_sessions(credential, session_type: int = 1, size: int = 30) -> dict:
    api = Api(
        "https://api.vc.bilibili.com/session_svr/v1/session_svr/get_sessions",
        "GET",
        verify=True,
        headers=_msg_headers(),
        credential=credential,
    )
    api.params = {
        "session_type": session_type,
        "group_fold": 1,
        "unfollow_fold": 0,
        "sort_rule": 2,
        "size": size,
        "build": 0,
        "mobi_app": "web",
    }
    data = await api.result
    return data if isinstance(data, dict) else {}


async def get_session_messages(
    credential,
    talker_id: int,
    session_type: int = 1,
    size: int = 30,
    end_seqno: int | None = None,
) -> dict:
    api = Api(
        "https://api.vc.bilibili.com/svr_sync/v1/svr_sync/fetch_session_msgs",
        "GET",
        verify=True,
        headers=_msg_headers(),
        credential=credential,
    )
    params: dict = {
        "sender_device_id": 1,
        "talker_id": int(talker_id),
        "session_type": session_type,
        "size": size,
        "build": 0,
        "mobi_app": "web",
    }
    if end_seqno is not None:
        params["end_seqno"] = int(end_seqno)
    api.params = params
    data = await api.result
    return data if isinstance(data, dict) else {}


async def update_session_ack(credential, talker_id: int, ack_seqno: int, session_type: int = 1) -> dict:
    api = Api(
        "https://api.vc.bilibili.com/session_svr/v1/session_svr/update_ack",
        "POST",
        verify=True,
        headers=_msg_headers(),
        credential=credential,
    )
    api.data = {
        "talker_id": int(talker_id),
        "session_type": session_type,
        "ack_seqno": int(ack_seqno),
        "build": 0,
        "mobi_app": "web",
    }
    data = await api.result
    return data if isinstance(data, dict) else {}


async def send_private_message(credential, sender_uid: int, receiver_id: int, content: str) -> dict:
    text = (content or "").strip()
    if not text:
        raise ArgsException("Message content cannot be empty")
    api = Api(
        "https://api.vc.bilibili.com/web_im/v1/web_im/send_msg",
        "POST",
        verify=True,
        headers=_msg_headers(),
        credential=credential,
    )
    api.data = {
        "msg[sender_uid]": int(sender_uid),
        "msg[receiver_id]": int(receiver_id),
        "msg[receiver_type]": 1,
        "msg[msg_type]": 1,
        "msg[msg_status]": 0,
        "msg[content]": json.dumps({"content": text}, ensure_ascii=False),
        "msg[timestamp]": int(time.time()),
        "msg[new_face_version]": 1,
        "msg[dev_id]": str(uuid.uuid4()).upper(),
        "from_firework": 0,
        "build": 0,
        "mobi_app": "web",
    }
    data = await api.result
    return data if isinstance(data, dict) else {}
