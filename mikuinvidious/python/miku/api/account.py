# Copyright (c) 2023-2026 MikuInvidious Team
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Read-only Bilibili account endpoints (following list & favorites) using server Credential."""

from .client import Api

__all__ = [
    "create_fav_folder",
    "deal_fav_resource",
    "get_fav_folders",
    "get_fav_resources",
    "get_followings",
    "get_my_mid",
    "get_relation_tags",
    "get_tag_followings",
]


async def get_my_mid(credential) -> int:
    """Return the authenticated user's UID (mid) from credential or /nav."""
    uid = getattr(credential, "dedeuserid", None)
    if uid:
        try:
            return int(uid)
        except (TypeError, ValueError):
            pass
    api = Api(
        "https://api.bilibili.com/x/web-interface/nav",
        "GET",
        verify=True,
        credential=credential,
    )
    data = await api.result
    return int(data["mid"])


async def get_followings(
    credential,
    vmid: int,
    pn: int = 1,
    ps: int = 24,
    order_type: str = "",
) -> dict:
    """Fetch followed creators for *vmid* (order_type='' for recent, 'attention' for frequent)."""
    api = Api(
        "https://api.bilibili.com/x/relation/followings",
        "GET",
        verify=True,
        credential=credential,
    )
    params: dict = {
        "vmid": vmid,
        "pn": pn,
        "ps": ps,
        "order": "desc",
    }
    if order_type == "attention":
        params["order_type"] = "attention"
    api.params = params
    return await api.result


async def get_relation_tags(credential) -> list[dict]:
    """Fetch user's following groups/tags."""
    api = Api(
        "https://api.bilibili.com/x/relation/tags",
        "GET",
        verify=True,
        credential=credential,
    )
    data = await api.result
    return data if isinstance(data, list) else []


async def get_tag_followings(credential, tagid: int, pn: int = 1, ps: int = 24) -> list[dict]:
    """Fetch followed creators inside a specific tag group."""
    api = Api(
        "https://api.bilibili.com/x/relation/tag",
        "GET",
        verify=True,
        credential=credential,
    )
    api.params = {"tagid": int(tagid), "pn": pn, "ps": ps}
    data = await api.result
    return data if isinstance(data, list) else []


async def get_fav_folders(credential, up_mid: int, rid: int | None = None) -> list[dict]:
    """Fetch all created favorite folders for *up_mid*, optionally marking *rid* fav_state."""
    api = Api(
        "https://api.bilibili.com/x/v3/fav/folder/created/list-all",
        "GET",
        verify=True,
        credential=credential,
    )
    params: dict = {"up_mid": up_mid}
    if rid is not None:
        params["rid"] = int(rid)
        params["type"] = 2
    api.params = params
    data = await api.result
    return (data or {}).get("list") or []


async def deal_fav_resource(
    credential,
    rid: int,
    add_media_ids: list[int] | None = None,
    del_media_ids: list[int] | None = None,
) -> dict:
    """Add or remove resource *rid* (aid) across favorite folders."""
    api = Api(
        "https://api.bilibili.com/x/v3/fav/resource/deal",
        "POST",
        verify=True,
        credential=credential,
    )
    api.data = {
        "rid": int(rid),
        "type": 2,
        "add_media_ids": ",".join(str(int(x)) for x in (add_media_ids or [])),
        "del_media_ids": ",".join(str(int(x)) for x in (del_media_ids or [])),
        "platform": "web",
    }
    data = await api.result
    return data if isinstance(data, dict) else {}


async def create_fav_folder(credential, title: str, privacy: int = 0) -> dict:
    """Create a new favorite folder."""
    api = Api(
        "https://api.bilibili.com/x/v3/fav/folder/add",
        "POST",
        verify=True,
        credential=credential,
    )
    api.data = {
        "title": title.strip(),
        "intro": "",
        "privacy": 1 if privacy else 0,
    }
    data = await api.result
    return data if isinstance(data, dict) else {}


async def get_fav_resources(credential, media_id: int, pn: int = 1, ps: int = 20) -> dict:
    """Fetch videos inside favorite folder *media_id*."""
    api = Api(
        "https://api.bilibili.com/x/v3/fav/resource/list",
        "GET",
        verify=True,
        credential=credential,
    )
    api.params = {
        "media_id": media_id,
        "pn": pn,
        "ps": ps,
        "platform": "web",
    }
    return await api.result
