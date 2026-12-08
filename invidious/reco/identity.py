"""Credential extraction and Invidious account identity resolution."""

from __future__ import annotations

import base64
import hashlib
import hmac
import html as _html
import http.cookies
import json
import os
import re
import secrets
import socket
import struct
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler
from typing import Any

from store import clear_user_data

INVIDIOUS_URL = os.environ.get("INVIDIOUS_URL", "http://invidious:3000").rstrip("/")
INVIDIOUS_DB_HOST = os.environ.get("INVIDIOUS_DB_HOST", "invidious-db")
INVIDIOUS_DB_PORT = int(os.environ.get("INVIDIOUS_DB_PORT", "5432"))
INVIDIOUS_DB_NAME = os.environ.get("INVIDIOUS_DB_NAME", "invidious")
INVIDIOUS_DB_USER = os.environ.get("INVIDIOUS_DB_USER", "kemal")
INVIDIOUS_DB_PASSWORD = os.environ.get("INVIDIOUS_DB_PASSWORD", "changeme_db_password")
_GUEST_SENTINEL = "__guest__"
_USERNAME_RE = re.compile(r'<span[^>]*id=["\']user_name["\'][^>]*>([^<]+)</span>', re.IGNORECASE)
_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
_auth_lock = threading.Lock()
_auth_cache: OrderedDict[str, tuple[float, str]] = OrderedDict()

def _parse_cookies(cookie_header: str | None) -> dict[str, str]:
    out: dict[str, str] = {}
    if not cookie_header:
        return out
    c = http.cookies.SimpleCookie()
    try:
        c.load(cookie_header)
        for k, morsel in c.items():
            out[k] = morsel.value
    except Exception:
        for part in cookie_header.split(";"):
            if "=" in part:
                k, v = part.split("=", 1)
                out[k.strip()] = v.strip()
    return out


def _verify_sid_with_invidious(sid: str) -> str | None:
    clean = sid.strip()
    if clean.startswith("SID="):
        clean = clean[4:].strip()
    if not clean:
        return None
    req = urllib.request.Request(
        f"{INVIDIOUS_URL}/preferences",
        headers={"Cookie": f"SID={clean}", "Accept": "text/html"},
        method="GET",
    )
    try:
        with _opener.open(req, timeout=4.0) as resp:
            if resp.status != 200:
                return None
            html_body = resp.read(200000).decode("utf-8", errors="ignore")
            m = _USERNAME_RE.search(html_body)
            if m:
                uname = _html.unescape(m.group(1)).strip().lower()
                return uname or None
    except Exception:
        return None
    return None


INVIDIOUS_DB_HOST = os.environ.get("INVIDIOUS_DB_HOST", "invidious-db")
INVIDIOUS_DB_PORT = int(os.environ.get("INVIDIOUS_DB_PORT", "5432"))
INVIDIOUS_DB_NAME = os.environ.get("INVIDIOUS_DB_NAME", "invidious")
INVIDIOUS_DB_USER = os.environ.get("INVIDIOUS_DB_USER", "kemal")
INVIDIOUS_DB_PASSWORD = os.environ.get("INVIDIOUS_DB_PASSWORD", "changeme_db_password")


