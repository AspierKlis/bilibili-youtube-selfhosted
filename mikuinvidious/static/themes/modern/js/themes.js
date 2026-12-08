/* @license magnet:?xt=urn:btih:0b31508aeb0634b347b8270c7bee4d411b5d4109&dn=agpl-3.0.txt AGPL-3.0 */

"use strict";

function getCookie(name) {
  let value = "; " + document.cookie;
  let parts = value.split("; " + name + "=");
  if (parts.length === 2) return parts.pop().split(";").shift();
}

var toggle_theme = document.getElementById("toggle_theme");
var toggle_theme_mobile = document.getElementById("toggle_theme_mobile");

var STORAGE_KEY_THEME = "dark_mode";
var STORAGE_KEY_SUN_COORDS = "miku_sun_coords";
var THEME_SYSTEM = "system";
var THEME_DARK = "dark";
var THEME_LIGHT = "light";
var THEME_AUTO_SUN = "auto_sun";
var themeMediaQuery =
  typeof window !== "undefined" && window.matchMedia
    ? window.matchMedia("(prefers-color-scheme: dark)")
    : null;

function getSunCoords() {
  let raw = null;
  try {
    raw = localStorage.getItem(STORAGE_KEY_SUN_COORDS);
  } catch (e) {}
  if (!raw) raw = getCookie(STORAGE_KEY_SUN_COORDS);
  if (raw) {
    const parts = String(decodeURIComponent(raw)).split(",");
    const lat = parseFloat(parts[0]);
    const lng = parseFloat(parts[1]);
    if (Number.isFinite(lat) && Number.isFinite(lng) && lat >= -90 && lat <= 90 && lng >= -180 && lng <= 180) {
      return { lat: lat, lng: lng };
    }
  }
  return { lat: 39.9042, lng: 116.4074 };
}

function setSunCoords(lat, lng) {
  const la = Math.max(-90, Math.min(90, Number(lat)));
  const ln = Math.max(-180, Math.min(180, Number(lng)));
  if (!Number.isFinite(la) || !Number.isFinite(ln)) return null;
  const val = la.toFixed(4) + "," + ln.toFixed(4);
  try {
    localStorage.setItem(STORAGE_KEY_SUN_COORDS, val);
  } catch (e) {}
  const secureFlag = location.protocol === "https:" ? "; Secure" : "";
  document.cookie =
    STORAGE_KEY_SUN_COORDS +
    "=" +
    encodeURIComponent(val) +
    "; path=/; max-age=" +
    3600 * 24 * 365 +
    "; SameSite=Lax" +
    secureFlag;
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
    const hh = String(Math.floor(m / 60)).padStart(2, "0");
    const mm = String(m % 60).padStart(2, "0");
    return hh + ":" + mm;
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
  const stored = helpers.storage.get(STORAGE_KEY_THEME);
  if (stored === THEME_DARK || stored === THEME_LIGHT || stored === THEME_AUTO_SUN) return stored;
  return THEME_SYSTEM;
}

function resolveTheme(mode) {
  if (mode === THEME_DARK || mode === THEME_LIGHT) return mode;
  if (mode === THEME_AUTO_SUN) {
    const c = getSunCoords();
    return computeSunTimes(new Date(), c.lat, c.lng).isNight ? THEME_DARK : THEME_LIGHT;
  }
  return themeMediaQuery && themeMediaQuery.matches ? THEME_DARK : THEME_LIGHT;
}

function handleThemeToggle(e) {
  if (e) e.preventDefault();
  const mode = getThemeMode();
  const nextMode =
    mode === THEME_SYSTEM
      ? THEME_LIGHT
      : mode === THEME_LIGHT
        ? THEME_DARK
        : mode === THEME_DARK
          ? THEME_AUTO_SUN
          : THEME_SYSTEM;
  setThemeMode(nextMode);
}

if (toggle_theme) toggle_theme.addEventListener("click", handleThemeToggle);
if (toggle_theme_mobile) toggle_theme_mobile.addEventListener("click", handleThemeToggle);

