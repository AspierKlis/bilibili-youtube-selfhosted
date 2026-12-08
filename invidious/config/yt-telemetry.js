(function () {
  "use strict";

  // 安装 guard：sub_filter_once off 会重复注入，二次执行会重装 fetch 包装/定时器/splash
  if (window.__ytTelemetryInstalled) return;
  window.__ytTelemetryInstalled = true;

  var d = document;
  var _fetch = window.fetch;
  var _XHR = window.XMLHttpRequest;
  var apiSeen = false;
  var offlineSince = 0;

  function ready() {
    return Boolean(d.querySelector("nav,main,article,#player-wrapper,form"));
  }
  // 只用 DOM 判据。apiSeen 会在任何 /api/v1/ 成功（含预取）后置位且永不重置，
  // 会把"API 通了但首屏没渲染"误判为存活，导致白屏不被恢复。
  function alive() { return ready(); }
  function path(u) {
    try { return String(u || "").replace(/^https?:\/\/[^\/]+/, "").replace(/^\/\/[^\/]+/, "").split("?")[0].slice(0, 80); }
    catch (e) { return ""; }
  }
  function sameOrigin(u) {
    try {
      var s = String(u || "");
      if (s.indexOf("//") === 0) return false;
      if (s.charAt(0) === "/") return true;
      if (s.indexOf(location.origin + "/") === 0 || s === location.origin) return true;
      return false;
    } catch (e) { return false; }
  }
  var SKIP_RE = /^\/(yt-telemetry|api\/recsys\/|videoplayback|companion\/|vi\/|vi_webp\/|ggpht\/|_app\/|sb\/|api\/manifest\/|sw\.js|gate|latest_version)/;
  function isSelf(u) { return SKIP_RE.test(path(u)); }

  // ================= IndexedDB 持久化 =================
  var DB_NAME = "yt_tel";
  var STORE = "ev";
  var MAX_EVENTS = 500;
  var MEM_CAP = 100;
  var db = null;
  var memBuf = [];
  var dbReady = false;

  function openDB() {
    return new Promise(function (resolve) {
      try {
        var req = indexedDB.open(DB_NAME, 1);
        req.onupgradeneeded = function (e) {
          var s = e.target.result.createObjectStore(STORE, { keyPath: "id", autoIncrement: true });
          s.createIndex("t", "t", { unique: false });
        };
        req.onsuccess = function (e) {
          db = e.target.result; dbReady = true;
          db.onclose = function () { db = null; dbReady = false; };
          db.onversionchange = function () { db.close(); db = null; dbReady = false; };
          resolve();
        };
        req.onerror = function () { resolve(); };
        req.onblocked = function () { resolve(); };
      } catch (e) { resolve(); }
    });
  }

  // 返回 Promise：崩溃路径需要等待落盘完成（有上限）再刷新
  function writeBuf() {
    if (!memBuf.length) return Promise.resolve();
    if (!db) {
      if (memBuf.length > MEM_CAP) memBuf.splice(0, memBuf.length - MEM_CAP);
      return Promise.resolve();
    }
    var batch = memBuf.slice(0);
    return new Promise(function (resolve) {
      try {
        var tx = db.transaction(STORE, "readwrite");
        var st = tx.objectStore(STORE);
        batch.forEach(function (ev) { st.add(ev); });
        tx.oncomplete = function () {
          memBuf.splice(0, batch.length);
          pruneDB();
          resolve();
        };
        tx.onerror = function () { resolve(); };
        tx.onabort = function () { resolve(); };
      } catch (e) { resolve(); }
    });
  }

  function pruneDB() {
    if (!db) return;
    try {
      var tx = db.transaction(STORE, "readwrite");
      var st = tx.objectStore(STORE);
      var cnt = st.count();
      cnt.onsuccess = function () {
        var n = cnt.result;
        if (n <= MAX_EVENTS) return;
        var excess = n - MAX_EVENTS;
        var cur = st.openCursor();
        var deleted = 0;
        cur.onsuccess = function (e) {
          var c = e.target.result;
          if (c && deleted < excess) { c.delete(); deleted++; c.continue(); }
        };
      };
    } catch (e) {}
  }

  var errCount = 0;
  var errWindow = 0;
  var lastErrMsg = "";
  var lastErrTime = 0;

  function push(ev) {
    ev.t = Math.round(performance.now());
    if (ev.k === "js_err") {
      var now = Date.now();
      if (now - errWindow > 10000) { errCount = 0; errWindow = now; }
      if (errCount >= 10) return;
      if (ev.m === lastErrMsg && now - lastErrTime < 5000) return;
      lastErrMsg = ev.m; lastErrTime = now; errCount++;
    }
    memBuf.push(ev);
    if (memBuf.length > MEM_CAP) memBuf.splice(0, memBuf.length - MEM_CAP);
    if (memBuf.length >= 30) writeBuf();
  }

  function readEvents(limit) {
    return new Promise(function (resolve) {
      if (!db) { resolve([]); return; }
      try {
        var tx = db.transaction(STORE, "readonly");
        var st = tx.objectStore(STORE);
        var out = [];
        var cur = st.openCursor();
        cur.onsuccess = function (e) {
          var c = e.target.result;
          if (c && out.length < limit) { out.push(c.value); c.continue(); }
          else resolve(out);
        };
        cur.onerror = function () { resolve(out); };
      } catch (e) { resolve([]); }
    });
  }

  function deleteEvents(ids) {
    if (!db || !ids.length) return;
    try {
      var tx = db.transaction(STORE, "readwrite");
      var st = tx.objectStore(STORE);
      ids.forEach(function (id) { st.delete(id); });
    } catch (e) {}
  }

  // ================= 发送 =================
  var flushing = false;

  function serialize(events) {
    return JSON.stringify(events.map(function (e) {
      var o = { t: e.t, k: e.k };
      for (var key in e) if (key !== "id" && key !== "t" && key !== "k") o[key] = e[key];
      return o;
    }));
  }

  function flush(bestEffort) {
    if (flushing) return;
    flushing = true;
    writeBuf();

    if (!dbReady && memBuf.length) {
      var body = serialize(memBuf.slice(0, 50));
      var blob = new Blob([body], { type: "application/json" });
      if (blob.size > 32768) { flushing = false; return; }
      try {
        if (bestEffort && navigator.sendBeacon) {
          navigator.sendBeacon("/yt-telemetry", blob);
        } else if (_fetch) {
          _fetch("/yt-telemetry", { method: "POST", body: body, keepalive: true,
            headers: { "Content-Type": "application/json" } })
            .then(function (r) { if (r && r.ok) memBuf.splice(0, 50); flushing = false; })
            .catch(function () { flushing = false; });
          return;
        }
      } catch (e) {}
      flushing = false;
      return;
    }

    readEvents(50).then(function (events) {
      if (!events.length) { flushing = false; return; }
      var body = serialize(events);
      var blob = new Blob([body], { type: "application/json" });
      while (blob.size > 32768 && events.length > 1) {
        events = events.slice(0, Math.max(1, Math.floor(events.length * 32768 / blob.size)));
        body = serialize(events);
        blob = new Blob([body], { type: "application/json" });
      }
      if (blob.size > 32768) { flushing = false; return; }
      var ids = events.map(function (e) { return e.id; });

      if (bestEffort && navigator.sendBeacon) {
        // sendBeacon 无法读响应（429/失败也返回 true），删掉就等于永久丢证据。
        // 改为不删：留待下次正常 fetch 收到 ok 后再清理，保证至少投递一次。
        try { navigator.sendBeacon("/yt-telemetry", blob); } catch (e) {}
        flushing = false;
        return;
      }

      if (_fetch) {
        _fetch("/yt-telemetry", { method: "POST", body: body, keepalive: true,
          headers: { "Content-Type": "application/json" } })
          .then(function (r) {
            if (r && r.ok) deleteEvents(ids);
            flushing = false;
          })
          .catch(function () { flushing = false; });
      } else {
        flushing = false;
      }
    }).catch(function () { flushing = false; });
  }

  // ================= 请求追踪 =================
  function maybeRecord(u, status, t0) {
    var ms = Math.round(performance.now() - t0);
    if (status === 0) push({ k: "req_fail", u: path(u), s: 0, ms: ms });
    else if (status >= 400) push({ k: "req_err", u: path(u), s: status, ms: ms });
    else if (ms > 2000) push({ k: "req_slow", u: path(u), s: status, ms: ms });
    if (/\/api\/v1\//.test(String(u || "")) && status >= 200 && status < 400) apiSeen = true;
  }

  if (_fetch) {
    window.fetch = function (input, init) {
      var u = (input && input.url) ? input.url : String(input);
      if (!sameOrigin(u) || isSelf(u)) return _fetch.apply(this, arguments);
      var t0 = performance.now();
      var timer = setTimeout(function () { push({ k: "req_timeout", u: path(u), ms: 15000 }); }, 15000);
      var aborted = false;
      if (init && init.signal) {
        init.signal.addEventListener("abort", function () { aborted = true; }, { once: true });
      }
      return _fetch.apply(this, arguments).then(function (r) {
        clearTimeout(timer);
        maybeRecord(u, r ? r.status : 0, t0);
        return r;
      }, function (err) {
        clearTimeout(timer);
        if (!aborted) {
          push({ k: "req_fail", u: path(u), e: String((err && err.message) || err).slice(0, 50),
            ms: Math.round(performance.now() - t0) });
        }
        throw err;
      });
    };
  }

  if (_XHR) {
    var _open = _XHR.prototype.open;
    var _send = _XHR.prototype.send;
    _XHR.prototype.open = function (m, u) {
      this._yt_u = u;
      this._yt_async = arguments.length > 2 ? arguments[2] !== false : true;
      return _open.apply(this, arguments);
    };
    _XHR.prototype.send = function () {
      var u = this._yt_u;
      if (!sameOrigin(u) || isSelf(u) || !this._yt_async) return _send.apply(this, arguments);
      var self = this;
      var t0 = performance.now();
      var timer = setTimeout(function () { push({ k: "req_timeout", u: path(u), ms: 15000 }); }, 15000);
      var handler = function () {
        clearTimeout(timer);
        self.removeEventListener("loadend", handler);
        maybeRecord(u, self.status, t0);
      };
      this.addEventListener("loadend", handler);
      return _send.apply(this, arguments);
    };
  }

  // ================= 图片追踪 =================
  var watched = new WeakMap();

  function watchImg(img) {
    var src = img.getAttribute("src");
    if (!src || src.indexOf("data:") === 0) return;
    var prev = watched.get(img);
    if (prev === src) return;
    watched.set(img, src);
    if (!img.isConnected) return;
    var timer = setTimeout(function () {
      if (!img.complete && img.isConnected) push({ k: "img_stall", u: path(src) });
    }, 10000);
    img.addEventListener("load", function () { clearTimeout(timer); }, { once: true });
    img.addEventListener("error", function () {
      clearTimeout(timer);
      push({ k: "img_fail", u: path(src) });
    }, { once: true });
  }

  try {
    var mo = new MutationObserver(function (muts) {
      for (var i = 0; i < muts.length; i++) {
        var m = muts[i];
        if (m.type === "attributes" && m.target.tagName === "IMG") {
          watchImg(m.target);
          continue;
        }
        for (var j = 0; j < m.addedNodes.length; j++) {
          var n = m.addedNodes[j];
          if (n.nodeType !== 1) continue;
          if (n.tagName === "IMG") watchImg(n);
          if (n.querySelectorAll) {
            var imgs = n.querySelectorAll("img");
            for (var k = 0; k < imgs.length; k++) watchImg(imgs[k]);
          }
        }
      }
    });
    mo.observe(d.documentElement, { childList: true, subtree: true, attributes: true, attributeFilter: ["src"] });
    var existing = d.querySelectorAll("img");
    for (var i = 0; i < existing.length; i++) watchImg(existing[i]);
  } catch (e) {}

  // ================= 页面生命周期 =================
  try {
    var nav = performance.getEntriesByType("navigation")[0];
    if (nav) {
      push({ k: "nav",
        dns: Math.round(nav.domainLookupEnd - nav.domainLookupStart),
        tcp: Math.round(nav.connectEnd - nav.connectStart),
        tls: Math.round(nav.secureConnectionStart ? nav.connectEnd - nav.secureConnectionStart : 0),
        ttfb: Math.round(nav.responseStart - nav.requestStart),
        total: Math.round(nav.loadEventEnd || nav.duration) });
    }
  } catch (e) {}

  try {
    if (window.PerformanceObserver) {
      new PerformanceObserver(function (list) {
        list.getEntries().forEach(function (e) {
          if (e.name === "first-contentful-paint") push({ k: "fcp", ms: Math.round(e.startTime) });
        });
      }).observe({ type: "paint", buffered: true });
    }
  } catch (e) {}

  // page_blank 只由 watchdog 记录一次；此处不再设重复定时器，
  // 避免同一次白屏产生 dom/watchdog 两条证据。

  window.addEventListener("error", function (e) {
    var t = e.target;
    if (t && t !== window && t.tagName) {
      // 资源加载失败不冒泡，靠 capture 捕获；至少记录 SCRIPT/LINK
      if (t.tagName === "SCRIPT" || t.tagName === "LINK") {
        push({ k: "res_err", tag: t.tagName.toLowerCase(), u: path(t.src || t.href || "") });
      }
      return;
    }
    push({ k: "js_err", m: String(e.message || "").slice(0, 100), s: path(e.filename || ""),
      st: String((e.error && e.error.stack) || "").slice(0, 300) });
  }, true);
  window.addEventListener("unhandledrejection", function (e) {
    push({ k: "js_err", m: String((e.reason && e.reason.message) || e.reason || "").slice(0, 100) });
  });

  window.addEventListener("offline", function () {
    offlineSince = Date.now();
    push({ k: "offline" });
  });
  window.addEventListener("online", function () {
    push({ k: "online", dur: offlineSince ? Date.now() - offlineSince : 0 });
    offlineSince = 0;
    flush(false);
  });
  d.addEventListener("visibilitychange", function () {
    if (d.visibilityState === "hidden") { writeBuf(); flush(true); }
  });
  window.addEventListener("pagehide", function () { writeBuf(); flush(true); });

  // ================= UX：splash + retryThumbs =================
  var light = window.matchMedia && window.matchMedia("(prefers-color-scheme: light)").matches;
  var bg = light ? "#fdf8fd" : "#141316";

  function retryThumbs() {
    var imgs = d.querySelectorAll('img[src*="/vi/"]');
    var queue = [];
    for (var i = 0; i < imgs.length; i++) {
      var im = imgs[i];
      if (!im.complete || im.naturalWidth > 0) continue;
      if (Number(im.getAttribute("data-yt-retry") || "0") >= 2) continue;
      queue.push(im);
    }
    queue.slice(0, 3).forEach(function (im, idx) {
      setTimeout(function () {
        var n = Number(im.getAttribute("data-yt-retry") || "0") + 1;
        im.setAttribute("data-yt-retry", String(n));
        var src = im.getAttribute("src") || "";
        if (!src) return;
        var base = src.replace(/([?&])_r=\d+/, "").replace(/[?&]$/, "");
        im.src = base + (base.indexOf("?") === -1 ? "?" : "&") + "_r=" + n;
      }, idx * 300);
    });
  }
  setInterval(retryThumbs, 5000);
  d.addEventListener("DOMContentLoaded", function () { setTimeout(retryThumbs, 1200); });

  // ---- 自动重试状态（版本化 + 绑定 URL，避免一次失败抑制后续所有导航）----
  var RETRY_KEY = "ytBootRetryV2";

  function clearRetry() {
    try { sessionStorage.removeItem(RETRY_KEY); } catch (e) {}
  }
  function readRetry() {
    try { return JSON.parse(sessionStorage.getItem(RETRY_KEY) || "null"); } catch (e) { return null; }
  }
  // 只有在「同一 URL 且本次是 reload」时才算已用掉重试机会
  function alreadyRetried() {
    var s = readRetry();
    if (!s || s.n !== 1) return false;
    if (s.href !== location.href) return false;
    var t = "";
    try {
      var nav = performance.getEntriesByType("navigation")[0];
      t = nav ? nav.type : "";
    } catch (e) {}
    return !t || t === "reload" || t === "back_forward";
  }

  if (ready()) clearRetry();

  if (!ready()) {
    var style = d.createElement("style");
    style.textContent = "@keyframes ytbs{to{transform:rotate(360deg)}}";
    (d.head || d.documentElement).appendChild(style);
    var ov = d.createElement("div");
    ov.id = "yt-boot-splash";
    ov.style.cssText = "position:fixed;top:0;left:0;right:0;bottom:0;z-index:99998;display:flex;align-items:center;" +
      "justify-content:center;background:" + bg + ";transition:opacity .18s ease";
    var sp = d.createElement("div");
    sp.style.cssText = "width:36px;height:36px;border-radius:50%;border:3px solid rgba(208,188,255,.25);" +
      "border-top-color:#D0BCFF;animation:ytbs .8s linear infinite";
    ov.appendChild(sp);
    function mount() { if (d.body) d.body.insertBefore(ov, d.body.firstChild); }
    if (d.body) mount(); else d.addEventListener("DOMContentLoaded", mount);
    function hideSplash() {
      ov.style.opacity = "0";
      setTimeout(function () { if (ov.parentNode) ov.remove(); }, 180);
    }
    var iv = setInterval(function () {
      // 存活即清标记：否则重试成功的那次页面会残留标记，压制后续无关故障
      if (alive()) { clearInterval(iv); clearRetry(); hideSplash(); }
    }, 120);
    setTimeout(function () {
      clearInterval(iv);
      if (alive()) {
        hideSplash();
        clearRetry();
        return;
      }

      // 真正的首屏失败：记录证据
      push({ k: "page_blank", ms: 8000, from: "watchdog",
        href: location.pathname + location.search });

      var retried = alreadyRetried();

      // 先等 IndexedDB 落盘（上限 600ms），再尽力上报 + 决定是否刷新，
      // 避免 page_blank/js_err 证据还留在内存里就被 reload 丢掉
      function decide() {
        try { flush(true); } catch (e) {}

        if (retried) {
          // 已重试过仍失败：保留耗尽态，不再自动刷新，交给用户手动处理
          hideSplash();
          return;
        }

        // 第一次失败：写标记后真正刷新
        try {
          sessionStorage.setItem(RETRY_KEY, JSON.stringify({ href: location.href, n: 1, t: Date.now() }));
        } catch (e) {
          // sessionStorage 不可用则无法限制次数，失败关闭：不刷新，避免无限循环
          hideSplash();
          return;
        }
        hideSplash();
        location.reload();
      }
      var settled = false;
      function once() { if (!settled) { settled = true; decide(); } }
      try { writeBuf().then(once, once); } catch (e) { once(); }
      setTimeout(once, 600);
    }, 8000);
  }

  // ================= 启动 =================
  openDB().then(function () {
    writeBuf();
    setTimeout(function () { flush(false); }, 10000);
    setInterval(function () { flush(false); }, 60000);
    setInterval(writeBuf, 5000);
  });
})();