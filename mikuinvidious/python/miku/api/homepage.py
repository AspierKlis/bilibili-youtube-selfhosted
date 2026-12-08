# Copyright (c) 2023-2026 MikuInvidious Team
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Bilibili homepage module.

Minimal drop-in for ``bilibili_api.homepage`` covering get_videos as used
by MikuInvidious.
"""

from .client import Api
from .credential import Credential

__all__ = [
    "get_videos",
    "get_popular_videos",
    "get_ranking_v2",
    "get_weekly_series_list",
    "get_weekly_series",
    "get_precious_videos",
]


async def get_videos(credential=None, fresh_idx: int = 1, ps: int = 30) -> dict:
    has_cred = bool(credential is not None and getattr(credential, "sessdata", None))
    cred = credential if has_cred else Credential()
    api = {
        "url": "https://api.bilibili.com/x/web-interface/wbi/index/top/feed/rcmd",
        "method": "GET",
        "verify": has_cred,
        "wbi": True,
        "params": {
            "fresh_type": 4,
            "ps": ps,
            "fresh_idx": fresh_idx,
            "fresh_idx_1h": fresh_idx,
            "feed_version": "V8",
        },
    }
    return await Api(**api, credential=cred).result


async def get_popular_videos(pn: int = 1, ps: int = 40) -> dict:
    api = {
        "url": "https://api.bilibili.com/x/web-interface/popular",
        "method": "GET",
        "verify": False,
        "send_cookies": False,
        "params": {
            "pn": max(1, int(pn)),
            "ps": max(1, min(50, int(ps))),
        },
    }
    return await Api(**api, credential=Credential()).result


async def get_ranking_v2(rid: int = 0) -> dict:
    api = {
        "url": "https://api.bilibili.com/x/web-interface/ranking/v2",
        "method": "GET",
        "verify": False,
        "send_cookies": False,
        "params": {
            "rid": int(rid),
            "type": "all",
        },
    }
    return await Api(**api, credential=Credential()).result


async def get_weekly_series_list() -> dict:
    api = {
        "url": "https://api.bilibili.com/x/web-interface/popular/series/list",
        "method": "GET",
        "verify": False,
        "send_cookies": False,
    }
    return await Api(**api, credential=Credential()).result


async def get_weekly_series(number: int) -> dict:
    api = {
        "url": "https://api.bilibili.com/x/web-interface/popular/series/one",
        "method": "GET",
        "verify": False,
        "send_cookies": False,
        "params": {"number": int(number)},
    }
    return await Api(**api, credential=Credential()).result


async def get_precious_videos(page: int = 1, page_size: int = 80) -> dict:
    api = {
        "url": "https://api.bilibili.com/x/web-interface/popular/precious",
        "method": "GET",
        "verify": False,
        "send_cookies": False,
        "params": {
            "page": max(1, int(page)),
            "page_size": max(1, min(100, int(page_size))),
        },
    }
    return await Api(**api, credential=Credential()).result