// Mobile search toggle
var mobile_search_btn = document.getElementById("mobile_search_btn");
var search_container = document.getElementById("search_container");
var searchbox = document.getElementById("searchbox");

if (mobile_search_btn && search_container) {
  mobile_search_btn.addEventListener("click", function () {
    search_container.classList.toggle("hidden");
    if (!search_container.classList.contains("hidden")) {
      searchbox.focus();
    }
  });
}

function bindCookieToggle(elementId, key) {
  var el = document.getElementById(elementId);
  if (!el) return;
  el.addEventListener("click", function () {
    const oldVal = helpers.storage.get(key) || getCookie(key);
    const newVal = oldVal === "1" ? "0" : "1";
    helpers.storage.set(key, newVal);
    const secureFlag = location.protocol === "https:" ? "; Secure" : "";
    document.cookie =
      key + "=" + newVal + "; path=/; max-age=" + 3600 * 24 * 30 + "; SameSite=Lax" + secureFlag;
    location.reload();
  });
}

bindCookieToggle("toggle_opencc", "opencc");
bindCookieToggle("toggle_search_opencc", "search_opencc");
bindCookieToggle("toggle_best_audio", "best_audio");
bindCookieToggle("toggle_lock_video", "lock_video");

var SYSTEM_THEME_SVG =
  '<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20" fill="currentColor" viewBox="0 0 16 16" aria-hidden="true"><path d="M8 15A7 7 0 1 0 8 1zm0 1A8 8 0 1 1 8 0a8 8 0 0 1 0 16"/></svg>';

function updateThemeButton(btn, mode) {
  if (!btn) return;
  if (mode === THEME_SYSTEM) {
    btn.innerHTML = SYSTEM_THEME_SVG;
    btn.title = "主题：跟随系统（点击切换）";
  } else if (mode === THEME_DARK) {
    btn.innerHTML = '<i class="icon ion-ios-sunny"></i>';
    btn.title = "主题：深色（点击切换）";
  } else if (mode === THEME_AUTO_SUN) {
    btn.innerHTML = '<i class="icon ion-ios-partly-sunny"></i>';
    btn.title = "主题：随日出日落（点击切换）";
  } else {
    btn.innerHTML = '<i class="icon ion-ios-moon"></i>';
    btn.title = "主题：浅色（点击切换）";
  }
}

function syncSunPanelUi(mode) {
  const panel = document.getElementById("sun-coords-panel");
  if (!panel) return;
  const active = (mode || getThemeMode()) === THEME_AUTO_SUN;
  panel.classList.toggle("hidden", !active);
  if (!active) return;
  const coords = getSunCoords();
  const latEl = document.getElementById("sun-lat");
  const lngEl = document.getElementById("sun-lng");
  if (latEl && !latEl.value) latEl.value = String(coords.lat);
  if (lngEl && !lngEl.value) lngEl.value = String(coords.lng);
  const info = computeSunTimes(new Date(), coords.lat, coords.lng);
  const prev = document.getElementById("sun-times-preview");
  if (prev) {
    prev.textContent =
      "今日日出 " +
      info.sunriseText +
      " · 今日日落 " +
      info.sunsetText +
      " · 当前：" +
      (info.isNight ? "深色模式" : "浅色模式");
  }
}

function updateThemeModeButtons(mode) {
  document.querySelectorAll(".theme-mode-btn").forEach((btn) => {
    const active = btn.dataset.themeMode === mode;
    if (active) {
      btn.classList.add("is-on", "md3-button-filled");
      btn.classList.remove("md3-button-tonal");
    } else {
      btn.classList.remove("is-on", "md3-button-filled");
      btn.classList.add("md3-button-tonal");
    }
  });
}

function setThemeMode(mode) {
  if (mode === THEME_DARK || mode === THEME_LIGHT || mode === THEME_AUTO_SUN) {
    helpers.storage.set(STORAGE_KEY_THEME, mode);
  } else {
    mode = THEME_SYSTEM;
    helpers.storage.set(STORAGE_KEY_THEME, THEME_SYSTEM);
  }
  setTheme(resolveTheme(mode), mode);
}