def _pg_query_scalar(sql_bytes: bytes, param: str) -> str | None:
    """Run a single-parameter Postgres scalar query via SCRAM-SHA-256."""
    val_str = (param or "").strip()
    if not val_str:
        return None

    def recv_exact(sock: socket.socket, n: int) -> bytes:
        buf = bytearray()
        while len(buf) < n:
            chunk = sock.recv(n - len(buf))
            if not chunk:
                raise EOFError("pg connection closed")
            buf.extend(chunk)
        return bytes(buf)

    def read_msg(sock: socket.socket) -> tuple[str, bytes]:
        hdr = recv_exact(sock, 5)
        ln = struct.unpack("!I", hdr[1:5])[0]
        return chr(hdr[0]), recv_exact(sock, ln - 4)

    def send_msg(sock: socket.socket, tag: str, payload: bytes) -> None:
        sock.sendall(tag.encode("ascii") + struct.pack("!I", len(payload) + 4) + payload)

    try:
        with socket.create_connection((INVIDIOUS_DB_HOST, INVIDIOUS_DB_PORT), timeout=2.0) as s:
            params = f"user\x00{INVIDIOUS_DB_USER}\x00database\x00{INVIDIOUS_DB_NAME}\x00\x00".encode("utf-8")
            s.sendall(struct.pack("!II", len(params) + 8, 196608) + params)
            c_first_bare = ""
            while True:
                t, body = read_msg(s)
                if t == "R":
                    auth_type = struct.unpack("!I", body[:4])[0]
                    if auth_type == 0:
                        continue
                    if auth_type == 10:
                        nonce_c = base64.b64encode(secrets.token_bytes(18)).decode("ascii")
                        c_first_bare = f"n=,r={nonce_c}"
                        c_first = f"n,,{c_first_bare}".encode("utf-8")
                        send_msg(s, "p", b"SCRAM-SHA-256\x00" + struct.pack("!I", len(c_first)) + c_first)
                    elif auth_type == 11:
                        s_first = body[4:].decode("utf-8")
                        kv = dict(item.split("=", 1) for item in s_first.split(",") if "=" in item)
                        salted_pw = hashlib.pbkdf2_hmac(
                            "sha256",
                            INVIDIOUS_DB_PASSWORD.encode("utf-8"),
                            base64.b64decode(kv["s"]),
                            int(kv["i"]),
                        )
                        c_key = hmac.new(salted_pw, b"Client Key", hashlib.sha256).digest()
                        s_key = hashlib.sha256(c_key).digest()
                        c_final_wo_proof = f"c=biws,r={kv['r']}"
                        auth_msg = f"{c_first_bare},{s_first},{c_final_wo_proof}".encode("utf-8")
                        c_sig = hmac.new(s_key, auth_msg, hashlib.sha256).digest()
                        proof = bytes(a ^ b for a, b in zip(c_key, c_sig))
                        c_final = f"{c_final_wo_proof},p={base64.b64encode(proof).decode('ascii')}".encode("utf-8")
                        send_msg(s, "p", c_final)
                    elif auth_type == 12:
                        pass
                    else:
                        return None
                elif t == "Z":
                    break
                elif t == "E":
                    return None

            send_msg(s, "P", b"\x00" + sql_bytes + struct.pack("!H", 0))
            val = val_str.encode("utf-8")
            bind = b"\x00\x00" + struct.pack("!HH", 0, 1) + struct.pack("!I", len(val)) + val + struct.pack("!H", 0)
            send_msg(s, "B", bind)
            send_msg(s, "E", b"\x00" + struct.pack("!I", 0))
            send_msg(s, "S", b"")

            out: str | None = None
            while True:
                t, body = read_msg(s)
                if t == "D":
                    ncols = struct.unpack("!H", body[:2])[0]
                    if ncols >= 1:
                        clen = struct.unpack("!i", body[2:6])[0]
                        if clen >= 0:
                            out = body[6 : 6 + clen].decode("utf-8", errors="ignore").strip() or None
                elif t == "Z":
                    break
                elif t == "E":
                    return None
            send_msg(s, "X", b"")
            return out
    except Exception:
        return None


def _lookup_session_email_from_db(session_id: str) -> str | None:
    """Resolve an Invidious session_ids.id (including v1: tokens) to users.email via SCRAM-SHA-256."""
    res = _pg_query_scalar(b"SELECT email FROM session_ids WHERE id = $1 LIMIT 1\x00", session_id)
    return res.lower() if res else None


def _pg_user_exists(username: str) -> bool:
    """Check whether an Invidious account exists case-insensitively."""
    return _pg_query_scalar(b"SELECT email FROM users WHERE lower(email) = lower($1) LIMIT 1\x00", username) is not None


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> None:
        return None


_no_redir_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirectHandler())


