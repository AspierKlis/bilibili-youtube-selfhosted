(function () {
  var d = document;
  var KEY = "ytBootTries";

  function ready() {
    return Boolean(d.querySelector("nav,main,article,#player-wrapper,form"));
  }

  function getTries() {
    try {
      var v = JSON.parse(sessionStorage.getItem(KEY) || "null");
      if (v && Date.now() - v.t < 30000) return v.n;
    } catch (e) {}
    return 0;
  }
  function setTries(n) {
    try { sessionStorage.setItem(KEY, JSON.stringify({ n: n, t: Date.now() })); } catch (e) {}
  }
  function clearTries() {
    try { sessionStorage.removeItem(KEY); } catch (e) {}
  }

  // ================= 客户端监控 =================
  // 记录每次请求的成败与耗时，存 localStorage，联网后回传 /yt-telemetry
  var TEL_KEY = "ytTelBuf";
  var TEL_MAX = 200;
  var telOk = 0;
  var TEL_SID = (function () {
    try {
      var s = sessionStorage.getItem("ytTelSid");
      if (!s) { s = String(Date.now()); sessionStorage.setItem("ytTelSid", s); }
      return s;
    } catch (e) { return String(Date.now()); }
  })();

  function telRead() {
    try { return JSON.parse(localStorage.getItem(TEL_KEY) || "[]") || []; } catch (e) { return []; }
  }
  function telWrite(arr) {
    try { localStorage.setItem(TEL_KEY, JSON.stringify(arr.slice(-TEL_MAX))); } catch (e) {}
  }
  // 自埋点流量一律不记录。yt-cloud-storage 劫持了 localStorage.setItem，
  // 任何 telPush 都会被翻译成一次 250ms 去抖的 account-state POST；而那次 POST 又会被
  // 下面的 fetch 包装记回缓冲，形成永不收敛的自激回路（实测占某客户端请求量 91%）。
  // 在 telPush 这一个收口点过滤，覆盖 PerformanceObserver / fetch / XHR 三条来源。
  var SELF_RE = /(^|\/)(yt-telemetry|api\/recsys\/)/;
  function telPush(ev) {
    if (ev && ev.u && SELF_RE.test(ev.u)) return;
    var b = telRead();
    b.push(ev);
    telWrite(b);
  }

  // 首屏是否真的在活动：拿到过任何 /api/v1/ 响应就算通。
  // 只有 DOM 选择器一个判据时，数据已到但 DOM 未及渲染的会话会被看门狗误杀重刷。
  var apiSeen = false;
  function alive() { return apiSeen || ready(); }
  function telPath(u) {
    try {
      var p = String(u || "").replace(/^https?:\/\/[^\/]+/, "");
      return p.split("?")[0].slice(0, 80);
    } catch (e) { return ""; }
  }
  function telB64(str) {
    try {
      var bytes = new TextEncoder().encode(str);
      var bin = "";
      for (var i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
      return btoa(bin);
    } catch (e) { return ""; }
  }
  function telFlush(force) {
    if (!navigator.onLine) return;
    // 默认只在链路活着时回传，避免离线期间反复撞墙；
    // 但 reload / 页面切后台这种"再不交就没了"的场合必须强发（telOk 初始为 0，否则永远不发）
    if (!force && Date.now() - telOk > 8000) return;
    var b = telRead();
    if (!b.length) return;
    var text = b.map(function (e) { return JSON.stringify(e); }).join("\n");
    var data = telB64(text);
    if (!data) return;
    var i = 0;
    var ok = true;
    while (data && ok) {
      var chunk = data.slice(0, 1200);
      data = data.slice(1200);
      i++;
      if (navigator.sendBeacon) {
        ok = navigator.sendBeacon("/yt-telemetry?s=" + TEL_SID + "&i=" + i + "&d=" + encodeURIComponent(chunk));
      } else {
        ok = false;
      }
    }
    if (ok) telWrite([]);
  }

  try {
    var nav = performance.getEntriesByType("navigation")[0];
    if (nav) {
      telPush({
        t: 0, k: "nav",
        dns: Math.round(nav.domainLookupEnd - nav.domainLookupStart),
        tcp: Math.round(nav.connectEnd - nav.connectStart),
        tls: Math.round(nav.secureConnectionStart ? nav.connectEnd - nav.secureConnectionStart : 0),
        ttfb: Math.round(nav.responseStart - nav.requestStart),
        total: Math.round(nav.loadEventEnd || nav.duration)
      });
    }
  } catch (e) {}

  try {
    if (window.PerformanceObserver) {
      new PerformanceObserver(function (list) {
        list.getEntries().forEach(function (e) {
          telPush({
            t: Math.round(e.startTime), k: "res", u: telPath(e.name),
            ms: Math.round(e.duration), sz: e.transferSize || 0
          });
        });
      }).observe({ type: "resource", buffered: true });
    }
  } catch (e) {}

  window.addEventListener("error", function (e) {
    var t = e.target;
    if (!t || t === window || !t.tagName) return;
    // Materialious 的缩略图用 IntersectionObserver 进场后才赋 src，挂载时属性是空串；
    // 空 src 按 HTML 规范解析成当前文档 URL，必然触发一次 onerror，且 telPath 剥掉域名后
    // 看起来就像 "/"。那是懒加载占位，不是加载失败——只统计元素自带非空 src/href 的情况。
    var raw = (t.getAttribute && (t.getAttribute("src") || t.getAttribute("href"))) || "";
    if (!raw) return;
    telPush({ t: Math.round(performance.now()), k: "err", tag: t.tagName, u: telPath(raw) });
  }, true);

  var of = window.fetch;
  if (of) {
    window.fetch = function () {
      var t0 = performance.now();
      var arg = arguments[0];
      var u = arg && arg.url ? arg.url : arg;
      return of.apply(this, arguments).then(function (r) {
        if (r && r.ok) {
          telOk = Date.now();
          if (/\/api\/v1\//.test(String(u || ""))) apiSeen = true;
        }
        telPush({ t: Math.round(t0), k: "f", u: telPath(u), s: r ? r.status : 0, ms: Math.round(performance.now() - t0) });
        return r;
      }, function (err) {
        telPush({
          t: Math.round(t0), k: "f", u: telPath(u), s: -1,
          ms: Math.round(performance.now() - t0),
          e: String((err && err.message) || err).slice(0, 50)
        });
        throw err;
      });
    };
  }

  var ox = window.XMLHttpRequest && window.XMLHttpRequest.prototype.open;
  if (ox) {
    window.XMLHttpRequest.prototype.open = function (m, u) {
      var t0 = performance.now();
      this.addEventListener("loadend", function () {
        if (this.status >= 200 && this.status < 400) {
          telOk = Date.now();
          if (/\/api\/v1\//.test(String(u || ""))) apiSeen = true;
        }
        telPush({ t: Math.round(t0), k: "x", u: telPath(u), s: this.status, ms: Math.round(performance.now() - t0) });
      });
      return ox.apply(this, arguments);
    };
  }

  window.addEventListener("online", function () {
    telPush({ t: Math.round(performance.now()), k: "on" });
    telOk = Date.now();
    telFlush();
  });
  window.addEventListener("offline", function () {
    telPush({ t: Math.round(performance.now()), k: "off" });
  });
  d.addEventListener("visibilitychange", function () {
    if (d.visibilityState === "hidden") telFlush(true);
  });
  setInterval(telFlush, 30000);
  setTimeout(telFlush, 5000);
  // ==============================================

  var light = window.matchMedia && window.matchMedia("(prefers-color-scheme: light)").matches;
  var fg = light ? "#49454f" : "#cfc7dd";
  var bg = light ? "#fdf8fd" : "#141316";

  // ---- 封面批量补拉 ----
  function retryThumbs() {
    var imgs = d.querySelectorAll('img[src*="/vi/"]');
    var queue = [];
    for (var i = 0; i < imgs.length; i++) {
      var im = imgs[i];
      if (!im.complete || im.naturalWidth > 0) continue;
      var tries = Number(im.getAttribute("data-yt-retry") || "0");
      if (tries >= 3) continue;
      queue.push(im);
    }
    queue.slice(0, 8).forEach(function (im, idx) {
      setTimeout(function () {
        var n = Number(im.getAttribute("data-yt-retry") || "0") + 1;
        im.setAttribute("data-yt-retry", String(n));
        var src = im.getAttribute("src") || "";
        if (!src) return;
        var base = src.replace(/([?&])_r=\d+/, "").replace(/[?&]$/, "");
        im.src = base + (base.indexOf("?") === -1 ? "?" : "&") + "_r=" + n;
      }, idx * 120);
    });
    return queue.length;
  }
  setInterval(retryThumbs, 2500);
  d.addEventListener("DOMContentLoaded", function () { setTimeout(retryThumbs, 1200); });

  // 4 秒后记录一次页面图片状态
  setTimeout(function () {
    try {
      var all = d.querySelectorAll("img");
      var bad = 0, real = 0;
      for (var i = 0; i < all.length; i++) {
        // 同样剔掉懒加载占位：src 属性为空的图片压根没发过请求
        if (!((all[i].getAttribute("src") || ""))) continue;
        real++;
        if (all[i].complete && all[i].naturalWidth === 0) bad++;
      }
      telPush({ t: Math.round(performance.now()), k: "img", n: real, bad: bad, ready: alive() ? 1 : 0 });
    } catch (e) {}
  }, 4000);

  if (ready()) { clearTries(); return; }

  // ---- 首屏兜底 ----
  var style = d.createElement("style");
  style.textContent = "@keyframes ytbs{to{transform:rotate(360deg)}}";
  (d.head || d.documentElement).appendChild(style);

  var ov = d.createElement("div");
  ov.id = "yt-boot-splash";
  ov.style.cssText = "position:fixed;inset:0;z-index:99998;display:flex;align-items:center;" +
    "justify-content:center;background:" + bg + ";transition:opacity .18s ease";

  var sp = d.createElement("div");
  sp.style.cssText = "width:36px;height:36px;border-radius:50%;border:3px solid rgba(208,188,255,.25);" +
    "border-top-color:#D0BCFF;animation:ytbs .8s linear infinite";
  ov.appendChild(sp);

  function mount() { if (d.body) d.body.insertBefore(ov, d.body.firstChild); }
  if (d.body) mount(); else d.addEventListener("DOMContentLoaded", mount);

  function hide() {
    if (!ov.parentNode) return;
    ov.style.opacity = "0";
    setTimeout(function () { if (ov.parentNode) ov.remove(); }, 180);
  }

  var iv = setInterval(function () {
    if (alive()) { clearInterval(iv); clearTries(); hide(); }
  }, 120);

  function showManual() {
    ov.innerHTML = "";
    var box = d.createElement("div");
    box.style.cssText = "text-align:center;font:14px/1.6 -apple-system,BlinkMacSystemFont,sans-serif;color:" + fg;

    var msg = d.createElement("div");
    msg.textContent = "网络不稳定，自动重试 3 次仍未成功";
    msg.style.cssText = "margin-bottom:16px";

    var btn = d.createElement("button");
    btn.type = "button";
    btn.textContent = "继续重试";
    btn.style.cssText = "padding:11px 26px;border:0;border-radius:999px;background:#D0BCFF;color:#1d1b20;" +
      "font-size:14px;font-weight:600;cursor:pointer";
    btn.onclick = function () { clearTries(); location.reload(); };

    box.appendChild(msg);
    box.appendChild(btn);
    ov.appendChild(box);
  }

  setTimeout(function () {
    if (alive()) { clearInterval(iv); clearTries(); hide(); return; }
    clearInterval(iv);
    var n = getTries();
    if (n < 3) {
      telPush({ t: Math.round(performance.now()), k: "boot", n: n + 1 });
      telFlush(true);
      setTries(n + 1);
      location.reload();
      return;
    }
    telPush({ t: Math.round(performance.now()), k: "boot", n: 99 });
    telFlush(true);
    showManual();
    var iv2 = setInterval(function () {
      if (alive()) { clearInterval(iv2); clearTries(); hide(); }
    }, 300);
  }, 6000);

  window.addEventListener("pageshow", function (e) {
    if (e.persisted && !alive()) { clearTries(); location.reload(); }
  });
})();