/** @param {THEME_DARK|THEME_LIGHT} theme */
function setTheme(theme, mode) {
  const activeMode = mode || getThemeMode();
  updateThemeButton(toggle_theme, activeMode);
  updateThemeButton(toggle_theme_mobile, activeMode);
  updateThemeModeButtons(activeMode);
  syncSunPanelUi(activeMode);

  if (theme === THEME_DARK) {
    document.documentElement.classList.add("dark");
    document.documentElement.classList.remove("light");
  } else {
    document.documentElement.classList.remove("dark");
    document.documentElement.classList.add("light");
  }
  if (window.M3Theme) {
    window.M3Theme.applyTokens(null, theme === THEME_DARK);
  }
}

// Handles theme change event caused by other tab
addEventListener("storage", function (e) {
  if (e.key === STORAGE_KEY_THEME) {
    const mode = getThemeMode();
    setTheme(resolveTheme(mode), mode);
  } else if (e.key === "hide_home_intro") {
    const hidden = helpers.storage.get("hide_home_intro") === "1";
    document.documentElement.classList.toggle("hide-home-intro", hidden);
  }
});

if (themeMediaQuery) {
  const onSystemThemeChange = function () {
    if (getThemeMode() === THEME_SYSTEM) {
      setTheme(resolveTheme(THEME_SYSTEM), THEME_SYSTEM);
    }
  };
  if (themeMediaQuery.addEventListener) {
    themeMediaQuery.addEventListener("change", onSystemThemeChange);
  } else if (themeMediaQuery.addListener) {
    themeMediaQuery.addListener(onSystemThemeChange);
  }
}