def _invidious_auth_and_mint_token(username: str, password: str) -> tuple[str | None, str | None, str]:
    """Authenticate (or create inside register flow) an Invidious user and mint a Materialious API token."""
    login_body = urllib.parse.urlencode(
        {"email": username, "password": password, "action": "signin"}
    ).encode("utf-8")
    login_headers = {
        "Host": "youtube.example.com",
        "Origin": "https://youtube.example.com",
        "Referer": "https://youtube.example.com/login",
        "X-Forwarded-Proto": "https",
        "Content-Type": "application/x-www-form-urlencoded",
    }
    sid = ""
    try:
        req = urllib.request.Request(
            f"{INVIDIOUS_URL}/login?referer=%2Ffeed%2Fsubscriptions&type=invidious",
            data=login_body,
            headers=login_headers,
            method="POST",
        )
        with _no_redir_opener.open(req, timeout=6.0) as resp:
            if resp.status == 200:
                return None, None, "用户名或密码错误，请重试"
    except urllib.error.HTTPError as err:
        if err.code in (301, 302, 303, 307, 308):
            for sc in err.headers.get_all("Set-Cookie") or []:
                m = re.match(r"^\s*SID=([^;]+)", sc)
                if m:
                    sid = m.group(1).strip()
                    break
        else:
            return None, None, f"认证服务异常 ({err.code})"
    except Exception as exc:
        return None, None, f"无法连接账号服务: {exc}"

    if not sid:
        return None, None, "用户名或密码错误，请重试"

    # Step 2: Fetch /authorize_token form and mint full-scope Materialious API token
    auth_qs = urllib.parse.urlencode(
        {
            "scopes": ":feed,:subscriptions*,:playlists*,:history*,:notifications*",
            "callback_url": "https://youtube.example.com/login/invidious/callback",
        }
    )
    auth_url = f"{INVIDIOUS_URL}/authorize_token?{auth_qs}"
    form_fields: dict[str, str] = {"submit": "clear_watch_history"}
    try:
        req_get = urllib.request.Request(
            auth_url,
            headers={
                "Cookie": f"SID={sid}",
                "Host": "youtube.example.com",
                "X-Forwarded-Proto": "https",
            },
            method="GET",
        )
        with _opener.open(req_get, timeout=6.0) as r:
            html_txt = r.read(250000).decode("utf-8", errors="ignore")
        form_m = re.search(r'<form[^>]*action=["\']/authorize_token["\'][^>]*>([\s\S]*?)</form>', html_txt, re.I)
        if form_m:
            for tag in re.findall(r"<input\b[^>]*>", form_m.group(1), re.I):
                nm = re.search(r'name=["\']([^"\']+)["\']', tag, re.I)
                vl = re.search(r'value=["\']([^"\']*)["\']', tag, re.I)
                if nm:
                    form_fields[_html.unescape(nm.group(1))] = _html.unescape(vl.group(1)) if vl else ""
    except Exception:
        return sid, None, ""

    signed_tok = ""
    try:
        req_post = urllib.request.Request(
            f"{INVIDIOUS_URL}/authorize_token",
            data=urllib.parse.urlencode(form_fields).encode("utf-8"),
            headers={
                "Cookie": f"SID={sid}",
                "Host": "youtube.example.com",
                "Origin": "https://youtube.example.com",
                "Referer": f"https://youtube.example.com/authorize_token?{auth_qs}",
                "X-Forwarded-Proto": "https",
                "Content-Type": "application/x-www-form-urlencoded",
            },
            method="POST",
        )
        _no_redir_opener.open(req_post, timeout=6.0)
    except urllib.error.HTTPError as err:
        if err.code in (301, 302, 303, 307, 308):
            loc = err.headers.get("Location", "")
            loc_qs = urllib.parse.parse_qs(urllib.parse.urlparse(loc).query)
            signed_tok = (loc_qs.get("token") or [""])[0]
    except Exception:
        pass

    return sid, (signed_tok or None), ""


def _extract_hidden_csrf(html_txt: str, required_scope: str = "") -> str:
    matches: list[str] = []
    for pat in (
        r'<input[^>]+name=["\']csrf_token["\'][^>]+value=["\']([^"\']+)["\']',
        r'<input[^>]+value=["\']([^"\']+)["\'][^>]+name=["\']csrf_token["\']',
    ):
        for m in re.finditer(pat, html_txt, re.I):
            matches.append(_html.unescape(m.group(1)).strip())
    if required_scope:
        for val in matches:
            if required_scope in val:
                return val
    return matches[0] if matches else ""


