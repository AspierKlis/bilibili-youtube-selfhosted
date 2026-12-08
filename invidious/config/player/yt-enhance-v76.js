(() => {
  "use strict";
  const STATE = {
    level: "balanced",
    homeMode: "rcmd",
    keywordCount: 0,
    ollamaOk: false,
    poolCount: 0,
    embeddedCount: 0,
    statusLoaded: false,
    keywordsCache: null,
    menuEl: null,
    modalBackdropEl: null,
    activeCardMeta: null,
    snackTimer: null,
    watchVid: null,
    playedSec: 0,
    sentMilestones: new Set(),
    lastPingSec: 0,
    reloadingHome: false,
    authenticated: false,
    user: null,
    authFingerprint: null,
    sessionSyncInFlight: false,
    recoEventMap: {},
  };

  const _origFetch = window.fetch.bind(window);
  window.fetch = async function (...args) {
    const resp = await _origFetch(...args);
    try {
      const url = typeof args[0] === "string" ? args[0] : (args[0] && args[0].url) || "";
      if (url.includes("/api/v1/popular") && resp.ok) {
        resp.clone().json().then((items) => {
          if (Array.isArray(items)) {
            items.forEach((it) => {
              if (it && it.videoId && it.recoEventId) {
                STATE.recoEventMap[it.videoId] = Number(it.recoEventId);
              }
            });
            setTimeout(() => enhanceHomepage(), 80);
          }
        }).catch(() => {});
      }
    } catch {}
    return resp;
  };

  const _visSent = new Set();
  const _visQueue = new Set();
  const _visTimers = new Map();
  let _visObserver = null;

  function _flushVisibleImpressions() {
    if (!_visQueue.size || !STATE.authenticated) return;
    const batch = Array.from(_visQueue);
    _visQueue.clear();
    _origFetch("/api/recsys/impressions/visible", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", ...readMaterialiousAuthHeader() },
      body: JSON.stringify({ event_ids: batch }),
      keepalive: true,
    }).catch(() => {});
  }

  function observeVisibleImpression(card, eid) {
    if (!eid || _visSent.has(eid) || typeof IntersectionObserver === "undefined") return;
    const target = card.querySelector("a[href*='/watch'] img, a[href*='/watch']") || card;
    target.dataset.obsRecoEventId = String(eid);
    if (!_visObserver) {
      _visObserver = new IntersectionObserver(
        (entries) => {
          entries.forEach((entry) => {
            const id = Number(entry.target.dataset.obsRecoEventId || entry.target.dataset.recoEventId || 0);
            if (!id || _visSent.has(id)) return;
            if (entry.isIntersecting && entry.intersectionRatio >= 0.5) {
              if (!_visTimers.has(id)) {
                _visTimers.set(
                  id,
                  setTimeout(() => {
                    _visTimers.delete(id);
                    if (!_visSent.has(id)) {
                      _visSent.add(id);
                      _visQueue.add(id);
                    }
                  }, 800)
                );
              }
            } else if (_visTimers.has(id)) {
              clearTimeout(_visTimers.get(id));
              _visTimers.delete(id);
            }
          });
        },
        { threshold: 0.3 }
      );
      setInterval(_flushVisibleImpressions, 2000);
      window.addEventListener("pagehide", _flushVisibleImpressions);
    }
    _visObserver.observe(target);
  }

  const PREFETCH_SEEN = new Map();
  let _hoverTimer = null;
  let _storesPromise = null;

  function extractVideoIdFromUrl(href) {
    if (!href) return "";
    try {
      const u = new URL(href, location.origin);
      if (u.pathname === "/watch") return u.searchParams.get("v") || "";
      const m = u.pathname.match(/^\/watch\/([A-Za-z0-9_-]{6,20})/);
      if (m) return m[1];
    } catch {}
    return "";
  }

  function readMaterialiousAuthToken() {
    try {
      const raw = localStorage.getItem("authToken");
      if (!raw || raw === "null") return "";
      const parsed = JSON.parse(raw);
      if (typeof parsed === "string") return parsed.trim();
      if (parsed && typeof parsed === "object" && typeof parsed.token === "string") {
        return parsed.token.trim();
      }
    } catch {
      try {
        const raw = localStorage.getItem("authToken");
        if (raw && raw !== "null" && !raw.startsWith("{")) return raw.trim();
      } catch {}
    }
    return "";
  }

  function readMaterialiousAuthHeader() {
    const tok = readMaterialiousAuthToken();
    if (!tok) return {};
    if (tok.startsWith("SID=")) return { "X-Invidious-SID": tok };
    return { Authorization: `Bearer ${tok}` };
  }

  function getMaterialiousStores() {
    if (!_storesPromise) {
      _storesPromise = import("/_app/immutable/chunks/D3SWB5WB.js").catch(() => null);
    }
    return _storesPromise;
  }

  function getFeedStore() {
    return getMaterialiousStores().then((m) => (m && m.y ? m.y : null));
  }

  function redirectToGateIfUnauthorized(resp) {
    if (resp && resp.status === 401 && location.pathname !== "/gate") {
      try {
        window.location.replace("/gate?next=" + encodeURIComponent(location.pathname + location.search));
      } catch {}
      return true;
    }
    return false;
  }

  async function syncRecoSession(force) {
    let raw = "";
    try {
      raw = localStorage.getItem("authToken") || "";
    } catch {}
    if (!force && raw === STATE.authFingerprint) return;
    if (STATE.sessionSyncInFlight) return;
    STATE.sessionSyncInFlight = true;
    const prevRaw = STATE.authFingerprint;
    STATE.authFingerprint = raw;
    try {
      const tok = readMaterialiousAuthToken();
      const resp = await fetch("/api/recsys/session", {
        method: "POST",
        credentials: "same-origin",
        headers: {
          "Content-Type": "application/json",
          ...readMaterialiousAuthHeader(),
        },
        body: JSON.stringify(tok ? {} : (prevRaw && prevRaw !== "null" ? { logout: true } : {})),
      });
      if (redirectToGateIfUnauthorized(resp)) return;
      if (resp.ok) {
        const d = await resp.json();
        if (prevRaw && prevRaw !== "null" && (!raw || raw === "null")) {
          window.location.replace("/gate-logout");
          return;
        }
        const prevUser = STATE.user;
        const prevAuth = STATE.authenticated;
        STATE.authenticated = Boolean(d && d.authenticated);
        STATE.user = STATE.authenticated && d.user ? String(d.user) : null;
        if (prevRaw !== null && (prevUser !== STATE.user || prevAuth !== STATE.authenticated)) {
          const oldBar = document.getElementById("yt-reco-home-bar");
          if (oldBar) oldBar.remove();
          if (location.pathname === "/" || location.pathname === "") {
            reloadHomeInPlace(true);
          }
        }
        fetchStatus(true);
      }
    } catch {} finally {
      STATE.sessionSyncInFlight = false;
    }
  }

  function getSunCoords() {
    try {
      const raw = localStorage.getItem("yt_sun_coords");
      if (raw) {
        const p = JSON.parse(raw);
        const la = Number(p && p.lat);
        const ln = Number(p && p.lng);
        if (Number.isFinite(la) && Number.isFinite(ln) && la >= -90 && la <= 90 && ln >= -180 && ln <= 180) {
          return { lat: la, lng: ln };
        }
      }
    } catch {}
    return { lat: 31.2304, lng: 121.4737 };
  }

  function setSunCoords(latVal, lngVal) {
    const la = parseFloat(String(latVal).trim());
    const ln = parseFloat(String(lngVal).trim());
    if (!Number.isFinite(la) || !Number.isFinite(ln) || la < -90 || la > 90 || ln < -180 || ln > 180) return null;
    try {
      localStorage.setItem("yt_sun_coords", JSON.stringify({ lat: la, lng: ln }));
    } catch {}
    return { lat: la, lng: ln };
  }

  function computeSunTimes(date, lat, lng) {
    const d = date || new Date();
    const doy = Math.floor((d - new Date(d.getFullYear(), 0, 0)) / 86400000);
    const rad = Math.PI / 180;
    const B = (360 / 365) * (doy - 81) * rad;
    const decl = 23.44 * rad * Math.sin(B);
    const eot = 9.87 * Math.sin(2 * B) - 7.53 * Math.cos(B) - 1.5 * Math.sin(B);
    const tzMin = -d.getTimezoneOffset();
    const lstm = (tzMin / 60) * 15;
    const tc = 4 * (lng - lstm) + eot;
    const cosH =
      (Math.cos(90.833 * rad) - Math.sin(lat * rad) * Math.sin(decl)) /
      (Math.cos(lat * rad) * Math.cos(decl));
    const fmt = (mins) => {
      const m = ((Math.round(mins) % 1440) + 1440) % 1440;
      return String(Math.floor(m / 60)).padStart(2, "0") + ":" + String(m % 60).padStart(2, "0");
    };
    if (cosH >= 1) return { sunriseText: "--:--", sunsetText: "--:--", isNight: true };
    if (cosH <= -1) return { sunriseText: "--:--", sunsetText: "--:--", isNight: false };
    const ha = Math.acos(cosH) / rad;
    const sr = Math.round(720 - 4 * ha - tc);
    const ss = Math.round(720 + 4 * ha - tc);
    const cur = d.getHours() * 60 + d.getMinutes();
    return { sunriseText: fmt(sr), sunsetText: fmt(ss), isNight: cur < sr || cur >= ss };
  }

  function getThemeMode() {
    try {
      const m = localStorage.getItem("yt_theme_mode");
      if (m === "light" || m === "dark" || m === "sun" || m === "system") return m;
    } catch {}
    return "system";
  }

  function resolveThemeIsDark(mode) {
    if (mode === "dark") return true;
    if (mode === "light") return false;
    if (mode === "sun") {
      const c = getSunCoords();
      return computeSunTimes(new Date(), c.lat, c.lng).isNight;
    }
    const mql = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;
    return Boolean(mql && mql.matches);
  }

  function getUiScale() {
    try {
      const s = parseFloat(localStorage.getItem("yt_ui_scale") || "1");
      if (Number.isFinite(s)) return Math.min(1.4, Math.max(0.6, Math.round(s * 20) / 20));
    } catch {}
    return 1;
  }

  function applyUiScale(val) {
    const clamped = Math.min(1.4, Math.max(0.6, Math.round(Number(val || 1) * 20) / 20));
    try {
      localStorage.setItem("yt_ui_scale", String(clamped));
    } catch {}
    if (document.documentElement) {
      document.documentElement.style.zoom = Math.abs(clamped - 1) > 0.01 ? String(clamped) : "";
    }
    return clamped;
  }

  function isAutoLiteDevice() {
    const ua = navigator.userAgent || "";
    const plat = navigator.platform || "";
    return /Android/i.test(ua) || (/Linux/i.test(plat + " " + ua) && (navigator.maxTouchPoints || 0) > 0);
  }

  function applyAndroidLiteMode() {
    let raw = "auto";
    try {
      const v = localStorage.getItem("yt_lite_mode");
      if (v === "1" || v === "0") raw = v;
    } catch {}
    const active = raw === "1" || (raw !== "0" && isAutoLiteDevice());
    if (document.documentElement) {
      document.documentElement.classList.toggle("yt-android-lite", active);
    }
    return raw;
  }

  if (!/iPad|Tablet/i.test(navigator.userAgent) &&
      /iPhone|iPod|Android.*Mobile|Windows Phone/i.test(navigator.userAgent)) {
    document.documentElement.classList.add("phone-video-layout");
  }

  function isMobilePhone() {
    const narrow = window.matchMedia
      ? window.matchMedia("(max-width: 768px)").matches
      : window.innerWidth <= 768;
    if (narrow) return true;
    const ua = navigator.userAgent || "";
    return /iPhone|iPod|Android.*Mobile|Windows Phone|BlackBerry|Opera Mini/i.test(ua) && window.innerWidth <= 960;
  }

  function syncMobilePhoneClass() {
    const isMobile = isMobilePhone();
    if (document.documentElement) {
      document.documentElement.classList.toggle("yt-mobile-phone", isMobile);
    }
    return isMobile;
  }

  const MD3_LIGHT_TOKENS = {
    "--surface": "#fdf8fd",
    "--surface-container-lowest": "#ffffff",
    "--surface-container-low": "#f7f2f7",
    "--surface-container": "#f2ecf1",
    "--surface-container-high": "#ece6eb",
    "--surface-container-highest": "#e6e1e6",
    "--on-surface": "#1c1b1e",
    "--on-surface-variant": "#49454e",
    "--primary-container": "#e9ddff",
    "--on-primary-container": "#22005d",
    "--secondary-container": "#e8def8",
    "--on-secondary-container": "#1e192b",
    "--tertiary-container": "#ffd9e3",
    "--on-tertiary-container": "#31101d",
  };
  const MD3_DARK_TOKENS = {
    "--surface": "#141316",
    "--surface-container-lowest": "#0f0d11",
    "--surface-container-low": "#1d1b20",
    "--surface-container": "#211f26",
    "--surface-container-high": "#2b2930",
    "--surface-container-highest": "#36343b",
    "--on-surface": "#e6e1e5",
    "--on-surface-variant": "#cac4d0",
    "--primary-container": "#4f378b",
    "--on-primary-container": "#e9ddff",
    "--secondary-container": "#4a4458",
    "--on-secondary-container": "#e8def8",
    "--tertiary-container": "#633b48",
    "--on-tertiary-container": "#ffd9e3",
  };

  function syncMd3SurfaceTokens(isDark) {
    if (!document.body) return;
    const tokens = isDark ? MD3_DARK_TOKENS : MD3_LIGHT_TOKENS;
    for (const [k, v] of Object.entries(tokens)) {
      document.body.style.setProperty(k, v);
    }
    document.body.style.backgroundColor = isDark ? "#141316" : "#fdf8fd";
    document.body.style.color = isDark ? "#e6e1e5" : "#1c1b1e";
  }

  function applySystemTheme(forceDark) {
    const isDark = typeof forceDark === "boolean" ? forceDark : resolveThemeIsDark(getThemeMode());
    const mode = isDark ? "dark" : "light";
    try {
      localStorage.setItem("darkMode", JSON.stringify(isDark));
    } catch {}
    if (document.documentElement) {
      document.documentElement.style.colorScheme = mode;
    }
    if (document.head) {
      let meta = document.getElementById("yt-dynamic-theme-color");
      if (!meta) {
        meta = document.createElement("meta");
        meta.id = "yt-dynamic-theme-color";
        meta.name = "theme-color";
        document.head.appendChild(meta);
      }
      meta.content = isDark ? "#141316" : "#fdf8fd";
    }
    try {
      const beer = globalThis.__BeerCssGlobals__;
      if (beer && beer.theme && typeof beer.theme.updateMode === "function") {
        beer.theme.updateMode(mode);
      }
    } catch {}
    if (document.body) {
      document.body.classList.toggle("dark", isDark);
      document.body.classList.toggle("light", !isDark);
      syncMd3SurfaceTokens(isDark);
    }
    getMaterialiousStores().then((m) => {
      try {
        if (m && m.rt && typeof m.rt.set === "function") {
          m.rt.set(isDark);
        }
      } catch {}
      setTimeout(() => syncMd3SurfaceTokens(isDark), 0);
    });
  }

  function initSystemThemeSync() {
    applyUiScale(getUiScale());
    applyAndroidLiteMode();
    syncMobilePhoneClass();
    const mql = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;
    const syncNow = () => applySystemTheme();
    syncNow();
    setTimeout(syncNow, 350);
    setInterval(() => {
      if (getThemeMode() === "sun") syncNow();
    }, 60000);
    if (mql) {
      if (typeof mql.addEventListener === "function") {
        mql.addEventListener("change", () => syncNow());
      } else if (typeof mql.addListener === "function") {
        mql.addListener(() => syncNow());
      }
    }
    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState === "visible") syncNow();
    });
    window.addEventListener("focus", syncNow);
  }

  async function reloadHomeInPlace(refresh = true, undo = false) {
    if (STATE.reloadingHome) return false;
    STATE.reloadingHome = true;
    try {
      const qs = undo ? "&undo=1" : (refresh ? "&refresh=1" : "");
      const [feedStore, resp] = await Promise.all([
        getFeedStore(),
        fetch(
          `/api/v1/popular?region=TW&hl=zh-CN${qs}&_t=${Date.now()}`,
          {
            cache: "no-store",
            credentials: "same-origin",
            headers: readMaterialiousAuthHeader(),
          }
        ),
      ]);
      if (feedStore && resp.ok) {
        const items = await resp.json();
        if (Array.isArray(items)) {
          document.querySelectorAll('.grid[role="navigation"] article[data-yt-reco-card="1"]').forEach((c) => {
            delete c.dataset.ytRecoCard;
            c.querySelectorAll(".yt-reco-more-btn").forEach((b) => b.remove());
          });
          feedStore.update((cur) => ({ ...(cur || {}), popular: items }));
          setTimeout(() => enhanceHomepage(), 50);
          return true;
        }
      }
    } catch {} finally {
      STATE.reloadingHome = false;
    }
    window.location.reload();
    return false;
  }


  function injectStyles() {
    if (document.getElementById("yt-reco-md3-style")) return;
    const style = document.createElement("style");
    style.id = "yt-reco-md3-style";
    style.textContent = `
      /* =====================================================================
       * Kazumi-Grade Google Material Design 3 (Expressive / Multi-Block)
       * 100% Opaque Tonal Surfaces · Zero Frosted Glass · Concentric R-Corners
       * ===================================================================== */
      @font-face {
        font-family: "YTMaterialSymbols";
        font-style: normal;
        font-weight: 100 700;
        font-display: block;
        src: url("/yt-fonts/material-symbols-outlined.woff2?v=1") format("woff2");
      }
      @font-face {
        font-family: "Material Symbols Outlined";
        font-style: normal;
        font-weight: 100 700;
        font-display: block;
        src: url("/yt-fonts/material-symbols-outlined.woff2?v=1") format("woff2");
      }
      @font-face {
        font-family: "Material Symbols Rounded";
        font-style: normal;
        font-weight: 100 700;
        font-display: block;
        src: url("/yt-fonts/material-symbols-rounded.woff2?v=1") format("woff2");
      }
      @font-face {
        font-family: "Material Symbols Sharp";
        font-style: normal;
        font-weight: 100 700;
        font-display: block;
        src: url("/yt-fonts/material-symbols-sharp.woff2?v=1") format("woff2");
      }
      i:not([class*="fa-"]),
      i.notranslate {
        font-family: "YTMaterialSymbols", "Material Symbols Outlined", "Material Symbols Rounded", "Material Symbols Sharp" !important;
        font-style: normal !important;
        font-weight: 400 !important;
        font-feature-settings: "liga" 1 !important;
        -webkit-font-feature-settings: "liga" 1 !important;
        font-variant-ligatures: normal !important;
        text-transform: none !important;
        letter-spacing: normal !important;
        word-wrap: normal !important;
        white-space: nowrap !important;
        direction: ltr !important;
        -webkit-font-smoothing: antialiased !important;
        overflow: hidden !important;
      }

      :root {
        --yt-md3-ease: cubic-bezier(0.2, 0, 0, 1);
      }

      *, *::before, *::after {
        -webkit-backdrop-filter: none !important;
        backdrop-filter: none !important;
        scrollbar-width: none !important;
      }

      /* Android Tablet / Learning Pad 60fps Lite Mode */
      html.yt-android-lite *,
      html.yt-android-lite *::before,
      html.yt-android-lite *::after {
        animation: none !important;
        transition: none !important;
        backdrop-filter: none !important;
        -webkit-backdrop-filter: none !important;
      }
      html.yt-android-lite nav#top-content,
      html.yt-android-lite nav.bottom,
      html.yt-android-lite nav#left-nav {
        transform: translateZ(0);
        will-change: transform;
      }
      html.yt-android-lite article:hover,
      html.yt-android-lite article:hover .thumbnail-image img {
        transform: none !important;
      }

      /* Responsive 5-6 Column Grid on Wide Screens / Zoomed-Out Views */
      @media (min-width: 960px) {
        .grid[role="navigation"] {
          display: grid !important;
          grid-template-columns: repeat(auto-fill, minmax(225px, 1fr)) !important;
          gap: 14px !important;
        }
        .grid[role="navigation"] > div {
          width: 100% !important;
          max-width: none !important;
          grid-column: span 1 / auto !important;
        }
      }

      body button#yt-mobile-grid-toggle { display: none !important; }
      html.phone-video-layout body button#yt-mobile-grid-toggle { display: inline-flex !important; }
      html.phone-video-layout #yt-reco-home-bar ~ .grid[role="navigation"] {
        display: grid !important;
        grid-template-columns: minmax(0, 1fr) !important;
      }
      html.phone-video-layout #yt-reco-home-bar.two-columns ~ .grid[role="navigation"] {
        grid-template-columns: repeat(2, minmax(0, 1fr)) !important;
        gap: 10px !important;
      }
      html.phone-video-layout #yt-reco-home-bar ~ .grid[role="navigation"] > * {
        grid-column: span 1 !important;
        min-width: 0;
        max-width: 100%;
      }

      body.dark {
        color-scheme: dark;
        --surface-container-highest: #36343b !important;
        --surface-container-high: #2b2930 !important;
        --surface-container: #211f26 !important;
        --surface-container-low: #1d1b20 !important;
        --on-surface: #e6e1e5 !important;
        --on-surface-variant: #cac4d0 !important;
      }
      body.dark .surface-container-highest,
      body.dark button.surface-container-highest,
      body.dark a.button.surface-container-highest,
      body.dark button.yt-bulk-btn {
        background-color: #36343b !important;
        color: #e6e1e5 !important;
      }
      body.light {
        color-scheme: light;
      }

      /* Mobile Watch Page: compact h5 title + separated collapsible description & comments */
      @media (max-width: 768px) {
        main#main-content h5.no-margin,
        main#main-content h4.no-margin {
          font-size: 16.5px !important;
          line-height: 1.38 !important;
          font-weight: 600 !important;
          margin: 10px 0 6px !important;
          display: -webkit-box !important;
          -webkit-line-clamp: 2 !important;
          -webkit-box-orient: vertical !important;
          overflow: hidden !important;
          cursor: pointer !important;
        }
        main#main-content h5.no-margin.yt-title-expanded,
        main#main-content h4.no-margin.yt-title-expanded {
          display: block !important;
          -webkit-line-clamp: unset !important;
          overflow: visible !important;
        }
      }
      article:has(> details > summary#description),
      article:has(> details > summary#comment-section),
      article:has(> details > summary#chapter-section) {
        margin-top: 14px !important;
        margin-bottom: 14px !important;
        padding: 14px 16px !important;
        border-radius: 16px !important;
        background-color: var(--surface-container) !important;
      }
      article:has(> details > summary#description) .description {
        font-size: 13.5px !important;
        line-height: 1.55 !important;
        color: var(--on-surface-variant) !important;
      }
      .yt-desc-toggle-hint {
        display: inline-block;
        margin-left: 8px;
        padding: 2px 9px;
        border-radius: 9999px;
        font-size: 11.5px;
        font-weight: 600;
        background: var(--secondary-container);
        color: var(--on-secondary-container);
        vertical-align: middle;
      }
      button.yt-desc-collapse-btn {
        margin-top: 10px !important;
        padding: 6px 14px !important;
        border-radius: 9999px !important;
        font-size: 12.5px !important;
        font-weight: 600 !important;
        background: var(--secondary-container) !important;
        color: var(--on-secondary-container) !important;
        border: none !important;
        cursor: pointer !important;
      }
      .comment-info > p.no-margin.yt-comment-clamped {
        display: -webkit-box !important;
        -webkit-line-clamp: 4 !important;
        -webkit-box-orient: vertical !important;
        overflow: hidden !important;
      }
      .comment-info > p.no-margin.yt-comment-clamped.yt-comment-expanded {
        display: block !important;
        -webkit-line-clamp: unset !important;
        overflow: visible !important;
      }
      button.yt-comment-toggle-btn {
        display: inline-block !important;
        margin: 4px 0 6px !important;
        padding: 2px 0 !important;
        border: none !important;
        background: transparent !important;
        color: var(--primary) !important;
        font-size: 13px !important;
        font-weight: 600 !important;
        cursor: pointer !important;
        height: auto !important;
        min-height: 0 !important;
      }

      @media (display-mode: standalone) {
        nav#top-content, nav.top {
          padding-top: env(safe-area-inset-top, 0px) !important;
        }
        nav.bottom {
          padding-bottom: env(safe-area-inset-bottom, 0px) !important;
        }
      }

      [class*="blur"], [class*="blur"].light, .dark [class*="blur"], [class*="blur"].dark {
        -webkit-backdrop-filter: none !important;
        backdrop-filter: none !important;
        background-color: var(--surface-container-high) !important;
        background-image: none !important;
      }

      .top-shadow, .bottom-shadow, .left-shadow, .right-shadow,
      .top-scrim, .bottom-scrim, .scrim, .tv-osd-top, .tv-osd-bottom {
        background-image: none !important;
        background: transparent !important;
      }

      .overlay, dialog::backdrop {
        -webkit-backdrop-filter: none !important;
        backdrop-filter: none !important;
        background-color: transparent !important;
      }

      html, body, main#main-content {
        background-color: var(--surface) !important;
      }
      body.light {
        background-color: #ffffff !important;
        color: #0f0f0f !important;
        --primary: #cc0000 !important;
        --on-primary: #ffffff !important;
        --background: #ffffff !important;
        --on-background: #0f0f0f !important;
        --surface: #ffffff !important;
        --surface-dim: #e5e5e5 !important;
        --surface-bright: #ffffff !important;
        --surface-container-lowest: #ffffff !important;
        --surface-container-low: #f6f6f6 !important;
        --surface-container: #f0f0f0 !important;
        --surface-container-high: #e7e7e7 !important;
        --surface-container-highest: #dedede !important;
        --on-surface: #0f0f0f !important;
        --on-surface-variant: #606060 !important;
        --primary-container: #ffd9dc !important;
        --on-primary-container: #410008 !important;
        --secondary-container: #f1e2e3 !important;
        --on-secondary-container: #2b1517 !important;
        --tertiary-container: #ffdad8 !important;
        --on-tertiary-container: #3b080b !important;
      }
      body.dark {
        background-color: #0f0f0f !important;
        color: #f1f1f1 !important;
        --primary: #ff3b4e !important;
        --on-primary: #ffffff !important;
        --background: #0f0f0f !important;
        --on-background: #f1f1f1 !important;
        --surface: #0f0f0f !important;
        --surface-dim: #0f0f0f !important;
        --surface-bright: #303030 !important;
        --surface-container-lowest: #090909 !important;
        --surface-container-low: #181818 !important;
        --surface-container: #1f1f1f !important;
        --surface-container-high: #272727 !important;
        --surface-container-highest: #303030 !important;
        --on-surface: #f1f1f1 !important;
        --on-surface-variant: #aaaaaa !important;
        --primary-container: #5c1018 !important;
        --on-primary-container: #ffd9dc !important;
        --secondary-container: #2c2324 !important;
        --on-secondary-container: #f5dddd !important;
        --tertiary-container: #4a1c20 !important;
        --on-tertiary-container: #ffdad8 !important;
      }
      html:has(body.light) {
        background-color: #ffffff !important;
      }
      html:has(body.dark) {
        background-color: #0f0f0f !important;
      }

      /* Top App Bar (Borderless Opaque Tonal Block) */
      nav#top-content, nav.top, header.fixed {
        background-color: var(--surface) !important;
        background-image: none !important;
        border: none !important;
        box-shadow: none !important;
      }
      nav#top-content .field, nav#top-content .search {
        background-color: var(--surface-container-high) !important;
        border-radius: 9999px !important;
        border: none !important;
        overflow: hidden !important;
        box-shadow: none !important;
      }
      nav#top-content .field > input, nav#top-content .search > input {
        background-color: transparent !important;
        border: none !important;
      }
      nav#top-content button, nav#top-content a.button {
        border-radius: 10px !important;
        background-color: var(--surface-container-high) !important;
        color: var(--on-surface) !important;
        border: none !important;
        box-shadow: none !important;
        transition: background-color 200ms var(--yt-md3-ease), color 200ms var(--yt-md3-ease), transform 160ms var(--yt-md3-ease) !important;
      }
      /* Kazumi Top-Left Mode Switcher */
      .yt-kazumi-mode-wrap {
        position: relative !important;
        display: inline-flex !important;
        align-items: center !important;
        margin-left: 6px !important;
      }
      body button#yt-kazumi-mode-btn {
        display: inline-flex !important;
        align-items: center !important;
        gap: 4px !important;
        height: 36px !important;
        padding: 0 12px !important;
        border-radius: 10px !important;
        background: var(--surface-container-high) !important;
        color: var(--on-surface) !important;
        font-size: 14px !important;
        font-weight: 600 !important;
        cursor: pointer !important;
      }
      .yt-kazumi-mode-menu {
        position: absolute !important;
        top: calc(100% + 6px) !important;
        left: 0 !important;
        z-index: 9999 !important;
        min-width: 140px !important;
        padding: 4px !important;
        border-radius: 12px !important;
        background: var(--surface-container-high) !important;
        box-shadow: 0 6px 20px rgb(0 0 0 / 28%) !important;
        display: none !important;
        flex-direction: column !important;
        gap: 2px !important;
      }
      .yt-kazumi-mode-menu.is-open {
        display: flex !important;
      }
      body .yt-kazumi-mode-menu button.yt-kazumi-mode-opt {
        width: 100% !important;
        display: flex !important;
        align-items: center !important;
        justify-content: flex-start !important;
        gap: 8px !important;
        padding: 8px 10px !important;
        height: auto !important;
        min-height: 34px !important;
        border-radius: 8px !important;
        background: transparent !important;
        color: var(--on-surface) !important;
        font-size: 13.5px !important;
        font-weight: 500 !important;
      }
      body .yt-kazumi-mode-menu button.yt-kazumi-mode-opt.is-active {
        background: var(--primary-container) !important;
        color: var(--on-primary-container) !important;
        font-weight: 600 !important;
      }
      nav#top-content button:hover, nav#top-content a.button:hover {
        background-color: var(--primary-container) !important;
        color: var(--on-primary-container) !important;
      }
      nav#top-content button:active, nav#top-content a.button:active {
        transform: scale(0.93) !important;
        border-radius: 9999px !important;
      }

      /* Left Navigation Rail (Borderless Tonal Container, Uniform Full-Tile Highlight) */
      nav#left-nav, nav.left, nav.bottom {
        background-color: var(--surface-container-low) !important;
        border: none !important;
        box-shadow: none !important;
      }
      nav#left-nav:not(.max), nav.left:not(.max) {
        min-inline-size: 84px !important;
        padding: 8px 6px !important;
      }
      body nav#left-nav:not(.max) > a,
      body nav.left:not(.max) > a,
      body nav.bottom:not(.max) > a {
        width: 68px !important;
        min-width: 68px !important;
        min-height: 58px !important;
        padding: 8px 4px !important;
        margin: 3px auto !important;
        gap: 4px !important;
        border-radius: 16px !important;
        display: flex !important;
        flex-direction: column !important;
        align-items: center !important;
        justify-content: center !important;
        color: var(--on-surface-variant) !important;
        background-color: transparent !important;
        transition: background-color 200ms var(--yt-md3-ease), color 200ms var(--yt-md3-ease), transform 160ms var(--yt-md3-ease) !important;
      }
      body nav#left-nav.max > a,
      body nav.left.max > a {
        border-radius: 9999px !important;
        padding: 0 16px !important;
        color: var(--on-surface-variant) !important;
        background-color: transparent !important;
        transition: background-color 200ms var(--yt-md3-ease), color 200ms var(--yt-md3-ease), transform 160ms var(--yt-md3-ease) !important;
      }
      body nav.bottom {
        box-sizing: border-box;
        max-inline-size: 100%;
        min-inline-size: 0;
        flex-wrap: nowrap;
        justify-content: flex-start;
        gap: 0;
        padding-inline: max(2px, env(safe-area-inset-left, 0px)) max(2px, env(safe-area-inset-right, 0px));
      }
      body nav.bottom:is(.max, :not(.max)) > a {
        flex: 1 1 0;
        width: auto !important;
        min-width: 0 !important;
        margin-inline: 0 !important;
        padding-inline: 2px !important;
      }
      body nav.bottom > a > :is(div, span) {
        max-width: 100%;
        overflow: hidden;
        text-overflow: ellipsis;
      }
      body nav#left-nav > a > i,
      body nav.left > a > i,
      body nav.bottom > a > i {
        background: transparent !important;
        background-color: transparent !important;
        padding: 0 !important;
        margin: 0 !important;
        border-radius: 0 !important;
        width: 24px !important;
        max-width: 24px !important;
        height: 24px !important;
        font-size: 24px !important;
        line-height: 24px !important;
        color: inherit !important;
      }
      body nav#left-nav > a > i::after,
      body nav.left > a > i::after,
      body nav.bottom > a > i::after,
      body nav#left-nav > a::after,
      body nav.left > a::after,
      body nav.bottom > a::after {
        display: none !important;
        content: none !important;
      }
      body nav#left-nav:not(.max) > a > div,
      body nav#left-nav:not(.max) > a > span,
      body nav.left:not(.max) > a > div,
      body nav.left:not(.max) > a > span,
      body nav.bottom:not(.max) > a > div,
      body nav.bottom:not(.max) > a > span {
        font-size: 12px !important;
        line-height: 1.25 !important;
        white-space: nowrap !important;
        color: inherit !important;
      }
      body nav#left-nav > a:hover,
      body nav.left > a:hover,
      body nav.bottom > a:hover {
        background-color: var(--surface-container-high) !important;
        color: var(--on-surface) !important;
      }
      body nav#left-nav > a.active,
      body nav.left > a.active,
      body nav.bottom > a.active,
      body nav#left-nav:not(.max) > a.active,
      body nav.left:not(.max) > a.active,
      body nav.bottom:not(.max) > a.active {
        background-color: var(--secondary-container) !important;
        color: var(--on-secondary-container) !important;
        font-weight: 600 !important;
      }
      body nav#left-nav > a:active,
      body nav.left > a:active,
      body nav.bottom > a:active {
        transform: scale(0.94) !important;
      }

      /* Manage Subscriptions: avatar grid */
      html.yt-manage-grid .yt-manage-list {
        display: grid !important;
        grid-template-columns: repeat(auto-fill, minmax(104px, 1fr)) !important;
        gap: 10px !important;
        align-items: start !important;
      }
      html.yt-manage-grid .yt-manage-list > article.svelte-fxy0m4 {
        width: auto !important;
        height: auto !important;
        min-height: 0 !important;
        margin: 0 !important;
      }
      html.yt-manage-grid article.svelte-fxy0m4 nav {
        display: flex !important;
        flex-direction: column !important;
        align-items: center !important;
        gap: 4px !important;
        padding: 8px 4px !important;
        height: auto !important;
      }
      html.yt-manage-grid article.svelte-fxy0m4 nav img.circle,
      html.yt-manage-grid article.svelte-fxy0m4 nav img[data-melt-avatar-image],
      html.yt-manage-grid article.svelte-fxy0m4 nav button[data-melt-avatar-fallback] {
        width: 56px !important;
        height: 56px !important;
        min-width: 56px !important;
        min-height: 56px !important;
        font-size: 22px !important;
        margin: 0 auto !important;
      }
      html.yt-manage-grid article.svelte-fxy0m4 nav a {
        max-width: 100% !important;
      }
      html.yt-manage-grid article.svelte-fxy0m4 nav h6 {
        font-size: 11px !important;
        line-height: 1.25 !important;
        text-align: center !important;
        white-space: normal !important;
        overflow: hidden !important;
        display: -webkit-box !important;
        -webkit-line-clamp: 2 !important;
        -webkit-box-orient: vertical !important;
        margin: 0 !important;
      }
      html.yt-manage-grid article.svelte-fxy0m4 nav .max {
        display: none !important;
      }
      html.yt-manage-grid article.svelte-fxy0m4 nav > button.surface-container-highest {
        font-size: 10px !important;
        height: 22px !important;
        min-height: 0 !important;
        padding: 0 6px !important;
        margin-top: 2px !important;
      }
      /* Kazumi MD3 Video Cards: Card(elevation: 0, clipBehavior: Clip.antiAlias) */
      article {
        background-color: var(--surface-container-low) !important;
        border-radius: 16px !important;
        overflow: visible !important;
        position: relative !important;
        border: none !important;
        box-shadow: none !important;
        transition: background-color 220ms var(--yt-md3-ease), transform 220ms var(--yt-md3-ease) !important;
      }
      article:hover {
        background-color: var(--surface-container-high) !important;
        transform: translateY(-2px);
      }
      article:has(menu.active),
      article:has(.yt-reco-menu),
      article:focus-within {
        z-index: 45 !important;
        transform: none !important;
      }
      article menu.active,
      article .thumbnail-details menu.active {
        z-index: 100 !important;
      }
      article .thumbnail-image {
        border-radius: 16px 16px 0 0 !important;
        overflow: hidden !important;
        background-color: var(--surface-container-highest) !important;
      }
      article .thumbnail-image:not(:has(.crop)) img {
        transition: transform 320ms var(--yt-md3-ease) !important;
      }
      article:hover .thumbnail-image:not(:has(.crop)) img {
        transform: scale(1.03);
      }
      /* Fix non-interactive black/grey box peeking beneath our top-right 3-dot button */
      .thumbnail-image button.chip {
        display: none !important;
      }
      .thumbnail-corner {
        background-color: #141316 !important;
        color: #f4eff4 !important;
        opacity: 1 !important;
        border-radius: 8px !important;
        padding: 2px 7px !important;
        font-weight: 600 !important;
        border: none !important;
      }
      article .thumbnail-details {
        position: relative !important;
        min-width: 0 !important;
        max-width: 100% !important;
      }
      article .thumbnail-details .use-flex-column {
        position: static !important;
      }
      article .thumbnail-details nav.align-end {
        position: static !important;
        display: flex !important;
        flex-wrap: nowrap !important;
        align-items: center !important;
        gap: 8px !important;
        width: 100% !important;
        max-width: 100% !important;
        min-width: 0 !important;
      }
      article .thumbnail-details nav.align-end > a {
        flex: 0 0 auto !important;
        flex-shrink: 0 !important;
      }
      article .thumbnail-details nav.align-end > .author-details,
      article .thumbnail-details .author-details {
        position: static !important;
        flex: 1 1 0% !important;
        min-width: 0 !important;
        max-width: 100% !important;
        overflow: hidden !important;
      }
      article .thumbnail-details .author-details nav {
        position: static !important;
        display: flex !important;
        align-items: center !important;
        flex-wrap: nowrap !important;
        gap: 4px !important;
        width: 100% !important;
        max-width: 100% !important;
        min-width: 0 !important;
      }
      article .thumbnail-details .author-details nav > div {
        flex: 1 1 0% !important;
        min-width: 0 !important;
        max-width: 100% !important;
        overflow: hidden !important;
      }
      article .thumbnail-details .author-details nav > div a,
      article .thumbnail-details .author-details nav > div p {
        display: block !important;
        max-width: 100% !important;
        white-space: nowrap !important;
        overflow: hidden !important;
        text-overflow: ellipsis !important;
      }
      article .thumbnail-details button.transparent.circle {
        position: absolute !important;
        top: 2px !important;
        right: 10px !important;
        z-index: 4 !important;
        width: 24px !important;
        height: 24px !important;
        min-width: 24px !important;
        min-height: 24px !important;
        min-inline-size: 24px !important;
        padding: 0 !important;
        margin: 0 !important;
        flex: 0 0 auto !important;
        flex-shrink: 0 !important;
        border-radius: 9999px !important;
        transition: background-color 180ms var(--yt-md3-ease), transform 140ms var(--yt-md3-ease) !important;
      }
      article .thumbnail-details button.transparent.circle i {
        font-size: 18px !important;
      }
      article .thumbnail-details button.transparent.circle:active {
        transform: scale(0.9) !important;
        border-radius: 9999px !important;
      }
      .use-flex-column:not(.tv-root) .thumbnail-details a.video-title {
        display: block;
        box-sizing: border-box !important;
        width: 100% !important;
        min-width: 0;
        flex: none;
        padding-right: 28px !important;
        min-block-size: 2.7em;
        max-block-size: 2.7em;
        block-size: 2.7em;
        line-height: 1.35;
        overflow: hidden;
        white-space: normal;
      }
      .use-flex-column:not(.tv-root) .thumbnail-details a.video-title > .bold {
        display: -webkit-box;
        -webkit-box-orient: vertical;
        -webkit-line-clamp: 2;
        overflow: hidden;
        white-space: normal;
        word-break: normal;
        overflow-wrap: anywhere;
      }
      .yt-card-title-bubble {
        position: fixed;
        z-index: 10000;
        box-sizing: border-box;
        max-height: min(40vh, 320px);
        padding: 10px 12px;
        overflow: auto;
        overscroll-behavior: contain;
        border-radius: 16px;
        background: var(--surface-container-highest, #2b2930);
        color: var(--on-surface, #e6e1e5);
        box-shadow: 0 4px 14px rgb(0 0 0 / 25%);
        font-size: 14px;
        font-weight: 500;
        line-height: 1.45;
        overflow-wrap: anywhere;
        user-select: text;
        transform-origin: top left;
      }
      .thumbnail-details .author-details .yt-card-time {
        font-size: clamp(11px, 9cqi, 13px);
        white-space: normal;
        overflow-wrap: normal;
        word-break: normal;
      }
      .thumbnail-details .author-details nav > div:has(> .yt-card-time) {
        min-width: 0;
        max-width: 100%;
      }
      /* Watch Page & Video Player: 100% Solid Opaque MD3 Surfaces */
      #player-container, .contain-video, .tv-contain-video, .player-placeholder {
        background-color: #000000 !important;
        border-radius: 16px !important;
        overflow: hidden !important;
        box-shadow: none !important;
        border: none !important;
      }
      #player-container video {
        opacity: 1 !important;
        visibility: visible !important;
        transform: translateZ(0);
      }
      #player-controls, #player-top-controls {
        background-color: var(--surface-container) !important;
        background-image: none !important;
        border: none !important;
        box-shadow: none !important;
      }
      #player-controls button, #player-top-controls button {
        border-radius: 9999px !important;
        transition: background-color 180ms var(--yt-md3-ease), transform 140ms var(--yt-md3-ease) !important;
      }
      #player-controls button:active, #player-top-controls button:active {
        transform: scale(0.92) !important;
        border-radius: 9999px !important;
      }
      #player-top-controls .chip, #player-controls .chip, #mobile-time .chip {
        background-color: var(--surface-container-highest) !important;
        color: var(--on-surface) !important;
        border-radius: 9999px !important;
        border: none !important;
      }
      .player-slider {
        position: relative !important;
      }
      .player-slider .track {
        background: var(--surface-container-highest) !important;
        border-radius: 9999px !important;
        opacity: 1 !important;
        z-index: auto !important;
      }
      .buffered-bar {
        background: color-mix(in srgb, var(--primary) 34%, var(--surface-container-highest)) !important;
        border-radius: 9999px !important;
        opacity: 1 !important;
        z-index: 1 !important;
        pointer-events: none !important;
      }
      .player-slider .range {
        background: var(--primary) !important;
        border-radius: 9999px !important;
        opacity: 1 !important;
        z-index: 2 !important;
      }
      .chapter-marker:not(.segment-marker) {
        background-color: transparent !important;
        border-left: 3px solid var(--surface-container) !important;
        border-radius: 0 !important;
        box-sizing: border-box !important;
        opacity: 1 !important;
        z-index: 3 !important;
        pointer-events: none !important;
      }
      .chapter-marker:not(.segment-marker)[style*="left: 0%"],
      .chapter-marker:not(.segment-marker)[style*="left:0%"] {
        border-left: none !important;
      }
      .chapter-marker.segment-marker {
        z-index: 4 !important;
        height: 5px !important;
        top: auto !important;
        bottom: 0 !important;
        transform: none !important;
        border-left: none !important;
        opacity: 1 !important;
      }
      .player-slider [data-melt-slider-thumb] {
        z-index: 5 !important;
        width: 6px !important;
        height: 28px !important;
        border-radius: 9999px !important;
        background: var(--primary) !important;
        border: 2px solid var(--surface-container) !important;
        box-sizing: content-box !important;
        transition: transform 140ms var(--yt-md3-ease) !important;
      }
      .player-slider [data-melt-slider-thumb]:hover {
        transform: translate(-50%, -50%) scale(1.15) !important;
      }
      .timeline.tooltip, .tooltip.thumb {
        z-index: 10 !important;
      }
      .volume-control {
        border-radius: 9999px !important;
        background: var(--surface-container-high) !important;
        border: none !important;
      }
      .volume-control > i {
        color: var(--on-surface) !important;
      }
      .seek-double-click {
        opacity: 1 !important;
        background-color: var(--secondary-container) !important;
        color: var(--on-secondary-container) !important;
      }
      .player-error {
        background-color: var(--surface-container-high) !important;
        opacity: 1 !important;
      }
      [part="captions"] [part="cue"] {
        --cue-bg-color: #141316 !important;
      }

      /* Dialogs, Menus, Bulk Actions Bar */
      dialog, menu, [data-melt-combobox-content] {
        background-color: var(--surface-container-high) !important;
        border: none !important;
        border-radius: 20px !important;
        box-shadow: none !important;
      }
      .bulk-actions:not([role="toolbar"]) {
        background-color: transparent !important;
        padding: 0 !important;
        margin: 0 0 8px 0 !important;
        border: none !important;
        box-shadow: none !important;
      }
      .bulk-actions[role="toolbar"] {
        background-color: var(--surface-container) !important;
        border-radius: 20px !important;
        border: none !important;
        box-shadow: none !important;
      }
      .bulk-actions button, button.yt-bulk-btn,
      .video-actions button {
        border-radius: 10px !important;
        transition: background-color 200ms var(--yt-md3-ease), color 200ms var(--yt-md3-ease), transform 160ms var(--yt-md3-ease) !important;
      }
      .bulk-actions button, button.yt-bulk-btn {
        background-color: var(--surface-container-high) !important;
        color: var(--on-surface) !important;
        border: none !important;
        padding: 0 18px !important;
        height: 40px !important;
      }
      .bulk-actions button:hover, button.yt-bulk-btn:hover,
      .video-actions button:hover {
        background-color: var(--primary-container) !important;
        color: var(--on-primary-container) !important;
      }
      .bulk-actions button:active, button.yt-bulk-btn:active,
      .video-actions button:active {
        transform: scale(0.95) !important;
        border-radius: 10px !important;
      }
      .yt-reco-chips {
        scrollbar-width: none !important;
        -ms-overflow-style: none !important;
      }
      .yt-reco-chips::-webkit-scrollbar {
        display: none !important;
      }

      /* Disable BeerCSS radial ripple / state overlays on custom MD3 controls */
      .yt-reco-bar button::before, .yt-reco-bar button::after,
      .yt-reco-bar a::before, .yt-reco-bar a::after,
      .yt-reco-modal button::before, .yt-reco-modal button::after,
      .yt-reco-modal a::before, .yt-reco-modal a::after,
      .yt-reco-menu button::before, .yt-reco-menu button::after,
      .yt-reco-more-btn::before, .yt-reco-more-btn::after,
      .yt-reco-snack button::before, .yt-reco-snack button::after {
        display: none !important;
        content: none !important;
      }

      /* Keyframe Animations */
      @keyframes ytMd3Spin {
        from { transform: rotate(0deg); }
        to { transform: rotate(360deg); }
      }
      @keyframes ytMd3DialogIn {
        from { opacity: 0; transform: scale(0.94) translateY(8px); }
        to { opacity: 1; transform: scale(1) translateY(0); }
      }
      @keyframes ytMd3PopIn {
        from { opacity: 0; transform: scale(0.94) translateY(-4px); }
        to { opacity: 1; transform: scale(1) translateY(0); }
      }
      @keyframes ytMd3SnackIn {
        from { opacity: 0; transform: translate(-50%, 14px) scale(0.96); }
        to { opacity: 1; transform: translate(-50%, 0) scale(1); }
      }

      /* Homepage Recommendation Toolbar (Borderless Multi-Block Kazumi Header) */
      .yt-reco-bar {
        display: flex !important;
        align-items: center !important;
        justify-content: space-between !important;
        gap: 10px !important;
        flex-wrap: wrap !important;
        margin: 6px 0 18px 0 !important;
        padding: 8px 10px !important;
        border-radius: 16px !important;
        background: var(--surface-container) !important;
        border: none !important;
        box-shadow: none !important;
      }
      .yt-reco-group {
        display: inline-flex;
        align-items: center;
        gap: 8px;
        flex-wrap: wrap;
      }

      /* Segmented Track & Sliding Concentric Pill Indicator */
      .yt-reco-seg {
        position: relative !important;
        display: inline-flex !important;
        align-items: stretch !important;
        gap: 0 !important;
        padding: 4px !important;
        height: 42px !important;
        box-sizing: border-box !important;
        border-radius: 12px !important;
        background: var(--surface-container-highest) !important;
        border: none !important;
        box-shadow: none !important;
        overflow: hidden !important;
      }
      .yt-reco-seg-thumb {
        position: absolute !important;
        top: 4px !important;
        bottom: 4px !important;
        left: 0 !important;
        z-index: 0 !important;
        pointer-events: none !important;
        border-radius: 8px !important;
        background: var(--primary-container) !important;
        opacity: 0;
        transition: transform 280ms var(--yt-md3-ease), width 280ms var(--yt-md3-ease), opacity 180ms ease !important;
        will-change: transform, width;
      }
      .yt-reco-seg.has-thumb .yt-reco-seg-thumb {
        opacity: 1;
      }
      body .yt-reco-seg button.yt-reco-seg-btn {
        position: relative !important;
        z-index: 1 !important;
        display: inline-flex !important;
        align-items: center !important;
        justify-content: center !important;
        gap: 5px !important;
        height: 100% !important;
        min-height: 0 !important;
        min-inline-size: 0 !important;
        padding: 0 16px !important;
        margin: 0 !important;
        border: none !important;
        border-radius: 8px !important;
        background: transparent !important;
        box-shadow: none !important;
        font-size: 13.5px !important;
        font-weight: 500 !important;
        line-height: 1 !important;
        letter-spacing: 0.01em !important;
        color: var(--on-surface-variant) !important;
        cursor: pointer !important;
        white-space: nowrap !important;
        transition: color 200ms var(--yt-md3-ease), transform 140ms var(--yt-md3-ease) !important;
      }
      body .yt-reco-seg:not(.has-thumb) button.yt-reco-seg-btn.is-active {
        background: var(--primary-container) !important;
      }
      body .yt-reco-seg button.yt-reco-seg-btn.is-active,
      body .yt-reco-seg button.yt-reco-seg-btn.is-active:hover,
      body .yt-reco-seg button.yt-reco-seg-btn.is-active:active {
        color: var(--on-primary-container) !important;
        font-weight: 600 !important;
        border-radius: 8px !important;
        background: transparent !important;
      }
      body .yt-reco-seg:not(.has-thumb) button.yt-reco-seg-btn.is-active:hover,
      body .yt-reco-seg:not(.has-thumb) button.yt-reco-seg-btn.is-active:active {
        background: var(--primary-container) !important;
      }
      body .yt-reco-seg button.yt-reco-seg-btn:hover:not(.is-active) {
        color: var(--on-surface) !important;
      }
      body .yt-reco-seg button.yt-reco-seg-btn:active {
        transform: scale(0.94) !important;
        border-radius: 8px !important;
      }

      /* Rounded-Rectangle MD3 Action Buttons */
      .yt-reco-actions {
        display: inline-flex;
        align-items: center;
        gap: 8px;
        flex-wrap: wrap;
      }
      body button.yt-reco-pill,
      body a.yt-reco-pill {
        display: inline-flex !important;
        align-items: center !important;
        justify-content: center !important;
        gap: 6px !important;
        height: 40px !important;
        min-height: 40px !important;
        min-inline-size: 0 !important;
        padding: 0 16px !important;
        margin: 0 !important;
        border: none !important;
        border-radius: 10px !important;
        box-shadow: none !important;
        text-decoration: none !important;
        font-size: 13.5px !important;
        font-weight: 500 !important;
        line-height: 1 !important;
        white-space: nowrap !important;
        cursor: pointer !important;
        background: var(--secondary-container) !important;
        color: var(--on-secondary-container) !important;
        transition: background-color 200ms var(--yt-md3-ease), color 200ms var(--yt-md3-ease), transform 160ms var(--yt-md3-ease), border-radius 200ms var(--yt-md3-ease) !important;
      }
      body button.yt-reco-pill:hover,
      body a.yt-reco-pill:hover {
        background: var(--primary-container) !important;
        color: var(--on-primary-container) !important;
      }
      body button.yt-reco-pill:active,
      body a.yt-reco-pill:active {
        transform: scale(0.95) !important;
        border-radius: 10px !important;
      }
      body button.yt-reco-pill.yt-pill-accent,
      body a.yt-reco-pill.yt-pill-accent {
        background: var(--tertiary-container) !important;
        color: var(--on-tertiary-container) !important;
      }
      body button.yt-reco-pill.yt-pill-accent:hover,
      body a.yt-reco-pill.yt-pill-accent:hover {
        background: var(--primary-container) !important;
        color: var(--on-primary-container) !important;
      }
      body button.yt-reco-pill.yt-pill-filled,
      body a.yt-reco-pill.yt-pill-filled {
        background: var(--primary) !important;
        color: var(--on-primary) !important;
        font-weight: 600 !important;
      }
      body button.yt-reco-pill.yt-pill-filled:hover,
      body a.yt-reco-pill.yt-pill-filled:hover {
        background: var(--primary-container) !important;
        color: var(--on-primary-container) !important;
      }
      body button.yt-reco-pill.yt-pill-icon {
        width: 40px !important;
        height: 40px !important;
        min-height: 40px !important;
        min-inline-size: 40px !important;
        padding: 0 !important;
        border-radius: 10px !important;
      }
      body button.yt-reco-pill i,
      body a.yt-reco-pill i {
        font-size: 18px !important;
        line-height: 1 !important;
      }
      body button.yt-reco-pill.is-spinning i {
        animation: ytMd3Spin 650ms var(--yt-md3-ease) infinite !important;
      }

      /* Mobile Phone Toolbar Merge: hide standalone Bulk actions row & host it in .yt-reco-actions */
      body button.yt-reco-mobile-bulk-btn {
        display: none !important;
      }
      html.yt-mobile-phone main#main-content:has(#yt-reco-home-bar) .bulk-actions:not([role="toolbar"]) {
        display: none !important;
      }
      html.yt-mobile-phone body button.yt-reco-mobile-bulk-btn:not(.yt-bulk-proxy-unavailable) {
        display: inline-flex !important;
      }
      html.yt-mobile-phone .yt-reco-bar {
        padding: 6px 8px !important;
        gap: 6px !important;
        margin: 4px 0 12px 0 !important;
        border-radius: 20px !important;
      }
      html.yt-mobile-phone .yt-reco-group {
        width: 100% !important;
        gap: 6px !important;
      }
      html.yt-mobile-phone .yt-reco-seg {
        height: 36px !important;
        padding: 3px !important;
      }
      html.yt-mobile-phone .yt-reco-seg-thumb {
        top: 3px !important;
        bottom: 3px !important;
      }
      html.yt-mobile-phone body .yt-reco-seg button.yt-reco-seg-btn {
        padding: 0 11px !important;
        font-size: 12.5px !important;
      }
      html.yt-mobile-phone .yt-reco-actions {
        width: 100% !important;
        display: flex !important;
        flex-wrap: wrap !important;
        overflow-x: visible !important;
        gap: 6px !important;
      }
      html.yt-mobile-phone .yt-reco-actions::-webkit-scrollbar {
        display: none !important;
      }
      html.yt-mobile-phone body button.yt-reco-pill,
      html.yt-mobile-phone body a.yt-reco-pill {
        height: 34px !important;
        min-height: 34px !important;
        padding: 0 8px !important;
        gap: 3px !important;
        font-size: 11.5px !important;
        flex-shrink: 0 !important;
      }
      html.yt-mobile-phone body button.yt-reco-pill i,
      html.yt-mobile-phone body a.yt-reco-pill i {
        font-size: 15px !important;
      }
      @media (max-width: 768px) {
        main#main-content:has(#yt-reco-home-bar) .bulk-actions:not([role="toolbar"]) {
          display: none !important;
        }
        body button.yt-reco-mobile-bulk-btn:not(.yt-bulk-proxy-unavailable) {
          display: inline-flex !important;
        }
        body .yt-reco-bar {
          padding: 6px 8px !important;
          gap: 6px !important;
          margin: 4px 0 12px 0 !important;
          border-radius: 20px !important;
        }
        body .yt-reco-group {
          width: 100% !important;
          gap: 6px !important;
        }
        body .yt-reco-seg {
          height: 36px !important;
          padding: 3px !important;
        }
        body .yt-reco-seg-thumb {
          top: 3px !important;
          bottom: 3px !important;
        }
        body .yt-reco-seg button.yt-reco-seg-btn {
          padding: 0 11px !important;
          font-size: 12.5px !important;
        }
        body .yt-reco-actions {
          width: 100% !important;
          display: flex !important;
          flex-wrap: nowrap !important;
          overflow-x: auto !important;
          gap: 5px !important;
          scrollbar-width: none !important;
          -ms-overflow-style: none !important;
        }
        body .yt-reco-actions::-webkit-scrollbar {
          display: none !important;
        }
        body button.yt-reco-pill,
        body a.yt-reco-pill {
          height: 34px !important;
          min-height: 34px !important;
          padding: 0 8px !important;
          gap: 3px !important;
          font-size: 11.5px !important;
          flex-shrink: 0 !important;
        }
        body button.yt-reco-pill i,
        body a.yt-reco-pill i {
          font-size: 15px !important;
        }
      }

      /* Card Top-Right Action Button (Clean Circular M3 Icon Button) */
      .yt-reco-card-host { position: relative !important; }
      body button.yt-reco-more-btn {
        display: none !important;
      }
      body button.yt-reco-more-btn:hover {
        background: var(--primary-container) !important;
        color: var(--on-primary-container) !important;
        transform: scale(1.06);
      }
      body button.yt-reco-more-btn:active {
        transform: scale(0.92) !important;
        border-radius: 9999px !important;
      }
      body button.yt-reco-more-btn i {
        font-size: 18px !important;
        line-height: 1 !important;
      }

      /* Context Menu (anchored to card so it scrolls naturally with the card) */
      .yt-reco-menu {
        position: absolute;
        z-index: 9999;
        min-width: 148px;
        max-width: 184px;
        padding: 4px;
        border-radius: 14px !important;
        background: var(--surface-container-high) !important;
        color: var(--on-surface) !important;
        border: none !important;
        box-shadow: 0 6px 20px rgb(0 0 0 / 32%) !important;
        transform-origin: top right;
        animation: ytMd3PopIn 180ms var(--yt-md3-ease) both;
      }
      body button.yt-reco-menu-item {
        width: 100% !important;
        display: flex !important;
        align-items: center !important;
        justify-content: flex-start !important;
        gap: 8px !important;
        padding: 7px 10px !important;
        margin: 0 !important;
        height: auto !important;
        min-height: 34px !important;
        border: none !important;
        border-radius: 10px !important;
        background: transparent !important;
        color: var(--on-surface) !important;
        font-size: 13px !important;
        text-align: left !important;
        cursor: pointer !important;
        transition: background-color 160ms var(--yt-md3-ease), transform 140ms var(--yt-md3-ease) !important;
      }
      body button.yt-reco-menu-item:hover {
        background: var(--surface-container-highest) !important;
      }
      body button.yt-reco-menu-item:active {
        transform: scale(0.97) !important;
        border-radius: 10px !important;
      }
      body button.yt-reco-menu-item i { font-size: 16px !important; }

      /* Compact fallback for native card menu if ever opened */
      article .thumbnail-details menu {
        min-width: 148px !important;
        max-width: 184px !important;
        padding: 4px !important;
        border-radius: 14px !important;
      }
      article .thumbnail-details menu > li > a,
      article .thumbnail-details menu > li > button {
        padding: 6px 10px !important;
        min-height: 32px !important;
        font-size: 12.5px !important;
      }

      /* Snackbar */
      .yt-reco-snack {
        position: fixed;
        left: 50%;
        bottom: 24px;
        transform: translateX(-50%);
        z-index: 10002;
        display: inline-flex;
        align-items: center;
        gap: 14px;
        padding: 11px 18px;
        border-radius: 16px !important;
        background: var(--inverse-surface) !important;
        color: var(--inverse-on-surface) !important;
        border: none !important;
        box-shadow: none !important;
        font-size: 13.5px;
        font-weight: 500;
        animation: ytMd3SnackIn 220ms var(--yt-md3-ease) both;
      }
      body .yt-reco-snack button {
        border: none !important;
        border-radius: 8px !important;
        background: transparent !important;
        color: var(--inverse-primary) !important;
        font-weight: 700 !important;
        cursor: pointer !important;
        padding: 5px 10px !important;
        margin: 0 !important;
        height: auto !important;
        min-height: 0 !important;
      }

      /* Filter & Recommendation Modal (Solid Opaque MD3 Surface) */
      .yt-reco-modal-bg {
        position: fixed;
        inset: 0;
        z-index: 10000;
        background: transparent;
        display: flex;
        align-items: center;
        justify-content: center;
        padding: 16px;
      }
      .yt-reco-modal {
        width: min(680px, 100%);
        max-height: 86vh;
        display: flex;
        flex-direction: column;
        gap: 14px;
        padding: 24px;
        border-radius: 28px !important;
        background: var(--surface-container) !important;
        color: var(--on-surface) !important;
        border: 2px solid var(--primary-container) !important;
        box-shadow: none !important;
        overflow: hidden;
        animation: ytMd3DialogIn 220ms var(--yt-md3-ease) both;
      }
      .yt-reco-modal-head {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 12px;
      }
      .yt-reco-modal-head h3 { margin: 0; font-size: 18px; font-weight: 600; }
      .yt-reco-status-tag {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        padding: 6px 12px;
        border-radius: 10px !important;
        font-size: 12px;
        font-weight: 500;
        background: var(--tertiary-container) !important;
        color: var(--on-tertiary-container) !important;
      }
      .yt-reco-dot { width: 8px; height: 8px; border-radius: 9999px; }
      .yt-reco-input-row {
        display: flex;
        gap: 8px;
        flex-wrap: wrap;
        align-items: center;
      }
      .yt-reco-input {
        flex: 1;
        min-width: 180px;
        border-radius: 10px !important;
        padding: 10px 18px !important;
        margin: 0 !important;
        height: 42px !important;
        font-size: 13.5px !important;
        background: var(--surface-container-highest) !important;
        color: var(--on-surface) !important;
        border: none !important;
        outline: none !important;
        transition: background-color 180ms var(--yt-md3-ease) !important;
      }
      .yt-reco-input:focus {
        background: var(--surface-container-high) !important;
        box-shadow: inset 0 0 0 2px var(--primary) !important;
      }
      .yt-reco-chips {
        display: flex;
        flex-wrap: wrap;
        gap: 8px;
        overflow-y: auto;
        max-height: 240px;
        padding: 10px;
        border-radius: 18px !important;
        background: var(--surface-container-low) !important;
      }
      .yt-reco-chip {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        padding: 6px 12px;
        border-radius: 9999px !important;
        font-size: 12.5px;
        background: var(--surface-container-highest) !important;
        color: var(--on-surface) !important;
      }
      body .yt-reco-chip button {
        border: none !important;
        border-radius: 9999px !important;
        background: transparent !important;
        color: inherit !important;
        cursor: pointer !important;
        padding: 0 3px !important;
        margin: 0 !important;
        height: auto !important;
        min-height: 0 !important;
        min-inline-size: 0 !important;
        font-size: 15px !important;
        line-height: 1 !important;
      }
      body .yt-reco-chip button:hover { color: var(--error) !important; }
      .yt-reco-modal-foot {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 10px;
        flex-wrap: wrap;
        padding-top: 10px;
      }
      .yt-touch-hud {
        position: fixed;
        left: 50%;
        top: 50%;
        transform: translate(-50%, -50%);
        z-index: 10001;
        padding: 10px 18px;
        border-radius: 9999px !important;
        background: var(--inverse-surface) !important;
        color: var(--inverse-on-surface) !important;
        border: none !important;
        font-size: 14px;
        font-weight: 600;
        pointer-events: none;
      }
    `;
    document.head.appendChild(style);
  }


  function positionSegThumbs() {
    document.querySelectorAll(".yt-reco-seg").forEach((seg) => {
      const thumb = seg.querySelector(".yt-reco-seg-thumb");
      const activeBtn = seg.querySelector(".yt-reco-seg-btn.is-active");
      if (!thumb || !activeBtn || seg.style.display === "none") return;
      const w = activeBtn.offsetWidth;
      const x = activeBtn.offsetLeft;
      if (w > 0) {
        thumb.style.width = `${w}px`;
        thumb.style.transform = `translateX(${x}px)`;
        seg.classList.add("has-thumb");
      }
    });
  }

  function syncControlsUI() {
    document.querySelectorAll(".yt-reco-mode-btn").forEach((btn) => {
      btn.classList.toggle("is-active", btn.dataset.mode === STATE.homeMode);
    });
    document.querySelectorAll(".yt-reco-level-seg").forEach((seg) => {
      seg.style.display = STATE.homeMode === "rcmd" ? "inline-flex" : "none";
    });
    document.querySelectorAll(".yt-reco-seg-btn[data-level]").forEach((btn) => {
      btn.classList.toggle("is-active", btn.dataset.level === STATE.level);
    });
    document.querySelectorAll(".yt-reco-kw-count").forEach((el) => {
      const base = el.dataset.base || "屏蔽词";
      el.textContent = STATE.keywordCount > 0 ? `${base} (${STATE.keywordCount})` : base;
    });
    requestAnimationFrame(positionSegThumbs);
  }

  function fetchStatus(force) {
    if (STATE.statusLoaded && !force) return;
    STATE.statusLoaded = true;
    fetch("/api/recsys/status", {
      credentials: "same-origin",
      headers: readMaterialiousAuthHeader(),
    })
      .then((r) => {
        if (redirectToGateIfUnauthorized(r)) return null;
        return r.ok ? r.json() : null;
      })
      .then((d) => {
        if (!d) return;
        const prevAuth = STATE.authenticated;
        const prevUser = STATE.user;
        STATE.authenticated = Boolean(d.authenticated);
        STATE.user = STATE.authenticated && d.user ? String(d.user) : null;
        if (d.intervention_level) STATE.level = d.intervention_level;
        if (d.home_mode) STATE.homeMode = d.home_mode;
        if (typeof d.keyword_count === "number") STATE.keywordCount = d.keyword_count;
        STATE.ollamaOk = Boolean(d.ollama_ok && d.model_ready);
        STATE.poolCount = Number(d.pool_count || 0);
        STATE.embeddedCount = Number(d.embedded_count || 0);
        if (prevAuth !== STATE.authenticated || prevUser !== STATE.user) {
          const oldBar = document.getElementById("yt-reco-home-bar");
          if (oldBar) oldBar.remove();
          enhanceHomepage();
        } else {
          syncControlsUI();
        }
      })
      .catch(() => {});
  }

  async function updatePref(patch, refreshHome) {
    if (!STATE.authenticated) {
      showSnack("请先登录账号以启用个性化推荐", null);
      return;
    }
    if (patch.intervention_level) STATE.level = patch.intervention_level;
    if (patch.home_mode) STATE.homeMode = patch.home_mode;
    syncControlsUI();
    await fetch("/api/recsys/pref", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", ...readMaterialiousAuthHeader() },
      body: JSON.stringify(patch),
    }).catch(() => {});
    if (refreshHome && (location.pathname === "/" || location.pathname === "")) {
      await reloadHomeInPlace(true);
    } else {
      showSnack("已更新推荐模式", null);
    }
  }

  function buildModeAndLevelControls(parent, refreshOnChange) {
    if (!refreshOnChange) {
      const modeSeg = document.createElement("div");
      modeSeg.className = "yt-reco-seg";
      const modeThumb = document.createElement("span");
      modeThumb.className = "yt-reco-seg-thumb";
      modeThumb.setAttribute("aria-hidden", "true");
      modeSeg.appendChild(modeThumb);
      [
        ["rcmd", "个性推荐"],
        ["popular", "热门榜单"],
      ].forEach(([mode, label]) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "yt-reco-seg-btn yt-reco-mode-btn" + (STATE.homeMode === mode ? " is-active" : "");
        btn.dataset.mode = mode;
        btn.textContent = label;
        btn.onclick = () => updatePref({ home_mode: mode }, refreshOnChange);
        modeSeg.appendChild(btn);
      });
      parent.appendChild(modeSeg);
    }

    const lvlSeg = document.createElement("div");
    lvlSeg.className = "yt-reco-seg yt-reco-level-seg";
    lvlSeg.style.display = STATE.homeMode === "rcmd" ? "inline-flex" : "none";
    const lvlThumb = document.createElement("span");
    lvlThumb.className = "yt-reco-seg-thumb";
    lvlThumb.setAttribute("aria-hidden", "true");
    lvlSeg.appendChild(lvlThumb);
    [
      ["explore", "自由探索"],
      ["balanced", "轻度贴合"],
      ["focused", "深度相关"],
    ].forEach(([lvl, label]) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "yt-reco-seg-btn" + (STATE.level === lvl ? " is-active" : "");
      btn.dataset.level = lvl;
      btn.textContent = label;
      btn.onclick = () => updatePref({ home_mode: "rcmd", intervention_level: lvl }, refreshOnChange);
      lvlSeg.appendChild(btn);
    });

    parent.appendChild(lvlSeg);
    requestAnimationFrame(positionSegThumbs);
  }

  function showSnack(text, undoId) {
    const existing = document.querySelector(".yt-reco-snack");
    if (existing) existing.remove();
    if (STATE.snackTimer) clearTimeout(STATE.snackTimer);

    const el = document.createElement("div");
    el.className = "yt-reco-snack";
    const span = document.createElement("span");
    span.textContent = text;
    el.appendChild(span);

    if (undoId) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.textContent = "撤销";
      btn.onclick = async () => {
        el.remove();
        await fetch("/api/recsys/feedback", {
          method: "POST",
          credentials: "same-origin",
          headers: { "Content-Type": "application/json", ...readMaterialiousAuthHeader() },
          body: JSON.stringify({ action: "undo", id: undoId }),
        }).catch(() => {});
        if (STATE.activeCardMeta && STATE.activeCardMeta.card) {
          STATE.activeCardMeta.card.style.display = "";
        }
      };
      el.appendChild(btn);
    }

    document.body.appendChild(el);
    STATE.snackTimer = setTimeout(() => el.remove(), 4000);
  }

  function closeMenu() {
    if (STATE.menuEl) {
      STATE.menuEl.remove();
      STATE.menuEl = null;
    }
    STATE.menuAnchor = null;
  }

  function closeModal() {
    if (STATE.modalBackdropEl) {
      STATE.modalBackdropEl.remove();
      STATE.modalBackdropEl = null;
    }
    if (STATE.modalEl) {
      STATE.modalEl.remove();
      STATE.modalEl = null;
    }
  }

  async function openFilterModal() {
    closeMenu();
    closeModal();
    if (!STATE.authenticated) {
      showSnack("推荐与屏蔽词按账号独立隔离，请先登录", null);
      window.location.href = "/login";
      return;
    }
    fetchStatus(true);

    const bg = document.createElement("div");
    bg.className = "yt-reco-modal-bg";
    bg.id = "yt-reco-modal";
    bg.onclick = (e) => {
      if (e.target === bg) closeModal();
    };
    STATE.modalBackdropEl = bg;

    const modal = document.createElement("div");
    modal.className = "yt-reco-modal";

    const head = document.createElement("div");
    head.className = "yt-reco-modal-head";
    const h3 = document.createElement("h3");
    h3.textContent = "推荐算法与内容屏蔽";
    const headRight = document.createElement("div");
    headRight.style.cssText = "display:flex;align-items:center;gap:8px;";
    const statusTag = document.createElement("span");
    statusTag.className = "yt-reco-status-tag";
    const dotColor = STATE.ollamaOk ? "#4caf50" : "#ff9800";
    const userPrefix = STATE.user ? `${STATE.user} · ` : "";
    statusTag.innerHTML = `<span class="yt-reco-dot" style="background:${dotColor}"></span><span>${userPrefix}${
      STATE.ollamaOk ? "Ollama 在线" : "文本匹配"
    } · 候选 ${STATE.poolCount}</span>`;
    const closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.className = "yt-reco-pill yt-pill-icon";
    closeBtn.innerHTML = "<i>close</i>";
    closeBtn.onclick = closeModal;
    headRight.append(statusTag, closeBtn);
    head.append(h3, headRight);

    const algoRow = document.createElement("div");
    algoRow.className = "yt-reco-group";
    buildModeAndLevelControls(algoRow, location.pathname === "/" || location.pathname === "");

    const inputRow = document.createElement("form");
    inputRow.className = "yt-reco-input-row";
    const kwInput = document.createElement("input");
    kwInput.type = "text";
    kwInput.className = "yt-reco-input";
    kwInput.placeholder = "输入屏蔽词或 re:正则（支持逗号分隔批量添加）";
    const addBtn = document.createElement("button");
    addBtn.type = "submit";
    addBtn.className = "yt-reco-pill yt-pill-filled";
    addBtn.textContent = "添加屏蔽";
    const clearBtn = document.createElement("button");
    clearBtn.type = "button";
    clearBtn.className = "yt-reco-pill";
    clearBtn.textContent = "清空全部";
    inputRow.append(kwInput, addBtn, clearBtn);

    const searchInput = document.createElement("input");
    searchInput.type = "text";
    searchInput.className = "yt-reco-input";
    searchInput.placeholder = "快速筛选当前屏蔽词…";

    const chipsBox = document.createElement("div");
    chipsBox.className = "yt-reco-chips";
    chipsBox.textContent = "加载中…";

    const renderChips = (list) => {
      STATE.keywordsCache = list;
      STATE.keywordCount = list.length;
      syncControlsUI();
      clearBtn.style.display = list.length > 0 ? "inline-flex" : "none";
      searchInput.style.display = list.length > 8 ? "block" : "none";
      const q = searchInput.value.trim().toLowerCase();
      const filtered = q ? list.filter((k) => k.toLowerCase().includes(q)) : list;
      chipsBox.innerHTML = "";
      if (!filtered.length) {
        const empty = document.createElement("span");
        empty.style.cssText = "font-size:12px;padding:6px 4px;";
        empty.textContent = q ? "没有匹配的屏蔽词" : "当前未设置屏蔽词（YouTube 词库独立于 B 站，可按需手动添加）";
        chipsBox.appendChild(empty);
        return;
      }
      filtered.forEach((kw) => {
        const chip = document.createElement("span");
        chip.className = "yt-reco-chip";
        const text = document.createElement("span");
        text.textContent = kw;
        const rm = document.createElement("button");
        rm.type = "button";
        rm.textContent = "×";
        rm.title = "移除";
        rm.onclick = async () => {
          const r = await fetch("/api/recsys/keywords", {
            method: "POST",
            credentials: "same-origin",
            headers: { "Content-Type": "application/json", ...readMaterialiousAuthHeader() },
            body: JSON.stringify({ action: "remove", keyword: kw }),
          });
          if (r.ok) {
            const d = await r.json();
            renderChips(d.keywords || []);
            showSnack(`已移除屏蔽词：${kw}`, null);
          }
        };
        chip.append(text, rm);
        chipsBox.appendChild(chip);
      });
    };

    inputRow.onsubmit = async (e) => {
      e.preventDefault();
      const val = kwInput.value.trim();
      if (!val) return;
      const r = await fetch("/api/recsys/keywords", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", ...readMaterialiousAuthHeader() },
        body: JSON.stringify({ action: "add", keyword: val }),
      });
      if (r.ok) {
        const d = await r.json();
        kwInput.value = "";
        renderChips(d.keywords || []);
        showSnack("已添加屏蔽关键词", null);
      }
    };

    clearBtn.onclick = async () => {
      const r = await fetch("/api/recsys/keywords", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", ...readMaterialiousAuthHeader() },
        body: JSON.stringify({ action: "clear_all" }),
      });
      if (r.ok) {
        const d = await r.json();
        renderChips(d.keywords || []);
        showSnack("已清空全部屏蔽词", null);
      }
    };

    searchInput.oninput = () => {
      if (STATE.keywordsCache) renderChips(STATE.keywordsCache);
    };

    const foot = document.createElement("div");
    foot.className = "yt-reco-modal-foot";
    const fullLink = document.createElement("a");
    fullLink.className = "yt-reco-pill yt-pill-accent";
    fullLink.href = "/filters";
    fullLink.innerHTML = "<i>open_in_new</i><span>完整管理页（>15s 参考 / 负反馈 / NAS 历史）</span>";
    const applyBtn = document.createElement("button");
    applyBtn.type = "button";
    applyBtn.className = "yt-reco-pill yt-pill-filled";
    applyBtn.textContent = "完成";
    applyBtn.onclick = async () => {
      closeModal();
      if (location.pathname === "/" || location.pathname === "") {
        await reloadHomeInPlace(true);
      }
    };
    foot.append(fullLink, applyBtn);

    modal.append(head, algoRow, inputRow, searchInput, chipsBox, foot);
    bg.appendChild(modal);
    document.body.appendChild(bg);
    requestAnimationFrame(positionSegThumbs);

    fetch("/api/recsys/keywords", {
      credentials: "same-origin",
      headers: readMaterialiousAuthHeader(),
    })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => renderChips((d && d.keywords) || []))
      .catch(() => {
        chipsBox.textContent = "加载屏蔽词失败";
      });
  }

  async function sendFeedback(targetType, targetKey, targetLabel, action, cardEl) {
    closeMenu();
    if (!STATE.authenticated) {
      showSnack("请先登录账号再进行反馈", null);
      return;
    }
    try {
      const resp = await fetch("/api/recsys/feedback", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", ...readMaterialiousAuthHeader() },
        body: JSON.stringify({
          target_type: targetType,
          target_key: targetKey,
          target_label: targetLabel,
          action,
          video_id: (cardEl && cardEl.dataset.videoId) || targetKey,
          event_id: Number((cardEl && cardEl.dataset.recoEventId) || (STATE.recoEventMap && STATE.recoEventMap[targetKey]) || 0),
        }),
      });
      const data = resp.ok ? await resp.json() : null;
      const hideTarget =
        cardEl &&
        cardEl.parentElement &&
        cardEl.parentElement.tagName === "DIV" &&
        cardEl.parentElement.children.length === 1 &&
        !cardEl.parentElement.classList.contains("grid")
          ? cardEl.parentElement
          : cardEl;
      if (hideTarget) hideTarget.style.display = "none";
      const label = action === "block"
        ? `已屏蔽频道「${targetLabel || targetKey}」`
        : action === "watched"
          ? "已标记为已看完（计入喜好，不再重复推荐）"
          : "已标记不感兴趣";
      showSnack(label, data && data.id ? data.id : null);
    } catch {
      showSnack("操作失败，请重试", null);
    }
  }

  async function openFavModal(meta) {
    closeMenu();
    closeModal();
    if (!meta || !meta.videoId) {
      showSnack("未识别到视频 ID", null);
      return;
    }

    const bg = document.createElement("div");
    bg.className = "yt-reco-modal-bg";
    const modal = document.createElement("div");
    modal.className = "yt-reco-modal";
    modal.innerHTML = `
      <div class="yt-reco-modal-head">
        <span>收藏到文件夹</span>
        <button type="button" class="button circle transparent" id="yt-fav-close"><i>close</i></button>
      </div>
      <div style="font-size:13px;opacity:.75;margin-bottom:10px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;"></div>
      <div id="yt-fav-list" style="max-height:220px;overflow-y:auto;display:flex;flex-direction:column;gap:6px;margin-bottom:12px;">
        <div style="font-size:13px;opacity:.7;padding:8px 0;">加载收藏夹中…</div>
      </div>
      <div class="yt-reco-input-row">
        <input type="text" class="yt-reco-input" id="yt-fav-new-input" placeholder="新建收藏夹名称…" maxlength="40" />
        <button type="button" class="yt-reco-pill yt-pill-filled" id="yt-fav-new-btn">新建</button>
      </div>
      <div class="yt-reco-modal-foot">
        <a href="/favorites" style="font-size:13px;margin-right:auto;text-decoration:none;opacity:.85;">管理收藏夹 (/favorites)</a>
        <button type="button" class="yt-reco-pill yt-pill-filled" id="yt-fav-cancel">取消</button>
        <button type="button" class="yt-reco-pill yt-pill-accent" id="yt-fav-save">保存</button>
      </div>
    `;
    modal.querySelector("div:nth-child(2)").textContent = meta.title || meta.videoId;
    bg.appendChild(modal);
    bg.addEventListener("click", (e) => {
      if (e.target === bg) closeModal();
    });
    document.body.appendChild(bg);
    STATE.modalEl = bg;

    modal.querySelector("#yt-fav-close").onclick = closeModal;
    modal.querySelector("#yt-fav-cancel").onclick = closeModal;

    const listEl = modal.querySelector("#yt-fav-list");
    const newInput = modal.querySelector("#yt-fav-new-input");
    const newBtn = modal.querySelector("#yt-fav-new-btn");
    const saveBtn = modal.querySelector("#yt-fav-save");

    let folders = [];
    const initialSet = new Set();
    const currentSet = new Set();

    const renderFolders = () => {
      listEl.innerHTML = "";
      if (!folders.length) {
        listEl.innerHTML = '<div style="font-size:13px;opacity:.7;padding:8px 0;">暂无收藏夹</div>';
        return;
      }
      for (const f of folders) {
        const fid = Number(f.id);
        const row = document.createElement("label");
        row.style.cssText =
          "display:flex;align-items:center;gap:10px;padding:8px 10px;border-radius:10px;cursor:pointer;background:rgba(128,128,128,.08);";
        const cb = document.createElement("input");
        cb.type = "checkbox";
        cb.checked = currentSet.has(fid);
        cb.style.cssText = "width:16px;height:16px;accent-color:#f03;cursor:pointer;";
        cb.onchange = () => {
          if (cb.checked) currentSet.add(fid);
          else currentSet.delete(fid);
        };
        const nameSpan = document.createElement("span");
        nameSpan.style.cssText = "flex:1;font-size:14px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;";
        nameSpan.textContent = f.title || "未命名";
        const cntSpan = document.createElement("span");
        cntSpan.style.cssText = "font-size:12px;opacity:.65;";
        cntSpan.textContent = `${Number(f.media_count || 0)} 个视频`;
        row.append(cb, nameSpan, cntSpan);
        listEl.appendChild(row);
      }
    };

    try {
      const resp = await fetch(`/api/recsys/fav-folders?video_id=${encodeURIComponent(meta.videoId)}`, {
        credentials: "same-origin",
      });
      const data = resp.ok ? await resp.json() : null;
      folders = (data && Array.isArray(data.folders)) ? data.folders : [];
      for (const f of folders) {
        if (f.favoured) {
          initialSet.add(Number(f.id));
          currentSet.add(Number(f.id));
        }
      }
      renderFolders();
    } catch {
      listEl.innerHTML = '<div style="font-size:13px;color:#f55;padding:8px 0;">加载收藏夹失败</div>';
    }

    const createFolder = async () => {
      const title = (newInput.value || "").trim();
      if (!title) return;
      newBtn.disabled = true;
      try {
        const r = await fetch("/api/recsys/fav-folders", {
          method: "POST",
          credentials: "same-origin",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ title }),
        });
        const d = r.ok ? await r.json() : null;
        if (d && d.folder) {
          folders.push(d.folder);
          currentSet.add(Number(d.folder.id));
          newInput.value = "";
          renderFolders();
        } else {
          showSnack("创建收藏夹失败", null);
        }
      } catch {
        showSnack("创建收藏夹失败", null);
      } finally {
        newBtn.disabled = false;
      }
    };
    newBtn.onclick = createFolder;
    newInput.onkeydown = (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        createFolder();
      }
    };

    saveBtn.onclick = async () => {
      const add_ids = [...currentSet].filter((id) => !initialSet.has(id));
      const del_ids = [...initialSet].filter((id) => !currentSet.has(id));
      if (!add_ids.length && !del_ids.length) {
        closeModal();
        return;
      }
      saveBtn.disabled = true;
      try {
        const r = await fetch("/api/recsys/fav-deal", {
          method: "POST",
          credentials: "same-origin",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            videoId: meta.videoId,
            add_ids,
            del_ids,
            title: meta.title || "",
            author: meta.author || "",
            authorId: meta.authorId || "",
            thumbnail: meta.thumbnail || "",
          }),
        });
        if (!r.ok) throw new Error("deal failed");
        closeModal();
        showSnack("已更新收藏夹", null);
      } catch {
        saveBtn.disabled = false;
        showSnack("保存收藏失败，请重试", null);
      }
    };
  }

  function openDisplayModal() {
    closeMenu();
    closeModal();

    const bg = document.createElement("div");
    bg.className = "yt-reco-modal-bg";
    const modal = document.createElement("div");
    modal.className = "yt-reco-modal";
    modal.innerHTML = `
      <div class="yt-reco-modal-head">
        <span>外观与显示设置</span>
        <button type="button" class="button circle transparent" id="yt-disp-close"><i>close</i></button>
      </div>
      <div style="display:flex;flex-direction:column;gap:14px;">
        <div>
          <div style="font-size:13px;font-weight:600;margin-bottom:8px;">界面缩放（60%–140%）</div>
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
            <button type="button" class="yt-reco-pill yt-pill-filled" id="yt-scale-dec">－5%</button>
            <span id="yt-scale-val" style="min-width:52px;text-align:center;font-weight:700;font-size:14px;">100%</span>
            <button type="button" class="yt-reco-pill yt-pill-filled" id="yt-scale-inc">＋5%</button>
            <span style="flex:1;"></span>
            <button type="button" class="yt-reco-pill yt-pill-filled yt-scale-preset" data-scale="0.75">75%</button>
            <button type="button" class="yt-reco-pill yt-pill-filled yt-scale-preset" data-scale="0.9">90%</button>
            <button type="button" class="yt-reco-pill yt-pill-filled yt-scale-preset" data-scale="1">100%</button>
            <button type="button" class="yt-reco-pill yt-pill-filled yt-scale-preset" data-scale="1.15">115%</button>
            <button type="button" class="yt-reco-pill yt-pill-filled yt-scale-preset" data-scale="1.25">125%</button>
          </div>
        </div>
        <div>
          <div style="font-size:13px;font-weight:600;margin-bottom:8px;">主题与日出日落</div>
          <div style="display:flex;gap:8px;flex-wrap:wrap;" id="yt-theme-modes">
            <button type="button" class="yt-reco-pill yt-pill-filled" data-mode="system">跟随系统</button>
            <button type="button" class="yt-reco-pill yt-pill-filled" data-mode="light">浅色</button>
            <button type="button" class="yt-reco-pill yt-pill-filled" data-mode="dark">深色</button>
            <button type="button" class="yt-reco-pill yt-pill-filled" data-mode="sun">日出日落</button>
          </div>
          <div id="yt-sun-box" style="margin-top:10px;padding:10px;border-radius:10px;background:rgba(128,128,128,.08);display:none;">
            <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
              <input type="text" class="yt-reco-input" id="yt-sun-lat" placeholder="纬度 如 31.2304" style="min-width:110px;" />
              <input type="text" class="yt-reco-input" id="yt-sun-lng" placeholder="经度 如 121.4737" style="min-width:110px;" />
              <button type="button" class="yt-reco-pill yt-pill-accent" id="yt-sun-save">保存经纬度</button>
            </div>
            <div id="yt-sun-preview" style="font-size:12px;opacity:.8;margin-top:6px;"></div>
          </div>
        </div>
        <div>
          <div style="font-size:13px;font-weight:600;margin-bottom:6px;">安卓学习机流畅模式</div>
          <div style="display:flex;gap:8px;flex-wrap:wrap;" id="yt-lite-modes">
            <button type="button" class="yt-reco-pill yt-pill-filled" data-lite="auto">自动检测</button>
            <button type="button" class="yt-reco-pill yt-pill-filled" data-lite="1">强制开启</button>
            <button type="button" class="yt-reco-pill yt-pill-filled" data-lite="0">强制关闭</button>
          </div>
          <div id="yt-lite-hint" style="font-size:12px;opacity:.72;margin-top:6px;"></div>
        </div>
      </div>
      <div class="yt-reco-modal-foot">
        <button type="button" class="yt-reco-pill yt-pill-accent" id="yt-disp-done">完成并同步</button>
      </div>
    `;

    bg.appendChild(modal);
    bg.addEventListener("click", (e) => {
      if (e.target === bg) closeModal();
    });
    document.body.appendChild(bg);
    STATE.modalEl = bg;

    const scaleValEl = modal.querySelector("#yt-scale-val");
    const syncScaleUI = (s) => {
      const pct = Math.round(s * 100);
      scaleValEl.textContent = `${pct}%`;
      modal.querySelectorAll(".yt-scale-preset").forEach((b) => {
        const active = Math.abs(Number(b.dataset.scale) - s) < 0.01;
        b.classList.toggle("yt-pill-accent", active);
        b.classList.toggle("yt-pill-filled", !active);
      });
    };
    syncScaleUI(getUiScale());

    modal.querySelector("#yt-scale-dec").onclick = () => syncScaleUI(applyUiScale(getUiScale() - 0.05));
    modal.querySelector("#yt-scale-inc").onclick = () => syncScaleUI(applyUiScale(getUiScale() + 0.05));
    modal.querySelectorAll(".yt-scale-preset").forEach((b) => {
      b.onclick = () => syncScaleUI(applyUiScale(Number(b.dataset.scale)));
    });

    const sunBox = modal.querySelector("#yt-sun-box");
    const latInput = modal.querySelector("#yt-sun-lat");
    const lngInput = modal.querySelector("#yt-sun-lng");
    const sunPreview = modal.querySelector("#yt-sun-preview");
    const coords = getSunCoords();
    latInput.value = String(coords.lat);
    lngInput.value = String(coords.lng);

    const syncSunPreview = () => {
      const c = getSunCoords();
      const info = computeSunTimes(new Date(), c.lat, c.lng);
      sunPreview.textContent = `今日日出 ${info.sunriseText} · 日落 ${info.sunsetText}（当前：${info.isNight ? "夜间深色" : "日间浅色"}）`;
    };
    const syncThemeUI = () => {
      const m = getThemeMode();
      modal.querySelectorAll("#yt-theme-modes button").forEach((b) => {
        const active = b.dataset.mode === m;
        b.classList.toggle("yt-pill-accent", active);
        b.classList.toggle("yt-pill-filled", !active);
      });
      sunBox.style.display = m === "sun" ? "block" : "none";
      if (m === "sun") syncSunPreview();
    };
    syncThemeUI();

    modal.querySelectorAll("#yt-theme-modes button").forEach((b) => {
      b.onclick = () => {
        try { localStorage.setItem("yt_theme_mode", b.dataset.mode); } catch {}
        applySystemTheme();
        syncThemeUI();
      };
    });
    modal.querySelector("#yt-sun-save").onclick = () => {
      const saved = setSunCoords(latInput.value, lngInput.value);
      if (!saved) {
        showSnack("经纬度格式无效（纬度 -90~90，经度 -180~180）", null);
        return;
      }
      applySystemTheme();
      syncSunPreview();
      showSnack("已保存日出日落经纬度", null);
    };

    const liteHint = modal.querySelector("#yt-lite-hint");
    const syncLiteUI = () => {
      let cur = "auto";
      try {
        const v = localStorage.getItem("yt_lite_mode");
        if (v === "1" || v === "0") cur = v;
      } catch {}
      modal.querySelectorAll("#yt-lite-modes button").forEach((b) => {
        const active = b.dataset.lite === cur;
        b.classList.toggle("yt-pill-accent", active);
        b.classList.toggle("yt-pill-filled", !active);
      });
      const enabled = document.documentElement.classList.contains("yt-android-lite");
      liteHint.textContent = `${isAutoLiteDevice() ? "已识别为安卓/触控平板" : "当前为桌面设备"} · 流畅模式：${enabled ? "已开启" : "未开启"}`;
    };
    syncLiteUI();

    modal.querySelectorAll("#yt-lite-modes button").forEach((b) => {
      b.onclick = () => {
        try { localStorage.setItem("yt_lite_mode", b.dataset.lite); } catch {}
        applyAndroidLiteMode();
        syncLiteUI();
      };
    });

    const finish = () => {
      try {
        if (window.__YT_CLOUD__ && typeof window.__YT_CLOUD__.flush === "function") {
          window.__YT_CLOUD__.flush();
        }
      } catch {}
      closeModal();
    };
    modal.querySelector("#yt-disp-close").onclick = finish;
    modal.querySelector("#yt-disp-done").onclick = finish;
  }

  function openCardMenu(anchorBtn, meta) {
    if (STATE.menuEl && STATE.menuAnchor === anchorBtn) {
      closeMenu();
      return;
    }
    closeMenu();
    STATE.menuAnchor = anchorBtn;
    STATE.activeCardMeta = meta;
    const rect = anchorBtn.getBoundingClientRect();
    const menu = document.createElement("div");
    menu.className = "yt-reco-menu";

    const addItem = (icon, text, onClick) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "yt-reco-menu-item";
      const i = document.createElement("i");
      i.textContent = icon;
      const span = document.createElement("span");
      span.textContent = text;
      btn.append(i, span);
      btn.onclick = (e) => {
        e.preventDefault();
        e.stopPropagation();
        onClick();
      };
      menu.appendChild(btn);
    };

    if (meta.videoId) {
      addItem("check_circle", "已看完", () =>
        sendFeedback("video", meta.videoId, meta.title, "watched", meta.card)
      );
      addItem("visibility_off", "不感兴趣", () =>
        sendFeedback("video", meta.videoId, meta.title, "dislike", meta.card)
      );
    }
    if (meta.authorId) {
      addItem("block", "屏蔽该频道", () =>
        sendFeedback("author", meta.authorId, meta.author || meta.authorId, "block", meta.card)
      );
    }
    if (meta.videoId) {
      addItem("bookmark_add", "收藏到文件夹", () => openFavModal(meta));
    }

    const host = (meta && meta.card) || anchorBtn.closest("article") || document.body;
    host.appendChild(menu);
    const hostRect = host.getBoundingClientRect();
    const mw = menu.offsetWidth || 160;
    const mh = menu.offsetHeight || 152;
    const left = Math.max(4, Math.min(hostRect.width - mw - 4, rect.right - hostRect.left - mw));
    const openUp = rect.bottom + 6 + mh > window.innerHeight - 12 && rect.top - mh - 6 >= 8;
    const top = openUp
      ? rect.top - hostRect.top - mh - 4
      : rect.bottom - hostRect.top + 4;
    menu.style.left = `${left}px`;
    menu.style.top = `${top}px`;
    menu.style.transformOrigin = openUp ? "bottom right" : "top right";
    STATE.menuEl = menu;
  }

  function ensureLeftNavEntry() {
    const nav = document.getElementById("left-nav");
    if (nav) {
      const sample = nav.querySelector("a, button");
      const hasInnerDiv = sample && sample.querySelector("div");
      if (!document.getElementById("yt-reco-nav-item")) {
        const item = document.createElement("a");
        item.id = "yt-reco-nav-item";
        item.href = "/filters";
        if (sample && sample.className) item.className = sample.className;
        item.innerHTML = hasInnerDiv
          ? "<i>tune</i><div>推荐过滤</div>"
          : "<i>tune</i><span>推荐过滤</span>";
        item.onclick = (e) => {
          e.preventDefault();
          openFilterModal();
        };
        nav.appendChild(item);
      }
      if (!document.getElementById("yt-reco-fav-nav-item")) {
        const fav = document.createElement("a");
        fav.id = "yt-reco-fav-nav-item";
        fav.href = "/favorites";
        if (sample && sample.className) fav.className = sample.className;
        fav.innerHTML = hasInnerDiv
          ? "<i>bookmark</i><div>本地收藏</div>"
          : "<i>bookmark</i><span>本地收藏</span>";
        nav.appendChild(fav);
      }
      if (!document.getElementById("yt-reco-display-nav-item")) {
        const disp = document.createElement("a");
        disp.id = "yt-reco-display-nav-item";
        disp.href = "#display";
        if (sample && sample.className) disp.className = sample.className;
        disp.innerHTML = hasInnerDiv
          ? "<i>palette</i><div>外观缩放</div>"
          : "<i>palette</i><span>外观缩放</span>";
        disp.onclick = (e) => {
          e.preventDefault();
          openDisplayModal();
        };
        nav.appendChild(disp);
      }
      if (!document.getElementById("yt-reco-account-nav-item")) {
        const acc = document.createElement("a");
        acc.id = "yt-reco-account-nav-item";
        acc.href = "/account";
        if (sample && sample.className) acc.className = sample.className;
        acc.innerHTML = hasInnerDiv
          ? "<i>manage_accounts</i><div>账号管理</div>"
          : "<i>manage_accounts</i><span>账号管理</span>";
        nav.appendChild(acc);
      }
    }

    const settingsBtn = document.querySelector('a[href="/settings"]');
    if (settingsBtn && settingsBtn.parentElement && !document.getElementById("yt-top-display-btn")) {
      const dispBtn = document.createElement("button");
      dispBtn.type = "button";
      dispBtn.id = "yt-top-display-btn";
      dispBtn.className = settingsBtn.className || "button circle transparent";
      dispBtn.setAttribute("aria-label", "外观与显示设置");
      dispBtn.title = "外观与显示设置";
      dispBtn.innerHTML = "<i>palette</i>";
      dispBtn.onclick = (e) => {
        e.preventDefault();
        openDisplayModal();
      };
      settingsBtn.parentElement.insertBefore(dispBtn, settingsBtn.nextSibling);
    }
    if (settingsBtn && settingsBtn.parentElement && !document.getElementById("yt-top-account-btn")) {
      const accBtn = document.createElement("a");
      accBtn.id = "yt-top-account-btn";
      accBtn.href = "/account";
      accBtn.className = settingsBtn.className || "button circle transparent";
      accBtn.setAttribute("aria-label", "账号管理");
      accBtn.title = "账号管理";
      accBtn.innerHTML = "<i>manage_accounts</i>";
      const anchor = document.getElementById("yt-top-display-btn") || settingsBtn;
      settingsBtn.parentElement.insertBefore(accBtn, anchor.nextSibling);
    }
  }

  function ensureMobileNavEntries() {
    const nav = document.querySelector("nav.bottom");
    if (!nav) return;
    const sample = nav.querySelector('a[href="/history"]') || nav.querySelector("a");
    const sampleClass = sample && sample.className
      ? sample.className.replace(/\bactive\b/g, "").trim()
      : "round";
    const wants = [
      ["yt-mobile-sub-nav-item", "/subscriptions", "subscriptions", "订阅"],
      ["yt-mobile-fav-nav-item", "/favorites", "bookmark", "收藏"],
    ];
    for (const [id, href, icon, label] of wants) {
      let el = document.getElementById(id);
      if (!el) {
        el = document.createElement("a");
        el.id = id;
        el.href = href;
        el.setAttribute("data-sveltekit-preload-data", "false");
        el.innerHTML =
          '<i translate="no" class="notranslate" data-yt-icon-name="' + icon + '">' + icon + '</i> <span style="font-size: .8em;">' + label + "</span>";
        nav.appendChild(el);
      }
      if (el.className !== sampleClass) el.className = sampleClass;
      const active = location.pathname === href || location.pathname.startsWith(href + "/");
      el.classList.toggle("active", active);
    }
  }

  let _subsSortSig = "";

  function ensureSubscriptionsSorted() {
    document.documentElement.classList.remove("yt-manage-grid");
    return;
    const normPath = location.pathname.replace(/\/+$/, "");
    if (normPath !== "/subscriptions/manage") {
      document.documentElement.classList.remove("yt-manage-grid");
      return;
    }
    document.documentElement.classList.add("yt-manage-grid");
    if (!window.__ytManageProbe) {
      window.__ytManageProbe = 1;
      setTimeout(() => {
        try {
          fetch("/yt-telemetry", {
            method: "POST",
            body: JSON.stringify([
              {
                k: "manage_probe",
                a: document.querySelectorAll("article").length,
                c: document.querySelectorAll('[href^="/channel/"]').length,
                txt: (document.body.innerText || "").slice(0, 120).replace(/\n/g, " "),
              },
            ]),
          });
        } catch (e) {}
      }, 4000);
    }
    const pick = () =>
      Array.from(document.querySelectorAll("article")).filter((a) =>
        a.querySelector('a[href^="/channel/"]')
      );
    const articles = pick();
    if (articles.length < 2) return;
    if (articles[0].parentElement) articles[0].parentElement.classList.add("yt-manage-list");
    const ENABLE_MANAGE_SORT = false;
    if (!ENABLE_MANAGE_SORT) return;
    const seq = articles
      .map((a) => a.querySelector('a[href^="/channel/"]').getAttribute("href"))
      .join("|");
    if (seq === _subsSortSig) return;
    fetch("/api/recsys/channel-watch", { credentials: "same-origin" })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        const scores = (d && d.scores) || {};
        const current = pick();
        if (current.length < 2) return;
        const parent = current[0].parentElement;
        if (!parent) return;
        const idOf = (el) => {
          const h = el.querySelector('a[href^="/channel/"]');
          const href = (h && h.getAttribute("href")) || "";
          return href.split("/").filter(Boolean).pop() || "";
        };
        const sorted = current.slice().sort((a, b) => {
          const sa = Number(scores[idOf(a)] || 0);
          const sb = Number(scores[idOf(b)] || 0);
          if (sb !== sa) return sb - sa;
          return (a.innerText || "").localeCompare(b.innerText || "");
        });
        for (const el of sorted) parent.appendChild(el);
        _subsSortSig = sorted
          .map((a) => a.querySelector('a[href^="/channel/"]').getAttribute("href"))
          .join("|");
      })
      .catch(() => {});
  }

  let _subsFeedSig = "";

  function _ageHoursOf(el) {
    const t = (el.innerText || "").replace(/\s+/g, " ");
    let m = t.match(/(\d+)\s*(秒|分钟|小时|天|周|个月|月|年)\s*前/);
    if (m) {
      const n = Number(m[1]);
      const u = m[2];
      if (u === "秒") return n / 3600;
      if (u === "分钟") return n / 60;
      if (u === "小时") return n;
      if (u === "天") return n * 24;
      if (u === "周") return n * 168;
      if (u === "年") return n * 8760;
      return n * 720;
    }
    m = t.match(/(\d+)\s*(second|minute|hour|day|week|month|year)s?\s*ago/i);
    if (m) {
      const n = Number(m[1]);
      const u = (m[2] || "").toLowerCase();
      if (u === "second") return n / 3600;
      if (u === "minute") return n / 60;
      if (u === "hour") return n;
      if (u === "day") return n * 24;
      if (u === "week") return n * 168;
      if (u === "year") return n * 8760;
      return n * 720;
    }
    m = t.match(/(\d+)\s*TH\b/);
    if (m) return Number(m[1]);
    return 72;
  }

  function _localizeAgeText(el) {
    const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    let node;
    while ((node = walker.nextNode())) {
      const s = (node.nodeValue || "").trim();
      if (!s || s.length > 18) continue;
      let out = s;
      let m = s.match(/^(\d+)\s*TH$/i);
      if (m) out = m[1] + " 小时前";
      m = s.match(/^(\d+)\s*(seconds?|minutes?|hours?|days?|weeks?|months?|years?)\s*ago$/i);
      if (m) {
        const u = m[2].toLowerCase();
        const zh = u.startsWith("second") ? "秒" : u.startsWith("minute") ? "分钟" : u.startsWith("hour") ? "小时" : u.startsWith("day") ? "天" : u.startsWith("week") ? "周" : u.startsWith("month") ? "个月" : "年";
        out = m[1] + " " + zh + "前";
      }
      if (out !== s) node.nodeValue = out;
    }
  }

  function ensureSubscriptionsFeedSorted() {
    const normPath = location.pathname.replace(/\/+$/, "");
    if (normPath !== "/subscriptions") return;
    if (!window.__ytSubsProbe) {
      window.__ytSubsProbe = 1;
      setTimeout(() => {
        try {
          const first = document.querySelector("article");
          fetch("/yt-telemetry", {
            method: "POST",
            body: JSON.stringify([
              {
                k: "subs_probe",
                a: document.querySelectorAll("article").length,
                c: document.querySelectorAll('[href^="/channel/"]').length,
                w: document.querySelectorAll('[href*="/watch"]').length,
                txt: first ? (first.innerText || "").slice(0, 120).replace(/\n/g, " ") : "",
              },
            ]),
          });
        } catch (e) {}
      }, 4000);
    }
    const pick = () =>
      Array.from(document.querySelectorAll("article")).filter((a) =>
        a.querySelector('a[href^="/channel/"]')
      );
    const chanOf = (el) => {
      const a = el.querySelector('a[href^="/channel/"]');
      const href = (a && a.getAttribute("href")) || "";
      return href.split("/").filter(Boolean).pop() || "";
    };
    const vidOf = (el) => {
      const a = el.querySelector('a[href*="/watch"]');
      const href = (a && a.getAttribute("href")) || "";
      const m = href.match(/[?&]v=([\w-]{6,})/) || href.match(/\/watch\/([\w-]{6,})/);
      return m ? m[1] : "";
    };
    const sigOf = (list) => list.map(chanOf).join("|");
    for (const el of document.querySelectorAll("article")) _localizeAgeText(el);
    const cards = pick();
    if (cards.length < 2) return;
    if (sigOf(cards) === _subsFeedSig) return;
    Promise.all([
      fetch("/api/recsys/channel-watch", { credentials: "same-origin" })
        .then((r) => (r.ok ? r.json() : null))
        .catch(() => null),
      fetch("/api/recsys/watched-ids", { credentials: "same-origin" })
        .then((r) => (r.ok ? r.json() : null))
        .catch(() => null),
    ])
      .then(([ws, wd]) => {
        const scores = (ws && ws.scores) || {};
        const watched = new Set((wd && wd.ids) || []);
        const current = pick();
        if (current.length < 2) return;
        let root = document.querySelector('.grid[role="navigation"]');
        if (!root || root.querySelectorAll("article").length < 2) {
          let p = current[0].parentElement;
          while (p && !current.every((c) => p.contains(c))) p = p.parentElement;
          root = p;
        }
        if (!root) return;
        const items = Array.from(root.children).filter(
          (ch) => ch.querySelector && ch.querySelector('a[href^="/channel/"]')
        );
        if (items.length < 2) return;
        const ranked = Object.keys(scores)
          .filter((k) => Number(scores[k]) > 0)
          .sort((a, b) => Number(scores[b]) - Number(scores[a]));
        const rankMap = new Map(ranked.map((k, i) => [k, i]));
        const scoreOf = (el) => {
          const r = rankMap.get(chanOf(el));
          const pref = r === undefined ? 0 : Math.exp(-r / 8);
          const fresh = Math.exp(-_ageHoursOf(el) / 24);
          return 0.6 * pref + 0.4 * fresh;
        };
        const visible = [];
        for (const el of items) {
          const v = vidOf(el);
          const hide = Boolean(v && watched.has(v));
          el.style.display = hide ? "none" : "";
          if (!hide) visible.push(el);
        }
        const sorted = visible.slice().sort((a, b) => scoreOf(b) - scoreOf(a));
        const groups = new Map();
        for (const el of sorted) {
          const k = chanOf(el);
          if (!groups.has(k)) groups.set(k, []);
          groups.get(k).push(el);
        }
        const order = [];
        for (let round = 0; ; round++) {
          let added = false;
          for (const arr of groups.values()) {
            if (arr[round]) {
              order.push(arr[round]);
              added = true;
            }
          }
          if (!added) break;
        }
        for (const el of order) root.appendChild(el);
        _subsFeedSig = sigOf(pick());
        try {
          fetch("/yt-telemetry", {
            method: "POST",
            body: JSON.stringify([
              {
                k: "subs_sort",
                items: items.length,
                watched: watched.size,
                scoreN: Object.keys(scores).length,
              },
            ]),
          });
        } catch (e) {}
      })
      .catch(() => {});
  }


  const REL_TIME_RE = /\b(?:(streamed|premiered|published)\s+)?(\d+|an?)\s+(second|sec|minute|min|hour|hr|day|week|month|year)s?\s+ago\b/gi;
  const REL_UNIT_ZH = {
    second: "秒",
    sec: "秒",
    minute: "分钟",
    min: "分钟",
    hour: "小时",
    hr: "小时",
    day: "天",
    week: "周",
    month: "个月",
    year: "年",
  };
  const REL_PREFIX_ZH = {
    streamed: "直播于 ",
    premiered: "首播于 ",
    published: "",
  };

  function localizeRelativeTimeText(str) {
    if (!str || typeof str !== "string") return str;
    let out = str.replace(/(\d+)\s*(秒|分钟|小时|天|周|个月|年)\s+前/g, "$1 $2前");
    out = out.replace(REL_TIME_RE, (_, pfx, num, unit) => {
      const p = pfx ? (REL_PREFIX_ZH[pfx.toLowerCase()] || "") : "";
      const n = /^(a|an)$/i.test(num) ? "1" : num;
      const u = REL_UNIT_ZH[unit.toLowerCase()] || unit;
      return `${p}${n} ${u}前`;
    });
    out = out.replace(/\bjust\s+now\b/gi, "刚刚");
    out = out.replace(/\byesterday\b/gi, "昨天");
    return out;
  }

  function localizeBulkActions(roots) {
    const root = document.getElementById("main-content");
    if (!root) return;
    const dict = {
      "Bulk actions": "批量操作",
      "Filter channels": "过滤频道",
    };
    root.querySelectorAll(".bulk-actions").forEach((box) => {
      const walker = document.createTreeWalker(box, NodeFilter.SHOW_TEXT);
      let node;
      while ((node = walker.nextNode())) {
        for (const [en, zh] of Object.entries(dict)) {
          if (node.nodeValue && node.nodeValue.includes(en)) {
            node.nodeValue = node.nodeValue.replaceAll(en, zh);
          }
        }
      }
      box.querySelectorAll("button").forEach((btn) => btn.classList.add("yt-bulk-btn"));
    });

    changedElements(roots, "article p, article span, article small, .comment-info span, .video-metadata span, .video-metadata p").forEach((el) => {
      const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
      let node;
      while ((node = walker.nextNode())) {
        const cur = node.nodeValue;
        if (!cur) continue;
        if (/\bago\b|\bjust\s+now\b|\byesterday\b|(?:秒|分钟|小时|天|周|个月|年)\s+前/i.test(cur)) {
          const next = localizeRelativeTimeText(cur);
          if (next !== cur) node.nodeValue = next;
        }
      }
    });
  }

  function enhanceNativeSettingsThemePanel() {
    const panels = document.querySelectorAll(
      '[role="tabpanel"][aria-labelledby="tab-trigger-theme"], [role="tabpanel"][aria-labelledby="tv-settings-tab-theme"]'
    );
    panels.forEach((panel) => {
      if (panel.querySelector("#yt-native-theme-mode-box")) {
        if (typeof panel._ytSyncThemeBox === "function") panel._ytSyncThemeBox();
        return;
      }

      const nativeToggle = Array.from(panel.querySelectorAll("button")).find((b) => {
        const ic = b.querySelector("i");
        const iconTxt = ic ? ic.textContent.trim() : "";
        return iconTxt === "dark_mode" || iconTxt === "light_mode";
      });
      if (nativeToggle) {
        nativeToggle.style.display = "none";
      }

      const box = document.createElement("div");
      box.id = "yt-native-theme-mode-box";
      box.style.cssText = "margin-bottom:14px;";
      box.innerHTML = `
        <h5 style="margin:0 0 10px 0;">外观模式</h5>
        <div style="display:flex;flex-wrap:wrap;gap:8px;" id="yt-native-theme-modes">
          <button type="button" class="surface-container-highest" data-yt-mode="system"><i>brightness_auto</i> <span>跟随系统</span></button>
          <button type="button" class="surface-container-highest" data-yt-mode="light"><i>light_mode</i> <span>浅色模式</span></button>
          <button type="button" class="surface-container-highest" data-yt-mode="dark"><i>dark_mode</i> <span>深色模式</span></button>
          <button type="button" class="surface-container-highest" data-yt-mode="sun"><i>wb_twilight</i> <span>日出日落</span></button>
        </div>
        <div id="yt-native-sun-box" style="margin-top:10px;padding:12px;border-radius:12px;background:rgba(128,128,128,.1);display:none;">
          <div style="font-size:13px;opacity:.85;margin-bottom:8px;">按所在地区经纬度自动在日出切浅色、日落切深色</div>
          <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
            <input type="text" class="yt-reco-input" id="yt-native-sun-lat" placeholder="纬度 如 31.2304" style="max-width:160px;" />
            <input type="text" class="yt-reco-input" id="yt-native-sun-lng" placeholder="经度 如 121.4737" style="max-width:160px;" />
            <button type="button" class="yt-reco-pill yt-pill-accent" id="yt-native-sun-save">保存经纬度</button>
          </div>
          <div id="yt-native-sun-preview" style="font-size:12px;opacity:.8;margin-top:8px;"></div>
        </div>
      `;

      if (nativeToggle && nativeToggle.parentNode === panel) {
        panel.insertBefore(box, nativeToggle);
      } else {
        panel.insertBefore(box, panel.firstChild);
      }

      const sunBox = box.querySelector("#yt-native-sun-box");
      const latInput = box.querySelector("#yt-native-sun-lat");
      const lngInput = box.querySelector("#yt-native-sun-lng");
      const sunPreview = box.querySelector("#yt-native-sun-preview");
      const coords = getSunCoords();
      latInput.value = String(coords.lat);
      lngInput.value = String(coords.lng);

      const syncSunPreview = () => {
        const c = getSunCoords();
        const info = computeSunTimes(new Date(), c.lat, c.lng);
        const nextText = `今日日出 ${info.sunriseText} · 日落 ${info.sunsetText}（当前：${info.isNight ? "夜间深色" : "日间浅色"}）`;
        if (sunPreview.textContent !== nextText) {
          sunPreview.textContent = nextText;
        }
      };

      const syncUI = () => {
        const m = getThemeMode();
        const c = getSunCoords();
        const stateKey = `${m}|${c.lat}|${c.lng}|${new Date().getMinutes()}`;
        if (box.dataset.ytStateKey === stateKey) return;
        box.dataset.ytStateKey = stateKey;
        box.querySelectorAll("#yt-native-theme-modes button").forEach((b) => {
          const active = b.dataset.ytMode === m;
          b.classList.toggle("primary-border", active);
          b.classList.toggle("primary", active);
          b.classList.toggle("surface-container-highest", !active);
        });
        const nextDisplay = m === "sun" ? "block" : "none";
        if (sunBox.style.display !== nextDisplay) {
          sunBox.style.display = nextDisplay;
        }
        if (m === "sun") syncSunPreview();
      };
      panel._ytSyncThemeBox = syncUI;
      syncUI();

      box.querySelectorAll("#yt-native-theme-modes button").forEach((b) => {
        b.onclick = () => {
          try { localStorage.setItem("yt_theme_mode", b.dataset.ytMode); } catch {}
          applySystemTheme();
          try { window.__YT_CLOUD__ && window.__YT_CLOUD__.flush && window.__YT_CLOUD__.flush(); } catch {}
          syncUI();
        };
      });

      box.querySelector("#yt-native-sun-save").onclick = () => {
        const saved = setSunCoords(latInput.value, lngInput.value);
        if (!saved) {
          showSnack("经纬度格式无效（纬度 -90~90，经度 -180~180）", null);
          return;
        }
        applySystemTheme();
        try { window.__YT_CLOUD__ && window.__YT_CLOUD__.flush && window.__YT_CLOUD__.flush(); } catch {}
        syncUI();
        showSnack("已保存日出日落经纬度", null);
      };
    });
  }

  function attachVideoBlackScreenRecovery() {
    try {
      if (localStorage.getItem("autoPlay") !== "false") {
        localStorage.setItem("autoPlay", "false");
      }
    } catch {}
    const v = document.querySelector("#player-container video, video");
    if (!v) return;
    const vid = extractVideoIdFromUrl(location.href) || location.pathname + location.search;
    if (v.dataset.ytManualVid !== vid) {
      v.dataset.ytManualVid = vid;
      v.dataset.ytManualAllowed = "0";
      v.autoplay = false;
      if (!v.paused) {
        try { v.pause(); } catch {}
      }
    }
    if (v.dataset.ytBlackWatch === "1") return;
    v.dataset.ytBlackWatch = "1";

    const allowManual = () => {
      const curV = document.querySelector("#player-container video, video");
      if (curV) curV.dataset.ytManualAllowed = "1";
    };
    if (!document.body.dataset.ytWatchTapBound) {
      document.body.dataset.ytWatchTapBound = "1";
      document.addEventListener("pointerdown", () => {
        if (location.pathname.startsWith("/watch")) allowManual();
      }, true);
      document.addEventListener("touchstart", () => {
        if (location.pathname.startsWith("/watch")) allowManual();
      }, true);
      document.addEventListener("click", () => {
        if (location.pathname.startsWith("/watch")) allowManual();
      }, true);
      document.addEventListener("keydown", (e) => {
        if (!location.pathname.startsWith("/watch")) return;
        if (e.key === " " || e.key === "k" || e.key === "K" || e.key === "Enter") {
          allowManual();
        }
      }, true);
    }

    v.addEventListener("play", () => {
      if (v.dataset.ytManualAllowed !== "1") {
        try { v.pause(); } catch {}
      }
    });
    v.addEventListener("playing", () => {
      try {
        if (v.readyState >= 2 && v.hasAttribute("poster")) {
          v.removeAttribute("poster");
        }
      } catch {}
    });
  }

  function enhanceNotificationsDrawer() {
    if (document.body && !document.body.dataset.ytNotifBound) {
      document.body.dataset.ytNotifBound = "1";
      document.addEventListener("click", (e) => {
        const t = e.target;
        if (!t || typeof t.closest !== "function") return;
        const dlg = t.closest("#dialog-notifications");
        if (!dlg) return;
        const link = t.closest('a[href*="/watch"], a[href*="/channel/"], a[href*="/playlist"]');
        const card = t.closest(".notification-thumbnail");
        const targetLink = link || (card ? card.querySelector('a[href*="/watch"], a[href*="/channel/"]') : null);
        if (!targetLink) return;
        const dest = targetLink.href;
        if (!dest) return;
        const before = location.href;
        try {
          dlg.classList.remove("active");
          if (typeof dlg.close === "function" && dlg.open) dlg.close();
          const closeBtn = dlg.querySelector('button[data-ui="#dialog-notifications"]');
          if (closeBtn && t !== closeBtn) {
            setTimeout(() => {
              if (dlg.classList.contains("active")) dlg.classList.remove("active");
            }, 30);
          }
        } catch {}
        if (!link) {
          e.preventDefault();
          targetLink.click();
        }
        setTimeout(() => {
          if (location.href === before) {
            window.location.href = dest;
          }
        }, 120);
      }, true);
    }
  }


  let _feedPatchCache = { t: 0, scores: {}, watched: new Set() };

  function _feedZhAge(published) {
    const s = Math.max(0, Date.now() / 1000 - Number(published || 0));
    if (s < 60) return "刚刚";
    if (s < 3600) return Math.floor(s / 60) + " 分钟前";
    if (s < 86400) return Math.floor(s / 3600) + " 小时前";
    if (s < 86400 * 30) return Math.floor(s / 86400) + " 天前";
    if (s < 86400 * 365) return Math.floor(s / (86400 * 30)) + " 个月前";
    return Math.floor(s / (86400 * 365)) + " 年前";
  }

  async function _feedPatchTransform(data) {
    const vids = Array.isArray(data.videos) ? data.videos : [];
    if (!vids.length) return;
    const now = Date.now() / 1000;
    let conf = _feedPatchCache;
    if (!conf || now - conf.t > 60) {
      const [ws, wd] = await Promise.all([
        _origFeedFetch("/api/recsys/channel-watch", { credentials: "same-origin" })
          .then((r) => (r.ok ? r.json() : null))
          .catch(() => null),
        _origFeedFetch("/api/recsys/watched-ids", { credentials: "same-origin" })
          .then((r) => (r.ok ? r.json() : null))
          .catch(() => null),
      ]);
      conf = _feedPatchCache = {
        t: now,
        scores: (ws && ws.scores) || {},
        names: (ws && ws.names) || {},
        watched: new Set((wd && wd.ids) || []),
      };
    }
    const scores = conf.scores;
    const names = conf.names || {};
    const watched = conf.watched;
    let maxScore = 0;
    for (const k in scores) maxScore = Math.max(maxScore, Number(scores[k]) || 0);
    const denom = Math.log1p(Math.max(1, maxScore));
    if (!window.__ytFeedProbe) {
      window.__ytFeedProbe = 1;
      const v0 = vids[0] || {};
      try {
        fetch("/yt-telemetry", {
          method: "POST",
          body: JSON.stringify([
            {
              k: "feed_patch",
              sn: Object.keys(scores).length,
              nn: Object.keys(names).length,
              a: String(v0.authorId || ""),
              au: String(v0.author || "").slice(0, 30),
              m: Boolean(scores[v0.authorId] || names[v0.author]),
            },
          ]),
        });
      } catch (e) {}
    }
    data.videos = vids
      .filter((v) => v && v.videoId && !watched.has(v.videoId))
      .map((v) => {
        const ageH = Math.max(0, (now - Number(v.published || 0)) / 3600);
        const rawPref = Number(scores[v.authorId] || names[v.author] || 0);
        const pref = Math.log1p(rawPref) / denom;
        const fresh = Math.exp(-ageH / 24);
        v._ytScore = 0.6 * pref + 0.4 * fresh;
        if (v.published) v.publishedText = _feedZhAge(v.published);
        return v;
      })
      .sort((a, b) => b._ytScore - a._ytScore);
  }

  const ENABLE_FEED_PATCH = false;
  const _origFeedFetch = window.fetch;
  if (ENABLE_FEED_PATCH && !window.__ytFeedPatched) {
    window.__ytFeedPatched = true;
    window.fetch = function (input, init) {
      const url = typeof input === "string" ? input : (input && input.url) || "";
      if (url.indexOf("/api/v1/auth/feed") === -1) return _origFeedFetch.apply(this, arguments);
      const args = arguments;
      return _origFeedFetch.apply(this, args).then(async (resp) => {
        if (!resp.ok) return resp;
        try {
          const data = await resp.clone().json();
          await _feedPatchTransform(data);
          return new Response(JSON.stringify(data), {
            status: resp.status,
            statusText: resp.statusText,
            headers: resp.headers,
          });
        } catch (e) {
          return resp;
        }
      });
    };
  }

  let _watchPlayerPromise = null;
  function _loadScriptOnce(src) {
    return new Promise((resolve, reject) => {
      const s = document.createElement("script");
      s.src = src;
      s.async = false;
      s.onload = resolve;
      s.onerror = reject;
      document.head.appendChild(s);
    });
  }

  function ensureWatchPlayerLoaded() {
    if (_watchPlayerPromise) return _watchPlayerPromise;
    if (!document.querySelector('link[href*="/yt-player/yt-player.css"]')) {
      const link = document.createElement("link");
      link.rel = "stylesheet";
      link.href = "/yt-player/yt-player.css?v=4";
      document.head.appendChild(link);
    }
    _watchPlayerPromise = Promise.all([
      _loadScriptOnce("/yt-player/dash.min.js"),
      _loadScriptOnce("/yt-player/media-chrome.js"),
    ])
      .then(() => _loadScriptOnce("/yt-player/yt-player.js?v=6"))
      .catch(() => {
        _watchPlayerPromise = null;
      });
    return _watchPlayerPromise;
  }

  function enhanceWatchPage(roots = [document]) {
    if (!location.pathname.startsWith("/watch")) return;
    ensureWatchPlayerLoaded();
    attachVideoBlackScreenRecovery();
    const actionsRow = document.querySelector(".video-actions");
    if (actionsRow && !document.getElementById("yt-watch-fav-btn")) {
      const vid = extractVideoIdFromUrl(location.href);
      if (vid) {
        const favBtn = document.createElement("button");
        favBtn.type = "button";
        favBtn.id = "yt-watch-fav-btn";
        favBtn.className = "chip small round";
        favBtn.innerHTML = "<i>bookmark_add</i><span>收藏</span>";
        favBtn.onclick = () => {
          const h = document.querySelector("main#main-content h5.no-margin, main#main-content h4.no-margin");
          const authorLink = document.querySelector('main#main-content a[href*="/channel/"]');
          const authorHref = authorLink ? (authorLink.getAttribute("href") || "") : "";
          const m = authorHref.match(/\/channel\/([^/?#]+)/);
          openFavModal({
            videoId: vid,
            title: h ? h.textContent.trim() : "",
            author: authorLink ? authorLink.textContent.trim() : "",
            authorId: m ? m[1] : "",
            thumbnail: `https://i.ytimg.com/vi/${vid}/hqdefault.jpg`,
          });
        };
        actionsRow.appendChild(favBtn);
      }
    }
    const titleEl = document.querySelector("main#main-content h5.no-margin, main#main-content h4.no-margin");
    if (titleEl && !titleEl.dataset.ytTitleBound) {
      titleEl.dataset.ytTitleBound = "1";
      titleEl.addEventListener("click", () => titleEl.classList.toggle("yt-title-expanded"));
    }
    const sum = document.getElementById("description");
    const details = sum && sum.closest("details");
    if (details && !details.dataset.ytDescBound) {
      details.dataset.ytDescBound = "1";
      if (window.innerWidth <= 768 && details.open) {
        details.open = false;
      }
      let hint = sum.querySelector(".yt-desc-toggle-hint");
      if (!hint) {
        hint = document.createElement("span");
        hint.className = "yt-desc-toggle-hint";
        const navMax = sum.querySelector(".max") || sum;
        navMax.appendChild(hint);
      }
      const syncHint = () => {
        hint.textContent = details.open ? "收起简介" : "展开简介";
      };
      syncHint();
      details.addEventListener("toggle", syncHint);

      const descBox = details.querySelector(".description");
      if (descBox && !descBox.querySelector(".yt-desc-collapse-btn")) {
        const cBtn = document.createElement("button");
        cBtn.type = "button";
        cBtn.className = "yt-desc-collapse-btn";
        cBtn.textContent = "收起简介";
        cBtn.onclick = () => {
          details.open = false;
          try { sum.scrollIntoView({ behavior: "smooth", block: "nearest" }); } catch {}
        };
        descBox.appendChild(cBtn);
      }
    }

    changedElements(roots, ".comment-info > p.no-margin").forEach((cp) => {
      if (cp.dataset.ytCommentChecked) return;
      if (!cp.offsetParent && cp.getBoundingClientRect().width === 0) return;
      cp.dataset.ytCommentChecked = "1";
      cp.classList.add("yt-comment-clamped");
      if (cp.scrollHeight <= cp.clientHeight + 4) {
        cp.classList.remove("yt-comment-clamped");
        return;
      }
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "yt-comment-toggle-btn";
      btn.textContent = "展开";
      btn.onclick = () => {
        const exp = cp.classList.toggle("yt-comment-expanded");
        btn.textContent = exp ? "收起" : "展开";
      };
      cp.parentNode.insertBefore(btn, cp.nextSibling);
    });
  }

  function protectIconsFromTranslate(roots = [document]) {
    changedElements(roots, "i").forEach((el) => {
      if (el.getAttribute("translate") !== "no") {
        el.setAttribute("translate", "no");
      }
      if (!el.classList.contains("notranslate")) {
        el.classList.add("notranslate");
      }
      if (!el.dataset.ytIconName) {
        const txt = (el.textContent || "").trim();
        if (/^[a-z0-9_]{2,32}$/.test(txt)) {
          el.dataset.ytIconName = txt;
        }
      } else if (el.children.length > 0 || el.textContent.trim() !== el.dataset.ytIconName) {
        el.textContent = el.dataset.ytIconName;
      }
    });
  }

  function syncMobileBulkActionBtn(bar, mountParent) {
    if (!bar) return;
    const actions = bar.querySelector(".yt-reco-actions");
    if (!actions) return;

    let bulkProxyBtn = actions.querySelector("#yt-reco-mobile-bulk-btn");
    if (!bulkProxyBtn) {
      bulkProxyBtn = document.createElement("button");
      bulkProxyBtn.type = "button";
      bulkProxyBtn.id = "yt-reco-mobile-bulk-btn";
      bulkProxyBtn.className = "yt-reco-pill yt-reco-mobile-bulk-btn";
      bulkProxyBtn.setAttribute("aria-label", "批量操作");
      bulkProxyBtn.innerHTML = '<i translate="no" class="notranslate">checklist</i><span>批量操作</span>';
      bulkProxyBtn.onclick = () => {
        const nativeBtn = document.querySelector('main#main-content .bulk-actions:not([role="toolbar"]) button');
        if (nativeBtn) {
          nativeBtn.click();
          requestAnimationFrame(() => syncMobileBulkActionBtn(bar, mountParent));
          setTimeout(() => syncMobileBulkActionBtn(bar, mountParent), 60);
        }
      };
      actions.appendChild(bulkProxyBtn);
    }

    const nativeBtn =
      (mountParent && mountParent.querySelector('.bulk-actions:not([role="toolbar"]) button')) ||
      document.querySelector('main#main-content .bulk-actions:not([role="toolbar"]) button');
    if (!nativeBtn) {
      bulkProxyBtn.classList.add("yt-bulk-proxy-unavailable");
      bulkProxyBtn.setAttribute("aria-pressed", "false");
      bulkProxyBtn.classList.remove("yt-pill-filled");
      return;
    }

    bulkProxyBtn.classList.remove("yt-bulk-proxy-unavailable");
    const active =
      nativeBtn.getAttribute("aria-pressed") === "true" ||
      Boolean(document.querySelector('main#main-content .bulk-actions[role="toolbar"]'));
    bulkProxyBtn.setAttribute("aria-pressed", String(active));
    bulkProxyBtn.classList.toggle("yt-pill-filled", active);
  }

  function isBrokenOrPlaceholderThumb(img) {
    if (!img || !img.complete) return false;
    if (img.naturalWidth === 0) return true;
    const rawSrc = img.getAttribute("src") || img.currentSrc || "";
    return (
      /\/vi(?:_webp)?\/[^/]+\/(?:maxres|maxresdefault|sddefault|hqdefault|mqdefault|[^/?#]*maxres[^/?#]*)\.(?:jpg|webp)/i.test(
        rawSrc
      ) && img.naturalWidth <= 120
    );
  }

  function revealLoadedThumbImg(img) {
    if (!img) return;
    img.hidden = false;
    if (img.style.display === "none") img.style.removeProperty("display");
    img.style.opacity = "1";
    img.style.visibility = "visible";
    const wrap = img.closest(".thumbnail-image");
    if (wrap) {
      wrap.querySelectorAll(".secondary-container").forEach((fb) => {
        if (fb !== img && !fb.contains(img)) fb.style.display = "none";
      });
    }
  }

  function tryFallbackThumbImg(img) {
    if (!img || img.tagName !== "IMG") return false;
    const rawSrc = img.getAttribute("src") || img.currentSrc || "";
    const m = rawSrc.match(/\/vi(?:_webp)?\/([A-Za-z0-9_-]{6,20})\/([^/?#.]+)\.(?:jpg|webp)/i);
    if (!m) return false;
    const vid = m[1];
    const curName = m[2].toLowerCase();
    const stage = Number(img.dataset.ytThumbStage || "0");
    if (stage >= 3) return false;

    let nextName = "";
    let nextStage = stage + 1;
    if (curName !== "hqdefault" && stage < 1) {
      nextName = "hqdefault";
      nextStage = 1;
    } else if (curName !== "mqdefault" && stage < 2) {
      nextName = "mqdefault";
      nextStage = 2;
    } else if (curName !== "default") {
      nextName = "default";
      nextStage = 3;
    } else {
      return false;
    }

    img.dataset.ytThumbStage = String(nextStage);
    img.src = `/vi/${vid}/${nextName}.jpg`;
    return true;
  }

  function attachThumbnailFallback(roots = [document]) {
    if (document.documentElement && !document.documentElement.dataset.ytThumbFallbackBound) {
      document.documentElement.dataset.ytThumbFallbackBound = "1";
      document.addEventListener(
        "error",
        (e) => {
          const t = e.target;
          if (!t || t.tagName !== "IMG") return;
          if (tryFallbackThumbImg(t)) {
            e.stopImmediatePropagation();
          }
        },
        true
      );
      document.addEventListener(
        "load",
        (e) => {
          const t = e.target;
          if (!t || t.tagName !== "IMG") return;
          if (isBrokenOrPlaceholderThumb(t) && tryFallbackThumbImg(t)) return;
          if (t.dataset.ytThumbStage && t.naturalWidth > 120) revealLoadedThumbImg(t);
        },
        true
      );
    }
    changedElements(roots, '.thumbnail-image img[src*="/vi"]').forEach((img) => {
      if (img.complete) {
        if (isBrokenOrPlaceholderThumb(img)) {
          tryFallbackThumbImg(img);
        } else if (img.dataset.ytThumbStage) {
          revealLoadedThumbImg(img);
        }
      }
    });
  }

  const cardTitleSelector = ".use-flex-column:not(.tv-root) .thumbnail-details a.video-title";
  const cardMonths = "jan feb mar apr may jun jul aug sep oct nov dec".split(" ");
  const englishCardDate = /\b(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?\s*(\d{1,2})(?:st|nd|rd|th|t)?(?:,?\s+(\d{4}))?(?![a-z0-9])/gi;
  let expandedCardTitle;
  let cardTitleBubble;
  let cardTitleAnimation;
  const reduceCardTitleMotion = matchMedia("(prefers-reduced-motion: reduce)");
  const closedCardTitle = { opacity: 0, transform: "translateY(-4px) scale(0.94)" };

  function collapseCardTitle() {
    if (!cardTitleBubble) return;
    const bubble = cardTitleBubble;
    const style = getComputedStyle(bubble);
    const current = { opacity: style.opacity, transform: style.transform };
    cardTitleAnimation?.cancel();
    cardTitleAnimation = undefined;
    expandedCardTitle?.setAttribute("aria-expanded", "false");
    expandedCardTitle?.removeAttribute("aria-controls");
    expandedCardTitle = undefined;
    cardTitleBubble = undefined;
    if (reduceCardTitleMotion.matches) {
      bubble.remove();
      return;
    }
    bubble.removeAttribute("id");
    bubble.setAttribute("aria-hidden", "true");
    bubble.style.pointerEvents = "none";
    const exit = bubble.animate([current, closedCardTitle], {
      duration: 150,
      easing: "cubic-bezier(0.3, 0, 0.8, 0.15)",
      fill: "forwards",
    });
    exit.finished.then(() => bubble.remove(), () => bubble.remove());
  }

  function positionCardTitleBubble() {
    if (!expandedCardTitle) return;
    const anchor = expandedCardTitle.getBoundingClientRect();
    const width = document.documentElement.clientWidth;
    const height = document.documentElement.clientHeight;
    if (!expandedCardTitle.isConnected || !anchor.width || anchor.bottom <= 0 || anchor.top >= height) {
      collapseCardTitle();
      return;
    }
    const inset = 8;
    const bubbleWidth = Math.min(anchor.width, 420, width - inset * 2);
    const left = Math.max(inset, Math.min(anchor.left, width - bubbleWidth - inset));
    cardTitleBubble.style.width = bubbleWidth + "px";
    cardTitleBubble.style.left = left + "px";
    const top = Math.max(inset, Math.min(anchor.top, height - cardTitleBubble.offsetHeight - inset));
    cardTitleBubble.style.top = top + "px";
  }

  window.addEventListener("click", event => {
    if (cardTitleBubble) {
      if (cardTitleBubble.contains(event.target)) return;
      event.preventDefault();
      event.stopImmediatePropagation();
      collapseCardTitle();
      return;
    }
    if (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    const link = event.target.closest?.(cardTitleSelector);
    const title = link?.querySelector(":scope > .bold");
    if (!title || title.scrollHeight <= title.clientHeight + 1) return;

    event.preventDefault();
    event.stopImmediatePropagation();
    expandedCardTitle = link;
    cardTitleBubble = document.createElement("div");
    cardTitleBubble.id = "yt-card-title-bubble";
    cardTitleBubble.className = "yt-card-title-bubble";
    cardTitleBubble.dir = "auto";
    cardTitleBubble.textContent = title.textContent.trim();
    document.body.append(cardTitleBubble);
    link.setAttribute("aria-expanded", "true");
    link.setAttribute("aria-controls", cardTitleBubble.id);
    positionCardTitleBubble();
    if (cardTitleBubble && !reduceCardTitleMotion.matches) {
      cardTitleAnimation = cardTitleBubble.animate([
        closedCardTitle,
        { opacity: 1, transform: "none" },
      ], { duration: 250, easing: "cubic-bezier(0.05, 0.7, 0.1, 1)" });
    }
  }, true);

  document.addEventListener("keydown", event => {
    if (event.key === "Escape" && expandedCardTitle) collapseCardTitle();
  });
  window.addEventListener("resize", positionCardTitleBubble);
  window.addEventListener("scroll", event => {
    if (event.target !== cardTitleBubble) positionCardTitleBubble();
  }, { capture: true, passive: true });

  function enhanceCardText(roots) {
    if (expandedCardTitle && !expandedCardTitle.isConnected) collapseCardTitle();
    for (const link of changedElements(roots, cardTitleSelector)) {
      if (link.tabIndex < 0) link.tabIndex = 0;
    }
    for (const span of changedElements(roots, ".thumbnail-details .author-details span")) {
      if (span.children.length) continue;
      for (const node of span.childNodes) {
        if (node.nodeType !== Node.TEXT_NODE) continue;
        const plain = node.data.replace(/[\u200B\u2060]/g, "");
        const localized = localizeRelativeTimeText(plain)
          .replace(englishCardDate, (_, month, day, year) =>
            (year ? year + "年" : "") + (cardMonths.indexOf(month.slice(0, 3).toLowerCase()) + 1) + "月" + Number(day) + "日")
          .replace(/(^|[•·]\s*)[Oo０0](?=\s*(?:[•·]|$))/g, (_, prefix) => prefix + "0次观看")
          .replace(/\b(\d[\d,.]*)([KMB])?\s+views?\b/gi, (_, count, unit) => {
            const scale = { K: 1000, M: 1000000, B: 1000000000 };
            const value = Number(count.replaceAll(",", "")) * (scale[unit?.toUpperCase()] || 1);
            return Number.isFinite(value) ? new Intl.NumberFormat("zh-CN", { notation: "compact" }).format(value) + "次观看" : count + "次观看";
          });
        const compact = localized.replace(/(?:直播于\s*|首播于\s*)?\d+\s*(?:秒|分钟|小时|天|周|个月|年)\s*前|(?:\d{4}年)?\d{1,2}月\d{1,2}日/g,
          time => time.replace(/\s/g, "").split(/(?<=年)(?=\d{1,2}月)/)
            .map(part => [...part].join("\u2060")).join("\u200B"));
        if (compact === plain && !/次观看|刚刚|昨天/.test(compact)) continue;
        span.classList.add("yt-card-time");
        if (compact !== node.data) node.data = compact;
      }
    }
  }

  function ensureTopKazumiHeader() {
    const topNav = document.getElementById("top-content") || document.querySelector("nav.top");
    if (topNav && !document.getElementById("yt-kazumi-mode-wrap")) {
      const logoLink = topNav.querySelector("a[href='/'], a.circle, a");
      if (logoLink && logoLink.parentElement) {
        const wrap = document.createElement("div");
        wrap.id = "yt-kazumi-mode-wrap";
        wrap.className = "yt-kazumi-mode-wrap";

        const btn = document.createElement("button");
        btn.type = "button";
        btn.id = "yt-kazumi-mode-btn";
        const modeLabel = () => (STATE.homeMode === "popular" ? "热门榜单" : "主页");
        btn.innerHTML = `<span id="yt-kazumi-mode-label">${modeLabel()}</span><i style="font-size:18px;">expand_more</i>`;

        const menu = document.createElement("div");
        menu.id = "yt-kazumi-mode-menu";
        menu.className = "yt-kazumi-mode-menu";
        [
          ["rcmd", "home", "主页"],
          ["popular", "local_fire_department", "热门榜单"],
        ].forEach(([mode, icon, text]) => {
          const opt = document.createElement("button");
          opt.type = "button";
          opt.className = "yt-kazumi-mode-opt" + (STATE.homeMode === mode ? " is-active" : "");
          opt.dataset.mode = mode;
          opt.innerHTML = `<i style="font-size:18px;">${icon}</i><span>${text}</span>`;
          opt.onclick = async (e) => {
            e.preventDefault();
            e.stopPropagation();
            menu.classList.remove("is-open");
            menu.querySelectorAll(".yt-kazumi-mode-opt").forEach((o) => {
              o.classList.toggle("is-active", o.dataset.mode === mode);
            });
            const lbl = document.getElementById("yt-kazumi-mode-label");
            if (lbl) lbl.textContent = text;
            const isHome = location.pathname === "/" || location.pathname === "";
            await updatePref({ home_mode: mode }, isHome);
            if (!isHome) window.location.href = "/";
          };
          menu.appendChild(opt);
        });

        btn.onclick = (e) => {
          e.preventDefault();
          e.stopPropagation();
          menu.classList.toggle("is-open");
        };
        document.addEventListener("click", (e) => {
          if (!wrap.contains(e.target)) menu.classList.remove("is-open");
        });

        wrap.append(btn, menu);
        logoLink.insertAdjacentElement("afterend", wrap);
      }
    }

    if (topNav && !document.getElementById("yt-top-history-btn")) {
      const rightTarget = topNav.querySelector("a[href='/settings'], a[href*='settings'], button:last-of-type");
      if (rightTarget && rightTarget.parentElement) {
        const histLink = document.createElement("a");
        histLink.id = "yt-top-history-btn";
        histLink.href = "/history";
        histLink.className = "button circle transparent";
        histLink.title = "历史记录";
        histLink.innerHTML = "<i>history</i>";

        const notifLink = document.createElement("a");
        notifLink.id = "yt-top-notif-btn";
        notifLink.href = "/notifications";
        notifLink.className = "button circle transparent";
        notifLink.title = "通知";
        notifLink.innerHTML = "<i>notifications</i>";

        rightTarget.parentElement.insertBefore(histLink, rightTarget);
        rightTarget.parentElement.insertBefore(notifLink, rightTarget);
      }
    }

    const bottomNav = document.querySelector("nav.bottom");
    if (bottomNav) {
      bottomNav.querySelectorAll("a[href*='subscriptions']").forEach((a) => {
        a.setAttribute("href", "/settings");
        const icon = a.querySelector("i");
        if (icon) icon.textContent = "settings";
        const span = a.querySelector("span, div");
        if (span) span.textContent = "设置";
      });
    }
  }

  function enhanceHomepage(roots = [document]) {
    protectIconsFromTranslate(roots);
    attachThumbnailFallback(roots);
    syncMobilePhoneClass();
    syncRecoSession(false);
    fetchStatus(false);
    ensureTopKazumiHeader();
    ensureLeftNavEntry();
    ensureMobileNavEntries();
    ensureSubscriptionsSorted();
    ensureSubscriptionsFeedSorted();
    localizeBulkActions(roots);
    enhanceCardText(roots);
    enhanceNativeSettingsThemePanel();
    enhanceNotificationsDrawer();
    enhanceWatchPage(roots);

    const isHome = location.pathname === "/" || location.pathname === "";
    const existingBar = document.getElementById("yt-reco-home-bar");
    const fab = document.getElementById("yt-reco-global-fab");
    if (fab) fab.remove();

    if (!isHome) {
      if (existingBar) existingBar.remove();
      return;
    }

    const mainEl = document.getElementById("main-content");
    const grid = document.querySelector('.grid[role="navigation"]');
    const mountParent = (grid && grid.parentElement) || mainEl;
    if (!mountParent) return;
    let barEl = existingBar;
    if (!barEl) {
      const bar = document.createElement("div");
      bar.id = "yt-reco-home-bar";
      bar.className = "yt-reco-bar";

      if (!STATE.authenticated) {
        const leftGroup = document.createElement("div");
        leftGroup.className = "yt-reco-group";
        const tag = document.createElement("span");
        tag.className = "yt-reco-status-tag";
        tag.textContent = "游客模式 · 热门榜单（各账号推荐与记录完全隔离）";
        leftGroup.appendChild(tag);

        const actions = document.createElement("div");
        actions.className = "yt-reco-actions";
        const loginLink = document.createElement("a");
        loginLink.className = "yt-reco-pill yt-pill-filled";
        loginLink.href = "/login";
        loginLink.innerHTML = "<i>login</i><span>登录 / 注册开启专属 AI 推荐</span>";
        actions.appendChild(loginLink);
        bar.append(leftGroup, actions);
      } else {
        const leftGroup = document.createElement("div");
        leftGroup.className = "yt-reco-group";
        buildModeAndLevelControls(leftGroup, true);

        const actions = document.createElement("div");
        actions.className = "yt-reco-actions";

        const refreshBtn = document.createElement("button");
        refreshBtn.type = "button";
        refreshBtn.className = "yt-reco-pill";
        refreshBtn.innerHTML = "<i>refresh</i><span>换一批</span>";
        refreshBtn.onclick = async () => {
          refreshBtn.disabled = true;
          refreshBtn.classList.add("is-spinning");
          try {
            await reloadHomeInPlace(true, false);
          } finally {
            refreshBtn.classList.remove("is-spinning");
            refreshBtn.disabled = false;
          }
        };

        const undoBtn = document.createElement("button");
        undoBtn.type = "button";
        undoBtn.className = "yt-reco-pill";
        undoBtn.title = "回到刚刚刷走的那一批";
        undoBtn.innerHTML = "<i>undo</i><span>回溯</span>";
        undoBtn.onclick = async () => {
          undoBtn.disabled = true;
          try {
            await reloadHomeInPlace(false, true);
          } finally {
            undoBtn.disabled = false;
          }
        };

        const kwBtn = document.createElement("button");
        kwBtn.type = "button";
        kwBtn.className = "yt-reco-pill yt-pill-accent";
        kwBtn.innerHTML = '<i>filter_alt</i><span class="yt-reco-kw-count" data-base="屏蔽词">屏蔽词</span>';
        kwBtn.onclick = openFilterModal;

        const filterLink = document.createElement("a");
        filterLink.className = "yt-reco-pill";
        filterLink.href = "/filters";
        filterLink.innerHTML = "<i>tune</i><span>偏好中心</span>";

        actions.append(refreshBtn, undoBtn);
        bar.append(leftGroup, actions);
      }

      const button = document.createElement("button");
      button.type = "button";
      button.id = "yt-mobile-grid-toggle";
      button.className = "yt-reco-pill";
      let twoColumns = false;
      try {
        twoColumns = localStorage.getItem("mobileVideoColumns") === "2";
      } catch {}
      function renderColumns() {
        bar.classList.toggle("two-columns", twoColumns);
        button.textContent = twoColumns ? "每行 2 个" : "每行 1 个";
        button.setAttribute("aria-label", twoColumns ? "切换为每行 1 个视频" : "切换为每行 2 个视频");
      }
      button.addEventListener("click", () => {
        twoColumns = !twoColumns;
        renderColumns();
        try {
          localStorage.setItem("mobileVideoColumns", twoColumns ? "2" : "1");
        } catch {}
      });
      renderColumns();
      bar.querySelector(".yt-reco-actions").prepend(button);
      if (grid && grid.parentElement === mountParent) {
        mountParent.insertBefore(bar, grid);
      } else {
        mountParent.prepend(bar);
      }
      barEl = bar;
      syncControlsUI();
      requestAnimationFrame(positionSegThumbs);
    } else if (grid && grid.parentElement && barEl.nextSibling !== grid && barEl.parentElement !== grid.parentElement) {
      grid.parentElement.insertBefore(barEl, grid);
      requestAnimationFrame(positionSegThumbs);
    }
    syncMobileBulkActionBtn(barEl, mountParent);

    if (grid) {
      if (!STATE.authenticated) {
        grid.querySelectorAll(".yt-reco-more-btn").forEach((b) => b.remove());
        grid.querySelectorAll("article[data-yt-reco-card='1']").forEach((c) => {
          delete c.dataset.ytRecoCard;
        });
      } else {
        changedElements(roots, "article").filter(card => grid.contains(card)).forEach((card) => {
          if (card.dataset.ytRecoCard === "1") return;
          const watchLink = card.querySelector('a[href*="/watch/"], a[href*="/watch?v="]');
          if (!watchLink) return;
          card.dataset.ytRecoCard = "1";
          card.classList.add("yt-reco-card-host");

          const videoId = extractVideoIdFromUrl(watchLink.href);
          if (!videoId) return;
          card.dataset.videoId = videoId;
          const evId = Number((STATE.recoEventMap && STATE.recoEventMap[videoId]) || 0);
          if (evId > 0) {
            card.dataset.recoEventId = String(evId);
            observeVisibleImpression(card, evId);
          } else if (!STATE._slateSynced && STATE.authenticated) {
            STATE._slateSynced = true;
            _origFetch("/api/recsys/latest-slate", {
              credentials: "same-origin",
              headers: readMaterialiousAuthHeader(),
            })
              .then((r) => (r.ok ? r.json() : null))
              .then((d) => {
                if (d && d.events) {
                  Object.assign(STATE.recoEventMap, d.events);
                  document.querySelectorAll('article[data-yt-reco-card="1"]').forEach((c) => {
                    const vid = c.dataset.videoId;
                    const eid = Number(STATE.recoEventMap[vid] || 0);
                    if (eid > 0 && !c.dataset.recoEventId) {
                      c.dataset.recoEventId = String(eid);
                      observeVisibleImpression(c, eid);
                    }
                  });
                }
              })
              .catch(() => {});
          }

          const chLink = card.querySelector('a[href*="/channel/"]');
          const authorId = chLink ? (chLink.getAttribute("href") || "").split("/channel/")[1]?.split(/[?#\/]/)[0] || "" : "";
          const author = chLink ? chLink.textContent.trim() : "";
          const titleEl = card.querySelector("h5, h6, .title, a[href*='/watch'] span, a[href*='/watch']");
          const title = titleEl ? titleEl.textContent.trim() : videoId;

          const btn = document.createElement("button");
          btn.type = "button";
          btn.className = "yt-reco-more-btn";
          btn.setAttribute("aria-label", "推荐反馈");
          btn.innerHTML = "<i>more_vert</i>";
          btn.onclick = (e) => {
            e.preventDefault();
            e.stopPropagation();
            openCardMenu(btn, { card, videoId, authorId, author, title });
          };
          card.appendChild(btn);
        });
      }
    }
  }

  function canPrefetch(key) {
    const now = Date.now();
    const prev = PREFETCH_SEEN.get(key) || 0;
    if (now - prev < 300000) return false;
    PREFETCH_SEEN.set(key, now);
    if (PREFETCH_SEEN.size > 300) {
      for (const [k, ts] of PREFETCH_SEEN) {
        if (now - ts > 300000) PREFETCH_SEEN.delete(k);
      }
    }
    return true;
  }

  function schedulePrefetch(target) {
    if (!target || typeof target.closest !== "function") return;
    const chA = target.closest('a[href*="/channel/"]');
    if (chA) {
      const slug = (chA.getAttribute("href") || "").split("/channel/")[1]?.split(/[?#\/]/)[0] || "";
      if (slug && slug.length >= 6) {
        if (_hoverTimer) clearTimeout(_hoverTimer);
        _hoverTimer = setTimeout(() => {
          if (!canPrefetch("ch:" + slug)) return;
          fetch(`/api/v1/channels/${encodeURIComponent(slug)}?region=TW&hl=zh-CN`, { priority: "low" }).catch(() => {});
          fetch(`/api/v1/channels/${encodeURIComponent(slug)}/videos?region=TW&hl=zh-CN`, { priority: "low" }).catch(() => {});
        }, 120);
      }
      return;
    }

    const vidA = target.closest('a[href*="/watch/"], a[href*="/watch?v="]');
    if (vidA) {
      const vid = extractVideoIdFromUrl(vidA.href);
      if (vid && vid.length >= 6) {
        if (_hoverTimer) clearTimeout(_hoverTimer);
        _hoverTimer = setTimeout(() => {
          if (!canPrefetch("vid:" + vid)) return;
          fetch(`/api/v1/videos/${encodeURIComponent(vid)}?local=true&region=TW&hl=zh-CN&prefetch=1`, { priority: "low" }).catch(() => {});
        }, 200);
      }
    }
  }

  document.addEventListener("pointerenter", (e) => schedulePrefetch(e.target), true);
  document.addEventListener("pointerleave", (e) => {
    if (e.target && typeof e.target.closest === "function" && e.target.closest('a[href*="/channel/"], a[href*="/watch/"], a[href*="/watch?v="]')) {
      if (_hoverTimer) {
        clearTimeout(_hoverTimer);
        _hoverTimer = null;
      }
    }
  }, true);

  function flushWatchPing(useBeacon) {
    if (!STATE.authenticated || !STATE.watchVid || STATE.playedSec < 15) return;
    if (Math.floor(STATE.playedSec) === STATE.lastPingSec) return;
    const vidEl = document.querySelector("#player-wrapper video#player") || document.querySelector("video");
    const dur = vidEl && vidEl.duration > 0 ? vidEl.duration : 0;
    const progress = dur > 0 ? Math.min(1, vidEl.currentTime / dur) : 0;
    const payload = JSON.stringify({
      videoId: STATE.watchVid,
      played_sec: Math.round(STATE.playedSec),
      progress: Number(progress.toFixed(3)),
      current_sec: Math.floor(vidEl?.currentTime || 0),
    });
    STATE.lastPingSec = Math.floor(STATE.playedSec);
    fetch("/api/recsys/watch-ping", {
      method: "POST",
      keepalive: Boolean(useBeacon),
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", ...readMaterialiousAuthHeader() },
      body: payload,
    }).catch(() => {});
  }

  function tick(roots = [document]) {
    injectStyles();
    enhanceHomepage(roots);

    const curVid = extractVideoIdFromUrl(location.href) || null;

    if (curVid !== STATE.watchVid) {
      flushWatchPing(true);
      STATE.watchVid = curVid;
      STATE.playedSec = 0;
      STATE.lastPingSec = 0;
      STATE.sentMilestones.clear();
    }

    const video = document.querySelector("#player-wrapper video#player") || document.querySelector("video");
    if (video && STATE.watchVid && !video.dataset.recoDwellBound) {
      video.dataset.recoDwellBound = "1";
      let lastMediaTime = null;
      const trackPlayback = () => {
        if (video.paused || video.ended || document.visibilityState !== "visible") {
          lastMediaTime = null;
          return;
        }
        const current = Number(video.currentTime);
        if (!Number.isFinite(current) || current < 0) return;
        if (lastMediaTime !== null) {
          const delta = current - lastMediaTime;
          if (delta >= 0 && delta <= 2.5) STATE.playedSec += delta;
        }
        lastMediaTime = current;
        for (const ms of [15, 30, 45, 120, 300]) {
          if (STATE.playedSec >= ms && !STATE.sentMilestones.has(ms)) {
            STATE.sentMilestones.add(ms);
            flushWatchPing(false);
            break;
          }
        }
      };
      video.addEventListener("timeupdate", trackPlayback);
      video.addEventListener("playing", () => { lastMediaTime = Number(video.currentTime) || 0; });
      video.addEventListener("pause", () => { lastMediaTime = null; });
      video.addEventListener("seeking", () => { lastMediaTime = null; });
    }
  }

  document.addEventListener("click", (e) => {
    const nativeMoreBtn = e.target.closest("article .thumbnail-details button.transparent.circle");
    if (nativeMoreBtn) {
      const card = nativeMoreBtn.closest("article");
      const link = card && card.querySelector('a[href*="/watch"]');
      if (card && link) {
        const videoId = extractVideoIdFromUrl(link.getAttribute("href") || "");
        if (videoId) {
          e.preventDefault();
          e.stopPropagation();
          const chLink = card.querySelector('a[href*="/channel/"]');
          const authorId = chLink ? (chLink.getAttribute("href") || "").split("/channel/")[1]?.split(/[?#\/]/)[0] || "" : "";
          const author = chLink ? chLink.textContent.trim() : "";
          const titleEl = card.querySelector("h5, h6, .title, a[href*='/watch'] span, a[href*='/watch']");
          const title = titleEl ? titleEl.textContent.trim() : videoId;
          openCardMenu(nativeMoreBtn, { card, videoId, authorId, author, title });
          return;
        }
      }
    }
  }, true);

  document.addEventListener("click", (e) => {
    if (STATE.menuEl && !STATE.menuEl.contains(e.target) && !e.target.closest(".yt-reco-more-btn, article .thumbnail-details button.transparent.circle")) {
      closeMenu();
    }
  });

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      closeMenu();
      closeModal();
    }
  });

  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "hidden") flushWatchPing(true);
  });
  window.addEventListener("pagehide", () => flushWatchPing(true));

  function changedElements(roots, selector) {
    const matches = new Set();
    for (const root of roots) {
      if (root.matches?.(selector)) matches.add(root);
      root.querySelectorAll(selector).forEach(el => matches.add(el));
    }
    return Array.from(matches);
  }

  const pending = new Set();
  let frame = 0;
  function scheduleUpdate(root = document) {
    pending.add(root);
    if (frame || document.hidden) return;
    frame = requestAnimationFrame(() => {
      frame = 0;
      const roots = pending.has(document) ? [document] : Array.from(pending).filter(el => el.isConnected);
      pending.clear();
      tick(roots);
    });
  }
  const obs = new MutationObserver(records => {
    for (const record of records) {
      if (record.target.closest?.("#player-wrapper, #player-container")) continue;
      for (const node of record.addedNodes) {
        if (node.nodeType === 1) scheduleUpdate(node.closest("article, .comment-info") || node);
        else if (node.textContent.trim() && record.target.nodeType === 1) scheduleUpdate(record.target);
      }
      if (record.removedNodes.length && !record.addedNodes.length) scheduleUpdate(record.target);
    }
  });
  if (document.body) obs.observe(document.body, { childList: true, subtree: true });
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) scheduleUpdate();
  });
  for (const method of ["pushState", "replaceState"]) {
    const original = history[method];
    history[method] = function (...args) {
      const result = original.apply(this, args);
      scheduleUpdate();
      return result;
    };
  }
  window.addEventListener("popstate", () => scheduleUpdate());
  window.addEventListener("storage", (e) => {
    if (!e.key || e.key === "authToken") syncRecoSession(true);
  });
  window.addEventListener("resize", () => {
    syncMobilePhoneClass();
    requestAnimationFrame(positionSegThumbs);
  });
  window.addEventListener("orientationchange", () => {
    syncMobilePhoneClass();
    requestAnimationFrame(positionSegThumbs);
  });
  if (document.fonts && document.fonts.ready) {
    document.fonts.ready.then(() => requestAnimationFrame(positionSegThumbs));
  }

  initSystemThemeSync();
  document.addEventListener("loadedmetadata", e => {
    if (e.target.matches?.("video")) scheduleUpdate(e.target);
  }, true);
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", () => {
      applySystemTheme();
      tick();
    });
  } else {
    tick();
  }

})();
