#!/usr/bin/env python3
"""Multi-threaded NAS video stream caching proxy for Piped /videoplayback."""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import ssl
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LISTEN_PORT = int(os.environ.get("LISTEN_PORT", "8085"))
PROXY_HOST = os.environ.get("PROXY_HOST", "").strip()
PROXY_PORT = int(os.environ.get("PROXY_PORT", "0") or "0")
CACHE_DIR = os.environ.get("CACHE_DIR", "/cache")
MAX_CACHE_BYTES = int(float(os.environ.get("MAX_CACHE_GB", "10")) * 1024**3)
TARGET_CACHE_BYTES = int(MAX_CACHE_BYTES * 0.85)
CHUNK_SIZE = int(os.environ.get("CHUNK_SIZE_MB", "2")) * 1024 * 1024
WORKERS_PER_STREAM = int(os.environ.get("WORKERS_PER_STREAM", "8"))
MAX_ACTIVE_STREAMS = int(os.environ.get("MAX_ACTIVE_STREAMS", "4"))
MAX_FULL_CACHE_BYTES = int(float(os.environ.get("MAX_FULL_CACHE_GB", "4")) * 1024**3)
ROLLING_AHEAD_CHUNKS = max(1, (256 * 1024 * 1024) // CHUNK_SIZE)
MAX_RETRIES = 8

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
SSL_CTX = ssl.create_default_context()


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def strip_query_params(raw_query: str, keys_to_remove: set[str]) -> str:
    """Remove specific query params while preserving original URL encoding of others."""
    if not raw_query:
        return ""
    kept = []
    for part in raw_query.split("&"):
        if not part:
            continue
        k = urllib.parse.unquote_plus(part.split("=", 1)[0])
        if k not in keys_to_remove:
            kept.append(part)
    return "&".join(kept)


def parse_range_tuple(spec: str, clen: int) -> tuple[int, int] | None:
    """Parse 'start-end' (with optional open bounds) against clen."""
    if "-" not in spec:
        return None
    s_part, e_part = spec.split("-", 1)
    s_part = s_part.strip()
    e_part = e_part.strip()
    if not s_part and not e_part:
        return None
    if not s_part:
        suffix = int(e_part)
        if suffix <= 0:
            return None
        start = max(0, clen - suffix)
        end = clen - 1
    else:
        start = int(s_part)
        end = int(e_part) if e_part else clen - 1
    if start < 0 or start >= clen:
        return None
    end = min(end, clen - 1)
    if end < start:
        return None
    return start, end


class StreamEntry:
    """Manages chunked disk cache and multi-threaded background prefetch for one stream."""

    def __init__(self, key: str, clen: int, mime: str, host: str, base_query: str) -> None:
        self.key = key
        self.clen = clen
        self.mime = mime or "application/octet-stream"
        self.chunk_size = CHUNK_SIZE
        self.total_chunks = (clen + self.chunk_size - 1) // self.chunk_size
        self.bin_path = os.path.join(CACHE_DIR, f"{key}.bin")
        self.meta_path = os.path.join(CACHE_DIR, f"{key}.meta.json")

        self.cond = threading.Condition()
        self.fd = os.open(self.bin_path, os.O_RDWR | os.O_CREAT, 0o644)
        self.active_io = 0
        self.done: set[int] = set()
        self.in_progress: set[int] = set()
        self.priority_chunks: set[int] = set()
        self.failed: dict[int, int] = {}
        self.last_read_chunk = 0
        self.last_access = time.time()
        self.upstream_host = host
        self.upstream_base_query = base_query
        self.bg_enabled = clen <= 15 * 1024 * 1024
        self.stop_bg = False
        self.evicted = False
        self.workers_running = 0
        self.bytes_downloaded = 0
        self.first_dl_time = 0.0
        self.last_log_bytes = 0
        self.meta_dirty = False
        self._load_meta()

    def _load_meta(self) -> None:
        if not os.path.exists(self.meta_path):
            return
        try:
            with open(self.meta_path, "r", encoding="utf-8") as f:
                meta = json.load(f)
            if meta.get("clen") == self.clen and meta.get("chunk_size") == self.chunk_size:
                self.done = {c for c in meta.get("done_chunks", []) if 0 <= c < self.total_chunks}
                self.last_access = float(meta.get("last_access", self.last_access))
        except Exception:
            pass

    def save_meta(self) -> None:
        with self.cond:
            if self.evicted or self.fd is None:
                return
            payload = {
                "clen": self.clen,
                "chunk_size": self.chunk_size,
                "total_chunks": self.total_chunks,
                "done_chunks": sorted(self.done),
                "mime": self.mime,
                "last_access": self.last_access,
            }
            self.meta_dirty = False
        tmp = f"{self.meta_path}.tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(payload, f)
            os.replace(tmp, self.meta_path)
        except Exception:
            pass

    def chunk_bounds(self, idx: int) -> tuple[int, int]:
        start = idx * self.chunk_size
        end = min(start + self.chunk_size - 1, self.clen - 1)
        return start, end

    def touch_and_ensure_workers(
        self, needed: list[int], host: str, base_query: str, allow_bg: bool, is_media_read: bool
    ) -> str:
        with self.cond:
            all_hit = all(c in self.done for c in needed)
            self.last_access = time.time()
            if needed:
                self.last_read_chunk = needed[0]
            self.upstream_host = host
            self.upstream_base_query = base_query
            if is_media_read:
                self.bg_enabled = True
            if allow_bg and self.bg_enabled:
                self.stop_bg = False
            for c in needed:
                if c not in self.done:
                    self.priority_chunks.add(c)
                    self.failed.pop(c, None)

            is_complete = len(self.done) >= self.total_chunks
            if not is_complete:
                if self.bg_enabled:
                    desired = min(WORKERS_PER_STREAM, max(1, self.total_chunks - len(self.done)))
                else:
                    # Pure header probe: only 1 worker if priority chunks need fetching
                    desired = 1 if any(c not in self.done for c in needed) else 0
                to_spawn = max(0, desired - self.workers_running)
                if to_spawn > 0:
                    was_zero = self.workers_running == 0
                    self.workers_running += to_spawn
                    mode = "bg" if self.bg_enabled else "probe"
                    log(
                        f"{'START' if was_zero else 'SCALE'} key={self.key} mode={mode} "
                        f"size={self.clen/1024/1024:.1f}MB chunks={self.total_chunks} "
                        f"cached={len(self.done)} workers={self.workers_running}"
                    )
                    for _ in range(to_spawn):
                        t = threading.Thread(target=self._worker_loop, daemon=True)
                        t.start()
            self.cond.notify_all()
            return "HIT" if all_hit else "MISS-PREFETCH"

    def _pick_next_chunk(self) -> tuple[int, str, str] | None:
        with self.cond:
            if self.evicted or self.fd is None:
                return None
            # 1. Priority chunks requested by active player read
            for c in sorted(self.priority_chunks):
                if c not in self.done and c not in self.in_progress and self.failed.get(c, 0) < MAX_RETRIES:
                    self.in_progress.add(c)
                    return c, self.upstream_host, self.upstream_base_query

            if not self.bg_enabled or self.stop_bg:
                return None

            # 2. Forward sequential chunks from last_read_chunk
            if self.clen <= MAX_FULL_CACHE_BYTES:
                end_limit = self.total_chunks
            else:
                end_limit = min(self.total_chunks, self.last_read_chunk + ROLLING_AHEAD_CHUNKS)

            for c in range(self.last_read_chunk, end_limit):
                if c not in self.done and c not in self.in_progress and self.failed.get(c, 0) < MAX_RETRIES:
                    self.in_progress.add(c)
                    return c, self.upstream_host, self.upstream_base_query

            # 3. Backfill earlier chunks if file <= MAX_FULL_CACHE_BYTES
            if self.clen <= MAX_FULL_CACHE_BYTES:
                for c in range(0, self.last_read_chunk):
                    if c not in self.done and c not in self.in_progress and self.failed.get(c, 0) < MAX_RETRIES:
                        self.in_progress.add(c)
                        return c, self.upstream_host, self.upstream_base_query

            return None

    def _open_conn(self, host: str, timeout: int = 15) -> http.client.HTTPSConnection:
        if PROXY_HOST and PROXY_PORT:
            conn = http.client.HTTPSConnection(PROXY_HOST, PROXY_PORT, timeout=timeout, context=SSL_CTX)
            conn.set_tunnel(host, 443)
            return conn
        return http.client.HTTPSConnection(host, 443, timeout=timeout, context=SSL_CTX)

    def _fetch_chunk_http(
        self, conn: http.client.HTTPSConnection | None, cur_host: str, base_query: str, c_start: int, c_end: int
    ) -> tuple[http.client.HTTPSConnection | None, str, int, bytes]:
        host = cur_host
        path = f"/videoplayback?{base_query}&range={c_start}-{c_end}"
        headers = {"User-Agent": USER_AGENT, "Connection": "keep-alive"}
        for _ in range(4):
            reused = conn is not None and cur_host == host
            if not reused:
                if conn is not None:
                    try:
                        conn.close()
                    except Exception:
                        pass
                conn = self._open_conn(host)
                cur_host = host
            try:
                conn.request("GET", path, headers=headers)
                resp = conn.getresponse()
            except (http.client.RemoteDisconnected, http.client.BadStatusLine, ConnectionResetError, BrokenPipeError):
                try:
                    conn.close()
                except Exception:
                    pass
                conn = None
                if reused:
                    # Stale keep-alive socket: reopen transparently without counting as failure
                    conn = self._open_conn(host)
                    cur_host = host
                    conn.request("GET", path, headers=headers)
                    resp = conn.getresponse()
                else:
                    raise

            if resp.status in (301, 302, 303, 307, 308):
                loc = resp.getheader("Location")
                resp.read()
                if not loc:
                    return conn, cur_host, resp.status, b""
                parsed = urllib.parse.urlparse(loc)
                if parsed.netloc:
                    host = parsed.hostname or host
                path = parsed.path + (f"?{parsed.query}" if parsed.query else "")
                continue
            body = resp.read()
            return conn, cur_host, resp.status, body
        return conn, cur_host, 502, b""

    def _pwrite_unlocked(self, offset: int, data: bytes) -> bool:
        with self.cond:
            if self.evicted or self.fd is None:
                return False
            fd = self.fd
            self.active_io += 1
        try:
            os.pwrite(fd, data, offset)
            return True
        finally:
            with self.cond:
                self.active_io -= 1
                self.cond.notify_all()

    def _worker_loop(self) -> None:
        conn: http.client.HTTPSConnection | None = None
        cur_host = ""
        try:
            while True:
                task = self._pick_next_chunk()
                if task is None:
                    break
                c, host, base_query = task
                c_start, c_end = self.chunk_bounds(c)
                expected_len = c_end - c_start + 1
                ok = False
                fatal_auth = False
                status = 0
                data = b""

                try:
                    if cur_host != host and conn is not None:
                        conn.close()
                        conn = None
                    conn, cur_host, status, data = self._fetch_chunk_http(conn, host, base_query, c_start, c_end)
                    if status in (200, 206) and (len(data) == expected_len or (c == self.total_chunks - 1 and len(data) > 0)):
                        ok = True
                    elif status in (403, 410):
                        fatal_auth = True
                except Exception:
                    if conn is not None:
                        try:
                            conn.close()
                        except Exception:
                            pass
                        conn = None

                wrote_ok = False
                if ok:
                    wrote_ok = self._pwrite_unlocked(c_start, data)

                need_backoff = False
                with self.cond:
                    self.in_progress.discard(c)
                    if self.evicted or self.fd is None:
                        self.cond.notify_all()
                        break
                    if ok and wrote_ok:
                        self.done.add(c)
                        self.priority_chunks.discard(c)
                        self.failed.pop(c, None)
                        self.meta_dirty = True
                        if self.first_dl_time == 0.0:
                            self.first_dl_time = time.time()
                        self.bytes_downloaded += len(data)
                        if self.bytes_downloaded - self.last_log_bytes >= 20 * 1024 * 1024:
                            self.last_log_bytes = self.bytes_downloaded
                            dt = max(0.01, time.time() - self.first_dl_time)
                            spd = self.bytes_downloaded / dt / 1024 / 1024
                            log(
                                f"PROGRESS key={self.key} {len(self.done)}/{self.total_chunks} "
                                f"({len(self.done)*100//self.total_chunks}%) avg={spd:.2f}MB/s"
                            )
                        if len(self.done) >= self.total_chunks:
                            dt = max(0.01, time.time() - self.first_dl_time)
                            spd = self.bytes_downloaded / dt / 1024 / 1024
                            log(
                                f"COMPLETE key={self.key} size={self.clen/1024/1024:.1f}MB "
                                f"elapsed={dt:.2f}s avg={spd:.2f}MB/s"
                            )
                    elif fatal_auth:
                        self.stop_bg = True
                        self.failed[c] = 99
                        log(f"UPSTREAM_EXPIRED key={self.key} chunk={c} status={status}")
                    else:
                        self.failed[c] = self.failed.get(c, 0) + 1
                        need_backoff = True
                    self.cond.notify_all()

                if need_backoff:
                    time.sleep(0.3)
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
            should_save = False
            with self.cond:
                self.workers_running = max(0, self.workers_running - 1)
                if self.workers_running == 0 and self.meta_dirty and not self.evicted:
                    should_save = True
                self.cond.notify_all()
            if should_save:
                self.save_meta()

    def read_chunk_wait(self, c: int, timeout_s: float = 45.0) -> bool:
        deadline = time.time() + timeout_s
        with self.cond:
            while c not in self.done:
                if self.evicted or self.fd is None:
                    return False
                if self.failed.get(c, 0) >= MAX_RETRIES:
                    return False
                rem = deadline - time.time()
                if rem <= 0:
                    return False
                self.cond.wait(timeout=min(rem, 1.0))
            return True

    def pread_range(self, offset: int, length: int) -> bytes:
        with self.cond:
            if self.evicted or self.fd is None:
                return b""
            fd = self.fd
            self.active_io += 1
        try:
            return os.pread(fd, length, offset)
        finally:
            with self.cond:
                self.active_io -= 1
                self.cond.notify_all()

    def pause_bg(self) -> None:
        with self.cond:
            self.stop_bg = True
            self.cond.notify_all()

    def destroy(self) -> None:
        with self.cond:
            self.evicted = True
            self.stop_bg = True
            deadline = time.time() + 5.0
            while self.active_io > 0 and time.time() < deadline:
                self.cond.wait(timeout=0.1)
            fd = self.fd
            self.fd = None
            self.cond.notify_all()
        if fd is not None:
            try:
                os.close(fd)
            except Exception:
                pass
        for p in (self.bin_path, self.meta_path):
            try:
                if os.path.exists(p):
                    os.remove(p)
            except Exception:
                pass


class CacheManager:
    """Coordinates active StreamEntry objects and 10 GB LRU disk eviction."""

    def __init__(self) -> None:
        os.makedirs(CACHE_DIR, exist_ok=True)
        self.lock = threading.Lock()
        self.entries: dict[str, StreamEntry] = {}
        self._load_existing_meta()
        threading.Thread(target=self._maintenance_loop, daemon=True).start()

    def _load_existing_meta(self) -> None:
        for fn in os.listdir(CACHE_DIR):
            if not fn.endswith(".meta.json"):
                continue
            key = fn[: -len(".meta.json")]
            bin_p = os.path.join(CACHE_DIR, f"{key}.bin")
            if not os.path.exists(bin_p):
                continue
            try:
                with open(os.path.join(CACHE_DIR, fn), "r", encoding="utf-8") as f:
                    meta = json.load(f)
                clen = int(meta["clen"])
                entry = StreamEntry(key, clen, meta.get("mime", "application/octet-stream"), "", "")
                self.entries[key] = entry
            except Exception:
                pass

    def disk_usage_bytes(self) -> int:
        total = 0
        try:
            for fn in os.listdir(CACHE_DIR):
                if fn.endswith(".bin"):
                    try:
                        st = os.stat(os.path.join(CACHE_DIR, fn))
                        total += st.st_blocks * 512
                    except OSError:
                        pass
        except OSError:
            pass
        return total

    def evict_if_needed(self) -> None:
        used = self.disk_usage_bytes()
        if used <= MAX_CACHE_BYTES:
            return
        with self.lock:
            candidates = sorted(
                self.entries.values(),
                key=lambda e: e.last_access,
            )
            now = time.time()
            for entry in candidates:
                if used <= TARGET_CACHE_BYTES:
                    break
                if entry.workers_running > 0 and (now - entry.last_access) < 10:
                    continue
                try:
                    sz = os.stat(entry.bin_path).st_blocks * 512
                except OSError:
                    sz = 0
                self.entries.pop(entry.key, None)
                entry.destroy()
                used = max(0, used - sz)
                log(f"EVICT key={entry.key} freed={sz/1024/1024:.1f}MB disk={used/1024/1024:.1f}MB")

    def _maintenance_loop(self) -> None:
        while True:
            time.sleep(30)
            self.evict_if_needed()
            with self.lock:
                entries = list(self.entries.values())
            for e in entries:
                if e.meta_dirty:
                    e.save_meta()

    def get_or_create(
        self, key: str, clen: int, mime: str, host: str, base_query: str
    ) -> StreamEntry:
        with self.lock:
            entry = self.entries.get(key)
            if entry is None or entry.evicted or entry.clen != clen:
                entry = StreamEntry(key, clen, mime, host, base_query)
                self.entries[key] = entry
            active = [e for e in self.entries.values() if e.workers_running > 0 and e.bg_enabled and not e.stop_bg]
            if len(active) > MAX_ACTIVE_STREAMS:
                active.sort(key=lambda e: e.last_access)
                for old in active[: len(active) - MAX_ACTIVE_STREAMS]:
                    if old.key != key:
                        old.pause_bg()
                        log(f"PAUSE_BG key={old.key} (active>{MAX_ACTIVE_STREAMS})")
        self.evict_if_needed()
        return entry


CACHE = CacheManager()


class StreamCacheHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args) -> None:
        return

    def _send_cors(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, HEAD, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "*")
        self.send_header("Access-Control-Expose-Headers", "*")

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self._send_cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_HEAD(self) -> None:
        self._handle_request(send_body=False)

    def do_GET(self) -> None:
        self._handle_request(send_body=True)

    def _handle_health(self) -> None:
        used_mb = CACHE.disk_usage_bytes() / 1024 / 1024
        with CACHE.lock:
            active = sum(1 for e in CACHE.entries.values() if e.workers_running > 0)
            total = len(CACHE.entries)
        body = json.dumps(
            {
                "status": "ok",
                "cached_streams": total,
                "active_downloads": active,
                "disk_used_mb": round(used_mb, 2),
                "max_cache_gb": round(MAX_CACHE_BYTES / 1024**3, 2),
            }
        ).encode("utf-8")
        self.send_response(200)
        self._send_cors()
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _passthrough_no_clen(self, host: str, base_query: str, send_body: bool) -> None:
        conn = self._open_conn(host, timeout=20)
        headers = {"User-Agent": USER_AGENT}
        if "Range" in self.headers:
            headers["Range"] = self.headers["Range"]
        try:
            conn.request("GET" if send_body else "HEAD", f"/videoplayback?{base_query}", headers=headers)
            resp = conn.getresponse()
            self.send_response(resp.status)
            self._send_cors()
            for h in ("Content-Type", "Content-Length", "Content-Range", "Accept-Ranges"):
                val = resp.getheader(h)
                if val:
                    self.send_header(h, val)
            self.end_headers()
            if send_body:
                while True:
                    buf = resp.read(131072)
                    if not buf:
                        break
                    self.wfile.write(buf)
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            conn.close()

    def _handle_request(self, send_body: bool) -> None:
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/health":
            self._handle_health()
            return

        qs = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
        host = qs.get("host", [""])[0]
        if not host:
            msg = b"Missing host parameter"
            self.send_response(400)
            self._send_cors()
            self.send_header("Content-Length", str(len(msg)))
            self.end_headers()
            if send_body:
                self.wfile.write(msg)
            return

        base_query = strip_query_params(parsed.query, {"host", "range"})
        clen_str = qs.get("clen", ["0"])[0]
        clen = int(clen_str) if clen_str.isdigit() else 0
        if clen <= 0:
            self._passthrough_no_clen(host, strip_query_params(parsed.query, {"host"}), send_body)
            return

        mime = qs.get("mime", ["application/octet-stream"])[0]
        itag = qs.get("itag", [""])[0]
        lmt = qs.get("lmt", [""])[0]
        dur = qs.get("dur", [""])[0]
        vid = qs.get("id", [""])[0]
        key_raw = f"{lmt or vid}_{itag}_{clen}_{dur}"
        key = hashlib.sha256(key_raw.encode("utf-8")).hexdigest()[:24]

        q_range = qs.get("range", [""])[0]
        h_range = self.headers.get("Range", "")
        is_http_range = False
        if q_range:
            rng = parse_range_tuple(q_range, clen)
            if rng is None:
                self.send_response(416)
                self._send_cors()
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            start, end = rng
        elif h_range.startswith("bytes="):
            rng = parse_range_tuple(h_range[6:].split(",", 1)[0], clen)
            if rng is None:
                self.send_response(416)
                self._send_cors()
                self.send_header("Content-Range", f"bytes */{clen}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            start, end = rng
            is_http_range = True
        else:
            start, end = 0, clen - 1

        req_len = end - start + 1
        c_start = start // CHUNK_SIZE
        c_end = end // CHUNK_SIZE
        needed = list(range(c_start, c_end + 1))
        is_media_read = end >= 65536

        entry = CACHE.get_or_create(key, clen, mime, host, base_query)
        cache_status = entry.touch_and_ensure_workers(
            needed, host, base_query, allow_bg=send_body, is_media_read=is_media_read
        )

        if not send_body:
            self.send_response(206 if is_http_range else 200)
            self._send_cors()
            self.send_header("Content-Type", mime)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(req_len))
            if is_http_range:
                self.send_header("Content-Range", f"bytes {start}-{end}/{clen}")
            self.send_header("X-Stream-Cache", cache_status)
            self.end_headers()
            return

        if not entry.read_chunk_wait(needed[0], timeout_s=45.0):
            err = b"Upstream stream chunk unavailable"
            self.send_response(502)
            self._send_cors()
            self.send_header("Content-Length", str(len(err)))
            self.end_headers()
            self.wfile.write(err)
            return

        self.send_response(206 if is_http_range else 200)
        self._send_cors()
        self.send_header("Content-Type", mime)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(req_len))
        if is_http_range:
            self.send_header("Content-Range", f"bytes {start}-{end}/{clen}")
        self.send_header("X-Stream-Cache", cache_status)
        self.send_header("Cache-Control", "private")
        self.end_headers()

        pos = start
        try:
            for c in needed:
                if not entry.read_chunk_wait(c, timeout_s=45.0):
                    break
                c_off, c_hi = entry.chunk_bounds(c)
                read_from = max(pos, c_off)
                read_to = min(end, c_hi)
                while read_from <= read_to:
                    step = min(524288, read_to - read_from + 1)
                    buf = entry.pread_range(read_from, step)
                    if not buf:
                        return
                    self.wfile.write(buf)
                    read_from += len(buf)
                    pos = read_from
        except (BrokenPipeError, ConnectionResetError):
            pass


class ReusableThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


if __name__ == "__main__":
    proxy_desc = f"{PROXY_HOST}:{PROXY_PORT}" if (PROXY_HOST and PROXY_PORT) else "direct"
    log(
        f"Starting Piped stream-cache on :{LISTEN_PORT} "
        f"(proxy={proxy_desc}, max={MAX_CACHE_BYTES/1024**3:.1f}GB, "
        f"chunk={CHUNK_SIZE//1024//1024}MB, workers={WORKERS_PER_STREAM})"
    )
    server = ReusableThreadingHTTPServer(("0.0.0.0", LISTEN_PORT), StreamCacheHandler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