def _invidious_change_password(username: str, old_pw: str, new_pw: str) -> tuple[str | None, str | None, str]:
    """Verify current password, update password via Invidious /change_password, and mint fresh session."""
    sid, _, err = _invidious_auth_and_mint_token(username, old_pw)
    if not sid:
        return None, None, "当前密码不正确"
    try:
        req_get = urllib.request.Request(
            f"{INVIDIOUS_URL}/change_password",
            headers={"Cookie": f"SID={sid}", "Host": "youtube.example.com", "X-Forwarded-Proto": "https"},
            method="GET",
        )
        with _opener.open(req_get, timeout=6.0) as r:
            csrf = _extract_hidden_csrf(r.read(250000).decode("utf-8", errors="ignore"), ":change_password")
    except Exception as exc:
        return None, None, f"读取修改密码页面失败: {exc}"
    if not csrf:
        return None, None, "未能获取安全校验令牌"

    body = urllib.parse.urlencode(
        {
            "password": old_pw,
            "new_password[0]": new_pw,
            "new_password[1]": new_pw,
            "action": "change_password",
            "csrf_token": csrf,
        }
    ).encode("utf-8")
    try:
        req_post = urllib.request.Request(
            f"{INVIDIOUS_URL}/change_password?referer=%2F",
            data=body,
            headers={
                "Cookie": f"SID={sid}",
                "Host": "youtube.example.com",
                "Origin": "https://youtube.example.com",
                "Referer": "https://youtube.example.com/change_password",
                "X-Forwarded-Proto": "https",
                "Content-Type": "application/x-www-form-urlencoded",
            },
            method="POST",
        )
        _no_redir_opener.open(req_post, timeout=6.0)
    except urllib.error.HTTPError as err_http:
        if err_http.code not in (301, 302, 303, 307, 308):
            return None, None, f"修改密码失败 ({err_http.code})"
    except Exception as exc:
        return None, None, f"修改密码请求失败: {exc}"

    new_sid, new_tok, new_err = _invidious_auth_and_mint_token(username, new_pw)
    if not new_sid:
        return None, None, new_err or "新密码验证失败，请确认当前密码正确"
    return new_sid, new_tok, ""


def _invidious_delete_account(username: str, pw: str) -> tuple[bool, str]:
    """Verify password, delete user via Invidious /delete_account, and purge all reco.db user data."""
    sid, _, err = _invidious_auth_and_mint_token(username, pw)
    if not sid:
        return False, "密码错误，无法注销"
    try:
        req_get = urllib.request.Request(
            f"{INVIDIOUS_URL}/delete_account",
            headers={"Cookie": f"SID={sid}", "Host": "youtube.example.com", "X-Forwarded-Proto": "https"},
            method="GET",
        )
        with _opener.open(req_get, timeout=6.0) as r:
            csrf = _extract_hidden_csrf(r.read(250000).decode("utf-8", errors="ignore"), ":delete_account")
    except Exception as exc:
        return False, f"读取注销页面失败: {exc}"
    if not csrf:
        return False, "未能获取安全校验令牌"

    body = urllib.parse.urlencode({"csrf_token": csrf, "submit": "delete_account"}).encode("utf-8")
    try:
        req_post = urllib.request.Request(
            f"{INVIDIOUS_URL}/delete_account?referer=%2F",
            data=body,
            headers={
                "Cookie": f"SID={sid}",
                "Host": "youtube.example.com",
                "Origin": "https://youtube.example.com",
                "Referer": "https://youtube.example.com/delete_account",
                "X-Forwarded-Proto": "https",
                "Content-Type": "application/x-www-form-urlencoded",
            },
            method="POST",
        )
        _no_redir_opener.open(req_post, timeout=6.0)
    except urllib.error.HTTPError as err_http:
        if err_http.code not in (301, 302, 303, 307, 308):
            return False, f"注销账号失败 ({err_http.code})"
    except Exception as exc:
        return False, f"注销账号请求失败: {exc}"

    if _pg_user_exists(username):
        return False, "账号删除未生效，请重试"
    clear_user_data(username)
    return True, ""