var _openccPromise = null;
function ensureOpenCC() {
  if (window.OpenCC) return Promise.resolve(window.OpenCC);
  if (_openccPromise) return _openccPromise;
  _openccPromise = new Promise(function (resolve, reject) {
    var s = document.createElement("script");
    var v =
      (typeof window !== "undefined" && window.asset_version) ||
      document.querySelector('meta[name="asset-version"]')?.getAttribute("content") ||
      "";
    if (!v) {
      var script = document.querySelector('script[src*="themes.js"], script[src*="?v="]');
      if (script && script.src) {
        var match = script.src.match(/[?&]v=([^&#]+)/);
        if (match) v = match[1];
      }
    }
    s.src = "/static/opencc-js/opencc.js" + (v ? "?v=" + encodeURIComponent(v) : "");
    var nonce = document.querySelector('meta[name="csp-nonce"]')?.getAttribute("content") || "";
    if (nonce) s.nonce = nonce;
    s.defer = true;
    s.onload = function () {
      resolve(window.OpenCC);
    };
    s.onerror = reject;
    document.head.appendChild(s);
  });
  return _openccPromise;
}

// Set preferences on page load
function getUiScale() {
  let raw = null;
  try {
    raw = localStorage.getItem("miku_ui_scale");
  } catch (e) {}
  if (!raw) raw = getCookie("miku_ui_scale");
  const num = parseFloat(raw);
  if (!Number.isFinite(num) || num < 0.6 || num > 1.4) return 1;
  return Math.round(num * 100) / 100;
}

function applyUiScale(scale) {
  const clamped = Math.min(1.4, Math.max(0.6, Math.round(Number(scale || 1) * 100) / 100));
  if (Math.abs(clamped - 1) <= 0.001) {
    document.documentElement.style.zoom = "";
  } else {
    document.documentElement.style.zoom = String(clamped);
  }
  try {
    localStorage.setItem("miku_ui_scale", String(clamped));
  } catch (e) {}
  const secureFlag = location.protocol === "https:" ? "; Secure" : "";
  document.cookie =
    "miku_ui_scale=" +
    encodeURIComponent(String(clamped)) +
    "; path=/; max-age=" +
    3600 * 24 * 365 +
    "; SameSite=Lax" +
    secureFlag;
  syncUiScaleUi(clamped);
  return clamped;
}

function syncUiScaleUi(scale) {
  const valEl = document.getElementById("ui-scale-val");
  if (valEl) valEl.textContent = Math.round(scale * 100) + "%";
  document.querySelectorAll(".ui-scale-preset").forEach((btn) => {
    const target = parseFloat(btn.dataset.scale || "1");
    const active = Math.abs(target - scale) < 0.015;
    btn.classList.toggle("md3-button-filled", active);
    btn.classList.toggle("md3-button-tonal", !active);
  });
}

function initPreferences() {
  const mode = getThemeMode();
  setTheme(resolveTheme(mode), mode);

  const curScale = getUiScale();
  syncUiScaleUi(curScale);
  const scaleDec = document.getElementById("ui-scale-dec");
  const scaleInc = document.getElementById("ui-scale-inc");
  if (scaleDec) {
    scaleDec.addEventListener("click", () => applyUiScale(getUiScale() - 0.05));
  }
  if (scaleInc) {
    scaleInc.addEventListener("click", () => applyUiScale(getUiScale() + 0.05));
  }
  document.querySelectorAll(".ui-scale-preset").forEach((btn) => {
    btn.addEventListener("click", () => {
      applyUiScale(parseFloat(btn.dataset.scale || "1"));
    });
  });

  const isAutoLiteDevice = () => {
    const ua = navigator.userAgent || "";
    const plat = navigator.platform || "";
    return /Android/i.test(ua) || (/Linux/i.test(plat + " " + ua) && (navigator.maxTouchPoints || 0) > 0);
  };
  const syncLiteModeUi = () => {
    let raw = "auto";
    try {
      const v = localStorage.getItem("miku_lite_mode");
      if (v === "1" || v === "0") raw = v;
    } catch (e) {}
    const activeLite = raw === "1" || (raw !== "0" && isAutoLiteDevice());
    document.documentElement.classList.toggle("miku-android-lite", activeLite);
    document.querySelectorAll(".lite-mode-btn").forEach((btn) => {
      const match = (btn.dataset.lite || "auto") === raw;
      btn.classList.toggle("md3-button-filled", match);
      btn.classList.toggle("md3-button-tonal", !match);
    });
  };
  syncLiteModeUi();
  document.querySelectorAll(".lite-mode-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const val = btn.dataset.lite || "auto";
      try {
        if (val === "auto") localStorage.removeItem("miku_lite_mode");
        else localStorage.setItem("miku_lite_mode", val);
      } catch (e) {}
      syncLiteModeUi();
    });
  });

  document.querySelectorAll(".theme-mode-btn").forEach((btn) => {
    btn.addEventListener("click", function () {
      setThemeMode(btn.dataset.themeMode || THEME_SYSTEM);
    });
  });

  const sunSaveBtn = document.getElementById("sun-coords-save");
  if (sunSaveBtn) {
    sunSaveBtn.addEventListener("click", function () {
      const latEl = document.getElementById("sun-lat");
      const lngEl = document.getElementById("sun-lng");
      const saved = setSunCoords(latEl ? latEl.value : "", lngEl ? lngEl.value : "");
      if (!saved) {
        const prev = document.getElementById("sun-times-preview");
        if (prev) prev.textContent = "请输入有效的纬度（-90~90）和经度（-180~180）";
        return;
      }
      setThemeMode(THEME_AUTO_SUN);
    });
  }

  setInterval(function () {
    if (getThemeMode() === THEME_AUTO_SUN) {
      setTheme(resolveTheme(THEME_AUTO_SUN), THEME_AUTO_SUN);
    }
  }, 60000);
  document.addEventListener("visibilitychange", function () {
    if (!document.hidden && getThemeMode() === THEME_AUTO_SUN) {
      setTheme(resolveTheme(THEME_AUTO_SUN), THEME_AUTO_SUN);
    }
  });

  const closeHomeIntroBtn = document.getElementById("close_home_intro");
  if (closeHomeIntroBtn) {
    closeHomeIntroBtn.addEventListener("click", function () {
      helpers.storage.set("hide_home_intro", "1");
      try {
        localStorage.setItem("hide_home_intro", "1");
      } catch (e) {}
      document.documentElement.classList.add("hide-home-intro");
      const banner = document.getElementById("home-intro-banner");
      if (banner) banner.style.display = "none";
    });
  }

  const btnHomeIntro = document.getElementById("toggle_home_intro");
  if (btnHomeIntro) {
    const isIntroHidden = () => {
      try {
        const raw = localStorage.getItem("hide_home_intro");
        if (raw === "1" || raw === '"1"' || raw === "%221%22") return true;
        if (raw === "0" || raw === '"0"' || raw === "%220%22") return false;
      } catch (e) {}
      return helpers.storage.get("hide_home_intro") === "1";
    };
    const syncHomeIntroBtn = () => {
      const hidden = isIntroHidden();
      if (hidden) {
        btnHomeIntro.classList.add("is-on");
        btnHomeIntro.innerText = I18n.t("On");
      } else {
        btnHomeIntro.classList.remove("is-on");
        btnHomeIntro.innerText = I18n.t("Off");
      }
    };
    syncHomeIntroBtn();
    btnHomeIntro.addEventListener("click", function () {
      const next = isIntroHidden() ? "0" : "1";
      helpers.storage.set("hide_home_intro", next);
      try {
        localStorage.setItem("hide_home_intro", next);
      } catch (e) {}
      document.documentElement.classList.toggle("hide-home-intro", next === "1");
      syncHomeIntroBtn();
    });
  }

  const openccPref =
    (typeof helpers !== "undefined" && helpers.storage.get("opencc")) || getCookie("opencc");

  if (openccPref === "1") {
    ensureOpenCC()
      .then(function () {
        if (!window.OpenCC) return;
        initOpenccConvert();
      })
      .catch(function () {});
  }

  function initOpenccConvert() {
    const converter = OpenCC.Converter({ from: "cn", to: "twp" });

    const convertNode = (node) => {
      if (node.nodeType === Node.TEXT_NODE) {
        if (node.nodeValue.trim().length > 0) {
          if (node.originalString === undefined) node.originalString = node.nodeValue;
          node.nodeValue = converter(node.originalString);
        }
      } else if (node.nodeType === Node.ELEMENT_NODE) {
        if (
          node.classList.contains("ignore-opencc") ||
          node.tagName === "SCRIPT" ||
          node.tagName === "STYLE"
        )
          return;

        if (node.tagName === "INPUT" && (node.type === "button" || node.type === "submit")) {
          if (node.originalValue === undefined) node.originalValue = node.value;
          node.value = converter(node.originalValue);
        }

        if (node.placeholder) {
          if (node.originalPlaceholder === undefined) node.originalPlaceholder = node.placeholder;
          node.placeholder = converter(node.originalPlaceholder);
        }

        if (node.title) {
          if (node.originalTitle === undefined) node.originalTitle = node.title;
          node.title = converter(node.originalTitle);
        }

        for (let child of node.childNodes) {
          convertNode(child);
        }
      }
    };

    convertNode(document.body);
    document.documentElement.lang = "zh-Hant";

    // Observe dynamic changes
    const observer = new MutationObserver(function (mutations) {
      for (let mutation of mutations) {
        for (let node of mutation.addedNodes) {
          convertNode(node);
        }
      }
    });

    observer.observe(document.body, { childList: true, subtree: true });
  }

  // Update pref page buttons if they exist
  const btnOpencc = document.getElementById("toggle_opencc");
  if (btnOpencc) {
    if (openccPref === "1") {
      btnOpencc.classList.add("is-on");
      btnOpencc.innerText = I18n.t("On");
    } else {
      btnOpencc.classList.remove("is-on");
      btnOpencc.innerText = I18n.t("Off");
    }
  }

  const searchOpenccPref = helpers.storage.get("search_opencc") || getCookie("search_opencc");
  const btnSearchOpencc = document.getElementById("toggle_search_opencc");
  if (btnSearchOpencc) {
    if (searchOpenccPref === "1") {
      btnSearchOpencc.classList.add("is-on");
      btnSearchOpencc.innerText = I18n.t("On");
    } else {
      btnSearchOpencc.classList.remove("is-on");
      btnSearchOpencc.innerText = I18n.t("Off");
    }
  }

  const bestAudioPref = helpers.storage.get("best_audio") || getCookie("best_audio");
  const btnBestAudio = document.getElementById("toggle_best_audio");
  if (btnBestAudio) {
    // Default ON: only an explicit "0" shows Off.
    if (bestAudioPref === "0") {
      btnBestAudio.classList.remove("is-on");
      btnBestAudio.innerText = I18n.t("Off");
    } else {
      btnBestAudio.classList.add("is-on");
      btnBestAudio.innerText = I18n.t("On");
    }
  }

  const lockVideoPref = helpers.storage.get("lock_video") || getCookie("lock_video");
  const btnLockVideo = document.getElementById("toggle_lock_video");
  if (btnLockVideo) {
    // Default OFF: only an explicit "1" shows On.
    if (lockVideoPref === "1") {
      btnLockVideo.classList.add("is-on");
      btnLockVideo.innerText = I18n.t("On");
    } else {
      btnLockVideo.classList.remove("is-on");
      btnLockVideo.innerText = I18n.t("Off");
    }
  }

  // Material You Palette Picker
  const seedPicker = document.getElementById("m3-seed-picker");
  if (seedPicker && window.M3Theme) {
    const currentSeed = window.M3Theme.getStoredSeed();
    const swatches = seedPicker.querySelectorAll(".m3-seed-swatch");
    const customColorInput = document.getElementById("m3-custom-color");

    function updateActiveSwatch(seed) {
      const isDef = !seed || (window.M3Theme && window.M3Theme.isDefault(seed));
      swatches.forEach((sw) => {
        const swSeed = sw.dataset.seed;
        const match = isDef
          ? window.M3Theme && window.M3Theme.isDefault(swSeed)
          : swSeed.toLowerCase() === seed.toLowerCase();
        if (match) {
          sw.classList.add("active", "ring-2", "ring-offset-2", "ring-primary");
        } else {
          sw.classList.remove("active", "ring-2", "ring-offset-2", "ring-primary");
        }
      });
      if (customColorInput && !isDef) {
        customColorInput.value = seed;
      }
    }

    updateActiveSwatch(currentSeed);

    swatches.forEach((sw) => {
      sw.addEventListener("click", () => {
        const seed = sw.dataset.seed;
        window.M3Theme.setSeedColor(seed);
        updateActiveSwatch(seed);
      });
    });

    if (customColorInput) {
      customColorInput.addEventListener("input", (e) => {
        const seed = e.target.value;
        window.M3Theme.setSeedColor(seed);
        updateActiveSwatch(seed);
      });
    }
  }

  if (searchOpenccPref === "1") {
    const searchForm = document.querySelector('form[action="/search"]');
    if (searchForm) {
      // Kick off the lazy load immediately, but register the handler NOW so
      // a submit during the load still converts instead of bypassing.
      var openccReady = ensureOpenCC().catch(function () {
        return null;
      });
      var s2sConverter = null;
      openccReady.then(function (OC) {
        if (OC) s2sConverter = OC.Converter({ from: "tw", to: "cn" });
      });
      var resubmitting = false;
      var submitHeld = false;
      searchForm.addEventListener("submit", function (e) {
        if (resubmitting) return; // second pass after deferred conversion
        if (s2sConverter) {
          var sb = document.getElementById("searchbox");
          sb.value = s2sConverter(sb.value);
          return;
        }
        // Library still loading: hold this submit, convert on arrival, then
        // resubmit once. Extra submits while held are dropped (one navigation).
        e.preventDefault();
        if (submitHeld) return;
        submitHeld = true;
        openccReady.then(function () {
          resubmitting = true;
          try {
            if (s2sConverter) {
              var sb2 = document.getElementById("searchbox");
              sb2.value = s2sConverter(sb2.value);
            }
            if (typeof searchForm.requestSubmit === "function") {
              searchForm.requestSubmit();
            } else {
              searchForm.submit();
            }
          } finally {
            resubmitting = false;
            submitHeld = false;
          }
        });
      });
    }
  }
}

