"""Invidious upstream proxy and media response normalization."""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as _ET
from http.server import BaseHTTPRequestHandler
from typing import Any

_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
INVIDIOUS_URL = os.environ.get("INVIDIOUS_URL", "http://invidious:3000").rstrip("/")

_MPD_NS = "urn:mpeg:dash:schema:mpd:2011"
_XSI_NS = "http://www.w3.org/2001/XMLSchema-instance"
_ET.register_namespace("", _MPD_NS)
_ET.register_namespace("xsi", _XSI_NS)


def _audio_lang_priority(lang: str, label: str, roles: list[str], idx: int) -> tuple[int, int, int]:
    """Rank audio tracks: Chinese (Simplified > Traditional) > Original > Dubbed."""
    l = (lang or "").strip().lower()
    lbl = (label or "").strip().lower()
    if l in ("zh", "zh-cn", "zh-hans", "zh-sg"):
        return (0, 0, idx)
    if l.startswith("zh") or "chinese" in lbl or "中文" in lbl or "mandarin" in lbl:
        return (0, 1, idx)
    if "main" in roles or ("dub" not in roles and "alternate" not in roles):
        return (1, 0, idx)
    return (2, 0, idx)


def _rewrite_dash_manifest_audio(xml_bytes: bytes) -> bytes:
    """Reorder DASH audio AdaptationSets so Chinese track (or original) is selected by default."""
    if b"<AdaptationSet" not in xml_bytes:
        return xml_bytes
    try:
        root = _ET.fromstring(xml_bytes)
    except Exception:
        return xml_bytes

    changed = False
    for period in root.iter():
        if not period.tag.endswith("Period"):
            continue
        children = list(period)
        audio_entries = []
        audio_positions = []
        for pos, child in enumerate(children):
            if not child.tag.endswith("AdaptationSet"):
                continue
            ctype = str(child.attrib.get("contentType") or "").lower()
            mtype = str(child.attrib.get("mimeType") or "").lower()
            if ctype == "audio" or mtype.startswith("audio/"):
                lang = str(child.attrib.get("lang") or "")
                label = ""
                roles = []
                for sub in child:
                    if sub.tag.endswith("Label") and sub.text:
                        label = sub.text
                    elif sub.tag.endswith("Role"):
                        roles.append(str(sub.attrib.get("value") or "").lower())
                audio_positions.append(pos)
                audio_entries.append((_audio_lang_priority(lang, label, roles, len(audio_entries)), child))

        if len(audio_entries) <= 1:
            continue
        sorted_entries = sorted(audio_entries, key=lambda x: x[0])
        if [x[1] for x in sorted_entries] == [x[1] for x in audio_entries] and sorted_entries[0][0][0] != 0:
            continue

        for idx_rank, (_, aset) in enumerate(sorted_entries):
            for sub in list(aset):
                if sub.tag.endswith("Role"):
                    aset.remove(sub)
            ns_prefix = f"{{{_MPD_NS}}}" if aset.tag.startswith("{") else ""
            role_el = _ET.Element(
                f"{ns_prefix}Role",
                {"schemeIdUri": "urn:mpeg:dash:role:2011", "value": "main" if idx_rank == 0 else "alternate"},
            )
            aset.insert(0, role_el)

        new_children = list(children)
        for pos, (_, aset) in zip(audio_positions, sorted_entries):
            new_children[pos] = aset
        period[:] = new_children
        changed = True

    if not changed:
        return xml_bytes
    return _ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _prefer_zh_adaptive_formats(data: dict[str, Any]) -> None:
    """Sort audio adaptiveFormats so Chinese tracks appear first and are marked default."""
    fmts = data.get("adaptiveFormats")
    if not isinstance(fmts, list) or not fmts:
        return
    audio_indices = []
    audio_items = []
    for idx, f in enumerate(fmts):
        if not isinstance(f, dict):
            continue
        ftype = str(f.get("type") or "").lower()
        if ftype.startswith("audio/"):
            at = f.get("audioTrack") if isinstance(f.get("audioTrack"), dict) else {}
            tid = str(at.get("id") or "").lower()
            dname = str(at.get("displayName") or "").lower()
            url = str(f.get("url") or "").lower()
            lang = ""
            if "lang%3dzh" in url or "lang=zh" in url or tid.startswith("zh"):
                lang = "zh-cn" if ("zh-cn" in url or "zh-hans" in url or tid.startswith("zh-cn") or tid.startswith("zh-hans")) else "zh"
            roles = ["main"] if at.get("audioIsDefault") else (["dub"] if "dubbed" in url else [])
            audio_indices.append(idx)
            audio_items.append((_audio_lang_priority(lang, dname, roles, len(audio_items)), f))

    if len(audio_items) <= 1:
        return
    sorted_audio = sorted(audio_items, key=lambda x: x[0])
    if sorted_audio[0][0][0] == 0:
        for rank, (_, f) in enumerate(sorted_audio):
            at = f.get("audioTrack")
            if isinstance(at, dict):
                at["audioIsDefault"] = rank == 0
    for pos, (_, f) in zip(audio_indices, sorted_audio):
        fmts[pos] = f


