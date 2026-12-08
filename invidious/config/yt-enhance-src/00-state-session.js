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
            reloadHomeInPlace(false);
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