if (document.readyState === "loading") {
  addEventListener("DOMContentLoaded", initPreferences);
} else {
  initPreferences();
}

// Navbar language switcher: picking a language POSTs to /set_lang (CSRF-protected)
// and reloads. Works with native HTML Popover API.
async function setLanguage(lang) {
  const secureFlag = location.protocol === "https:" ? "; Secure" : "";
  document.cookie =
    "lang=" +
    encodeURIComponent(lang) +
    "; path=/; max-age=" +
    3600 * 24 * 30 +
    "; SameSite=Lax" +
    secureFlag;

  const cleanUrl = () => {
    try {
      const url = new URL(window.location.href);
      url.searchParams.delete("lang");
      return url.toString();
    } catch (e) {
      return window.location.href;
    }
  };

  const reloadClean = () => {
    const target = cleanUrl();
    if (target !== window.location.href) {
      window.location.replace(target);
    } else {
      window.location.reload();
    }
  };

  const csrfToken =
    document.querySelector('meta[name="csrf-token"]')?.getAttribute("content") ||
    document.querySelector('input[name="csrf_token"]')?.value;
  if (!csrfToken) {
    reloadClean();
    return;
  }
  // Send POST /set_lang to keep server session/cookies in sync
  helpers.xhr(
    "POST",
    "/set_lang",
    {
      payload: "lang=" + encodeURIComponent(lang) + "&csrf_token=" + encodeURIComponent(csrfToken),
    },
    {
      on200: reloadClean,
      onNon200: reloadClean,
      onError: reloadClean,
      onTimeout: reloadClean,
    }
  );
}

