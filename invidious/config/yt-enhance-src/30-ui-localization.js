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