def _verify_bearer_with_invidious(token: str) -> str | None:
    tok = token.strip()
    if tok.lower().startswith("bearer "):
        tok = tok[7:].strip()
    if not tok:
        return None
    # Verify token validity with Invidious API (try multiple scopes since Materialious tokens omit :preferences)
    verified = False
    for ep in (
        "/api/v1/auth/preferences",
        "/api/v1/auth/feed?max_results=1",
        "/api/v1/auth/subscriptions",
        "/api/v1/auth/history?max_results=1",
    ):
        try:
            req = urllib.request.Request(
                f"{INVIDIOUS_URL}{ep}",
                headers={"Authorization": f"Bearer {tok}", "Accept": "application/json"},
                method="GET",
            )
            with _opener.open(req, timeout=4.0) as resp:
                if resp.status == 200:
                    verified = True
                    break
        except urllib.error.HTTPError as err:
            if err.code == 401:
                return None
            continue
        except Exception:
            continue
    if not verified:
        return None

    # Resolve session SID -> exact username
    sid = ""
    try:
        parsed = json.loads(tok)
        if isinstance(parsed, dict) and parsed.get("session"):
            sid = str(parsed["session"]).strip()
    except Exception:
        pass
    if not sid:
        try:
            req = urllib.request.Request(
                f"{INVIDIOUS_URL}/api/v1/auth/tokens",
                headers={"Authorization": f"Bearer {tok}", "Accept": "application/json"},
                method="GET",
            )
            with _opener.open(req, timeout=4.0) as resp:
                tokens = json.loads(resp.read().decode("utf-8"))
                if isinstance(tokens, list) and tokens and isinstance(tokens[0], dict):
                    sid = str(tokens[0].get("session") or "").strip()
        except Exception:
            pass
    if not sid:
        return None
    if not sid.startswith("v1:"):
        uname = _verify_sid_with_invidious(sid)
        if uname:
            return uname
    return _lookup_session_email_from_db(sid)


def _resolve_credential(cred_kind: str, cred_val: str) -> str | None:
    key = hashlib.sha256(f"{cred_kind}:{cred_val}".encode("utf-8")).hexdigest()
    now = time.monotonic()
    with _auth_lock:
        hit = _auth_cache.get(key)
        if hit is not None and (now - hit[0]) < 300.0:
            _auth_cache.move_to_end(key)
            return hit[1]

    uname: str | None = None
    if cred_kind == "sid":
        uname = _verify_sid_with_invidious(cred_val)
    elif cred_kind == "bearer":
        uname = _verify_bearer_with_invidious(cred_val)

    if uname:
        with _auth_lock:
            _auth_cache[key] = (now, uname)
            _auth_cache.move_to_end(key)
            while len(_auth_cache) > 500:
                _auth_cache.popitem(last=False)
    return uname


def _extract_raw_credential(
    handler: BaseHTTPRequestHandler,
    token_override: str = "",
    *,
    ignore_guest_cookie: bool = False,
) -> tuple[str, str] | None:
    """Return ('bearer'|'sid', raw_credential_header_value) or None (or ('guest', '') if explicitly logged out)."""
    auth = (handler.headers.get("Authorization") or "").strip()
    if auth.lower().startswith("bearer ") and len(auth) > 7:
        return ("bearer", auth)

    xsid = (handler.headers.get("X-Invidious-SID") or "").strip()
    if xsid:
        return ("sid", xsid if xsid.startswith("SID=") else f"SID={xsid}")

    ov = token_override.strip()
    if ov:
        if ov.startswith("SID="):
            return ("sid", ov)
        return ("bearer", f"Bearer {ov}" if not ov.lower().startswith("bearer ") else ov)

    cookies = _parse_cookies(handler.headers.get("Cookie"))
    reco_auth = cookies.get("yt_reco_auth")
    if reco_auth:
        decoded = urllib.parse.unquote(reco_auth).strip()
        if decoded == _GUEST_SENTINEL:
            if not ignore_guest_cookie:
                return ("guest", "")
        elif decoded.lower().startswith("bearer "):
            return ("bearer", decoded)
        elif decoded.startswith("SID="):
            return ("sid", decoded)

    sid = (cookies.get("SID") or "").strip()
    if sid:
        return ("sid", f"SID={sid}")
    return None


def _resolve_user_id(
    handler: BaseHTTPRequestHandler,
    token_override: str = "",
    *,
    ignore_guest_cookie: bool = False,
) -> str | None:
    cred = _extract_raw_credential(
        handler,
        token_override=token_override,
        ignore_guest_cookie=ignore_guest_cookie,
    )
    if cred is None or cred[0] == "guest":
        return None
    uid = _resolve_credential(cred[0], cred[1])
    if uid:
        return uid
    if cred[0] != "sid":
        cookies = _parse_cookies(handler.headers.get("Cookie"))
        sid = (cookies.get("SID") or "").strip()
        if sid:
            return _resolve_credential("sid", f"SID={sid}")
    return None