_PUB_TIME_RE = re.compile(
    r"(?i)\b(?:(streamed|premiered|published)\s+)?(\d+|an?)\s+"
    r"(second|sec|minute|min|hour|hr|day|week|month|year)s?\s+ago\b"
)
_PUB_UNIT_ZH = {
    "second": "秒",
    "sec": "秒",
    "minute": "分钟",
    "min": "分钟",
    "hour": "小时",
    "hr": "小时",
    "day": "天",
    "week": "周",
    "month": "个月",
    "year": "年",
}
_PUB_PREFIX_ZH = {
    "streamed": "直播于 ",
    "premiered": "首播于 ",
    "published": "",
}
_PUB_ZH_SPACE_RE = re.compile(r"(\d+)\s*(秒|分钟|小时|天|周|个月|年)\s+前")


def _localize_published_text(val: str) -> str:
    if not val:
        return val
    s = _PUB_ZH_SPACE_RE.sub(r"\1 \2前", val)
    def _rep(m: re.Match[str]) -> str:
        pfx = _PUB_PREFIX_ZH.get((m.group(1) or "").lower(), "")
        num = "1" if m.group(2).lower() in ("a", "an") else m.group(2)
        unit = _PUB_UNIT_ZH.get(m.group(3).lower(), m.group(3))
        return f"{pfx}{num} {unit}前"
    s = _PUB_TIME_RE.sub(_rep, s)
    s = re.sub(r"(?i)\bjust\s+now\b", "刚刚", s)
    s = re.sub(r"(?i)\byesterday\b", "昨天", s)
    return s


def _localize_published_recursive(obj: Any) -> None:
    if isinstance(obj, dict):
        pt = obj.get("publishedText")
        if isinstance(pt, str) and pt:
            obj["publishedText"] = _localize_published_text(pt)
        for v in obj.values():
            if isinstance(v, (dict, list)):
                _localize_published_recursive(v)
    elif isinstance(obj, list):
        for it in obj:
            if isinstance(it, (dict, list)):
                _localize_published_recursive(it)


def _proxy_invidious(
    handler: BaseHTTPRequestHandler,
    method: str,
    target_path: str,
    body: bytes | None = None,
    base_url: str = INVIDIOUS_URL,
) -> tuple[int, dict[str, str], bytes]:
    url = f"{base_url}{target_path}"
    fwd_headers: dict[str, str] = {}
    for h in ("Authorization", "Cookie", "X-Invidious-SID", "Accept", "Content-Type", "User-Agent"):
        val = handler.headers.get(h)
        if val:
            fwd_headers[h] = val
    fwd_headers["Accept-Encoding"] = "identity"

    req = urllib.request.Request(url, data=body, headers=fwd_headers, method=method)
    try:
        with _opener.open(req, timeout=20.0) as resp:
            resp_body = resp.read()
            resp_headers = {k: v for k, v in resp.headers.items()}
            return resp.status, resp_headers, resp_body
    except urllib.error.HTTPError as err:
        resp_body = err.read() if err.fp else b""
        resp_headers = {k: v for k, v in err.headers.items()} if err.headers else {}
        return err.code, resp_headers, resp_body
    except Exception as exc:
        err_json = json.dumps({"error": f"Upstream invidious error: {exc}"}).encode("utf-8")
        return 502, {"Content-Type": "application/json"}, err_json