document.querySelectorAll(".lang-option").forEach((opt) => {
  opt.addEventListener("click", (e) => {
    e.stopPropagation();
    const menu = opt.closest("[popover]");
    if (menu && menu.hidePopover) {
      try {
        menu.hidePopover();
      } catch (err) {}
    }
    setLanguage(opt.dataset.lang);
  });
});

// Popover positioning fallback for browsers without CSS Anchor Positioning
function positionPopover(popover, trigger) {
  const rect = trigger.getBoundingClientRect();
  popover.style.margin = "0";
  popover.style.position = "fixed";
  popover.style.top = `${rect.bottom + 8}px`;

  // Align right edge of popover with right edge of trigger button
  const rightOffset = Math.max(8, window.innerWidth - rect.right);
  popover.style.right = `${rightOffset}px`;
  popover.style.left = "auto";

  requestAnimationFrame(() => {
    const popRect = popover.getBoundingClientRect();
    if (popRect.bottom > window.innerHeight - 8) {
      popover.style.top = `${Math.max(8, rect.top - popRect.height - 8)}px`;
    }
    if (popRect.left < 8) {
      popover.style.left = "8px";
      popover.style.right = "auto";
    }
  });
}

document.querySelectorAll("[popover]").forEach((popover) => {
  const id = popover.id;
  if (!id) return;

  const updatePos = () => {
    const triggers = document.querySelectorAll(`[popovertarget="${id}"]`);
    let trigger = triggers[0];
    for (const t of triggers) {
      if (t.offsetParent !== null || t.offsetWidth > 0 || t.offsetHeight > 0) {
        trigger = t;
        break;
      }
    }
    if (trigger) positionPopover(popover, trigger);
  };

  popover.addEventListener("beforetoggle", (e) => {
    if (e.newState === "open") updatePos();
  });
  popover.addEventListener("toggle", (e) => {
    if (e.newState === "open") updatePos();
  });
});

/* @license-end */
