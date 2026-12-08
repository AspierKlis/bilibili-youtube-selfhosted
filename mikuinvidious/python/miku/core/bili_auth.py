# Copyright (c) 2023-2026 MikuInvidious Team
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Bilibili QR code login & persistent credential storage (/app/data/bili_cred.json)."""

import json
from http.cookies import SimpleCookie
from pathlib import Path

import httpx

_CRED_FILE = Path("/app/data/bili_cred.json")
_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Referer": "https://www.bilibili.com/",
}


def apply_saved_cred(appcred) -> bool:
    """Load saved credentials from disk into *appcred* if present."""
    if not appcred or not _CRED_FILE.exists():
        return False
    try:
        data = json.loads(_CRED_FILE.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not data.get("sessdata"):
            return False
        appcred.sessdata = data.get("sessdata", "")
        appcred.bili_jct = data.get("bili_jct", "")
        appcred.dedeuserid = str(data.get("dedeuserid", ""))
        appcred.ac_time_value = data.get("ac_time_value", "")
        if data.get("buvid3"):
            appcred.buvid3 = data["buvid3"]
        if data.get("buvid4"):
            appcred.buvid4 = data["buvid4"]
        return True
    except Exception:
        return False


def _save_cred(data: dict) -> None:
    _CRED_FILE.parent.mkdir(parents=True, exist_ok=True)
    _CRED_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def save_manual_cookie(raw_cookie: str, appcred) -> dict:
    """Parse a raw Cookie header string or SESSDATA value and save credentials."""
    text = (raw_cookie or "").strip()
    if not text:
        return {"ok": False, "message": "请输入 Cookie 内容"}

    cookies_map: dict[str, str] = {}
    if "=" in text:
        for part in text.split(";"):
            part = part.strip()
            if "=" in part:
                k, v = part.split("=", 1)
                cookies_map[k.strip()] = v.strip()
    else:
        cookies_map["SESSDATA"] = text

    sessdata = cookies_map.get("SESSDATA", "")
    if not sessdata:
        return {"ok": False, "message": "未找到 SESSDATA，请检查粘贴的 Cookie 是否完整"}

    cred_data = {
        "sessdata": sessdata,
        "bili_jct": cookies_map.get("bili_jct", ""),
        "dedeuserid": cookies_map.get("DedeUserID", "") or cookies_map.get("dedeuserid", ""),
        "ac_time_value": cookies_map.get("ac_time_value", ""),
        "buvid3": cookies_map.get("buvid3", "") or getattr(appcred, "buvid3", "") or "",
        "buvid4": cookies_map.get("buvid4", "") or getattr(appcred, "buvid4", "") or "",
    }
    _save_cred(cred_data)
    apply_saved_cred(appcred)
    return {"ok": True, "message": "绑定成功！"}


async def generate_qr() -> dict:
    """Request a new Bilibili web login QR code."""
    async with httpx.AsyncClient(headers=_HEADERS, timeout=15.0) as client:
        resp = await client.get("https://passport.bilibili.com/x/passport-login/web/qrcode/generate")
        payload = resp.json()
    data = payload.get("data") or {}
    return {
        "url": data.get("url", ""),
        "qrcode_key": data.get("qrcode_key", ""),
    }


async def poll_qr(qrcode_key: str, appcred) -> dict:
    """Poll QR scan status; when confirmed (code 0), persist and apply credentials."""
    async with httpx.AsyncClient(headers=_HEADERS, timeout=15.0) as client:
        resp = await client.get(
            "https://passport.bilibili.com/x/passport-login/web/qrcode/poll",
            params={"qrcode_key": qrcode_key},
        )
        payload = resp.json()
        data = payload.get("data") or {}
        code = data.get("code", -1)
        message = data.get("message", "")
        if code != 0:
            return {"code": code, "message": message}

        cookies_map: dict[str, str] = {}
        for raw_cookie in resp.headers.get_list("set-cookie"):
            sc = SimpleCookie()
            sc.load(raw_cookie)
            for name, morsel in sc.items():
                cookies_map[name] = morsel.value

        # Also extract from redirect url query params as fallback
        login_url = data.get("url", "")
        if "?" in login_url:
            from urllib.parse import parse_qs, urlparse

            qs = parse_qs(urlparse(login_url).query)
            for key in ("SESSDATA", "bili_jct", "DedeUserID"):
                if key not in cookies_map and key in qs and qs[key]:
                    cookies_map[key] = qs[key][0]

        cred_data = {
            "sessdata": cookies_map.get("SESSDATA", ""),
            "bili_jct": cookies_map.get("bili_jct", ""),
            "dedeuserid": cookies_map.get("DedeUserID", ""),
            "ac_time_value": data.get("refresh_token", ""),
            "buvid3": getattr(appcred, "buvid3", "") or "",
            "buvid4": getattr(appcred, "buvid4", "") or "",
        }
        if not cred_data["sessdata"]:
            return {"code": -1, "message": "未获取到 SESSDATA"}

        _save_cred(cred_data)
        apply_saved_cred(appcred)
        return {"code": 0, "message": "登录成功", "dedeuserid": cred_data["dedeuserid"]}
