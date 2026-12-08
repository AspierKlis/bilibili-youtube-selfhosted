"""Site gate token and cookie helpers."""

from __future__ import annotations

import hashlib
import hmac
import http.cookies
import os
import secrets
import threading
import time
import urllib.parse
from pathlib import Path

SITE_ACCESS_PASSWORD = os.environ.get("SITE_ACCESS_PASSWORD", "").strip()
_GATE_COOKIE_NAME = "yt_site_gate"
_GATE_SECRET_FILE = Path(os.environ.get("DATA_DIR", "/data")) / "gate_secret.key"
_GATE_REMEMBER_TTL = 31 * 86400
_GATE_SESSION_TTL = 86400
_gate_secret_lock = threading.Lock()
_gate_secret_cache: bytes | None = None

def _get_gate_secret() -> bytes:
    """Return persisted HMAC key for site access gate cookies."""
    global _gate_secret_cache
    if _gate_secret_cache is not None:
        return _gate_secret_cache
    with _gate_secret_lock:
        if _gate_secret_cache is not None:
            return _gate_secret_cache
        try:
            if _GATE_SECRET_FILE.exists():
                raw = _GATE_SECRET_FILE.read_bytes()
                if len(raw) >= 16:
                    _gate_secret_cache = raw
                    return raw
        except Exception:
            pass
        key = secrets.token_bytes(32)
        try:
            _GATE_SECRET_FILE.parent.mkdir(parents=True, exist_ok=True)
            _GATE_SECRET_FILE.write_bytes(key)
            os.chmod(_GATE_SECRET_FILE, 0o600)
        except Exception:
            pass
        _gate_secret_cache = key
        return key


def _gate_pw_fp() -> str:
    return hashlib.sha256(SITE_ACCESS_PASSWORD.encode("utf-8")).hexdigest()[:12]


def _make_gate_token(*, username: str = "", remember: bool = True) -> str:
    if not SITE_ACCESS_PASSWORD:
        return ""
    ttl = _GATE_REMEMBER_TTL if remember else _GATE_SESSION_TTL
    exp = int(time.time()) + ttl
    safe_u = urllib.parse.quote((username or "").strip().lower(), safe="") or "_"
    msg = f"v3.{safe_u}.{exp}.{_gate_pw_fp()}"
    sig = hmac.new(_get_gate_secret(), msg.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{msg}.{sig}"


def _verify_gate_token(token: str) -> bool:
    if not SITE_ACCESS_PASSWORD:
        return True
    parts = (token or "").strip().split(".")
    if len(parts) != 5 or parts[0] != "v3" or not parts[1]:
        return False
    try:
        exp = int(parts[2])
    except ValueError:
        return False
    if exp <= int(time.time()):
        return False
    if not hmac.compare_digest(parts[3], _gate_pw_fp()):
        return False
    msg = f"{parts[0]}.{parts[1]}.{parts[2]}.{parts[3]}"
    expected = hmac.new(_get_gate_secret(), msg.encode("utf-8"), hashlib.sha256).hexdigest()
    return hmac.compare_digest(parts[4], expected)


def _extract_cookie_value(raw_cookie: str, name: str) -> str:
    if not raw_cookie:
        return ""
    try:
        jar = http.cookies.SimpleCookie()
        jar.load(raw_cookie)
        if name in jar:
            return jar[name].value
    except Exception:
        pass
    for item in raw_cookie.split(";"):
        if "=" in item:
            k, v = item.split("=", 1)
            if k.strip() == name:
                return v.strip()
    return ""



def _safe_next(raw_next: str) -> str:
    candidate = (raw_next or "/").strip()
    if not candidate.startswith("/") or candidate.startswith("//"):
        return "/"
    if any(ch in candidate for ch in ("\r", "\n", "\\")):
        return "/"
    if candidate.startswith(("/gate", "/_gate_check", "/gate-logout")):
        return "/"
    return candidate


def _extract_next_from_query(raw_query: str, qs: dict[str, list[str]]) -> str:
    if raw_query.startswith("next="):
        return _safe_next(urllib.parse.unquote(raw_query[5:]))
    return _safe_next((qs.get("next") or ["/"])[0])


def _gate_cookie_header(value: str, *, max_age: int | None, secure: bool = False) -> str:
    parts = [f"{_GATE_COOKIE_NAME}={value}", "Path=/", "HttpOnly", "SameSite=Lax"]
    if secure:
        parts.append("Secure")
    if max_age is not None:
        parts.append(f"Max-Age={max_age}")
    return "; ".join(parts)
