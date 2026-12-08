(() => {
  "use strict";

  const PREFERRED_QUALITY_KEY = "yt_preferred_quality";
  const PLAYBACK_RATE_KEY = "yt_playback_rate";

  const ICON_SVG = {
    volume:
      '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 9v6h4l5 5V4L7 9H3zm13.5 3A4.5 4.5 0 0 0 14 7.97v8.05c1.48-.73 2.5-2.25 2.5-4.02zM14 3.23v2.06c2.89.86 5 3.54 5 6.71s-2.11 5.85-5 6.71v2.06c4.01-.91 7-4.49 7-8.77s-2.99-7.86-7-8.77z"/></svg>',
    gear:
      '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M19.14 12.94c.04-.3.06-.61.06-.94s-.02-.64-.07-.94l2.03-1.58a.49.49 0 0 0 .12-.61l-1.92-3.32a.49.49 0 0 0-.59-.22l-2.39.96a7.03 7.03 0 0 0-1.62-.94l-.36-2.54A.484.484 0 0 0 14 2h-4a.484.484 0 0 0-.48.41l-.36 2.54a7.4 7.4 0 0 0-1.62.94l-2.39-.96a.49.49 0 0 0-.59.22L2.74 8.87a.48.48 0 0 0 .12.61l2.03 1.58c-.05.3-.07.62-.07.94s.02.64.07.94l-2.03 1.58a.49.49 0 0 0-.12.61l1.92 3.32c.12.22.37.29.59.22l2.39-.96c.5.38 1.04.7 1.62.94l.36 2.54c.05.24.24.41.48.41h4c.24 0 .44-.17.47-.41l.36-2.54c.59-.24 1.13-.56 1.62-.94l2.39.96c.22.08.47 0 .59-.22l1.92-3.32a.47.47 0 0 0-.12-.61l-2.01-1.58zM12 15.6A3.6 3.6 0 1 1 15.6 12 3.6 3.6 0 0 1 12 15.6z"/></svg>',
    expand:
      '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 14H5v5h5v-2H7v-3zm-2-4h2V7h3V5H5v5zm12 7h-3v2h5v-5h-2v3zM14 5v2h3v3h2V5h-5z"/></svg>',
    compress:
      '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 16h3v3h2v-5H5v2zm3-8H5v2h5V5H8v3zm6 11h2v-3h3v-2h-5v5zm2-11V5h-2v5h5V8h-3z"/></svg>',
    check:
      '<svg class="yt-menu-check" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 16.17 4.83 12l-1.42 1.41L9 19 21 7l-1.41-1.41z"/></svg>',
    chevRight:
      '<svg style="width:15px;height:15px;fill:currentColor" viewBox="0 0 24 24" aria-hidden="true"><path d="M10 6 8.59 7.41 13.17 12l-4.58 4.59L10 18l6-6z"/></svg>',
    chevLeft:
      '<svg style="width:15px;height:15px;fill:currentColor" viewBox="0 0 24 24" aria-hidden="true"><path d="M15.41 7.41 14 6l-6 6 6 6 1.41-1.41L10.83 12z"/></svg>',
    play:
      '<svg style="width:18px;height:18px;fill:currentColor" viewBox="0 0 24 24" aria-hidden="true"><path d="M8 5v14l11-7z"/></svg>',
  };

  let activeSession = null;
  let globalListenersInstalled = false;

  function extractVideoId(href) {
    if (!href) return "";
    try {
      const u = new URL(href, location.origin);
      if (u.pathname === "/watch") return (u.searchParams.get("v") || "").trim();
      const m = u.pathname.match(/^\/watch\/([A-Za-z0-9_-]{6,24})/);
      if (m) return m[1];
    } catch {}
    return "";
  }

  function fmtSec(sec) {
    const s = Math.max(0, Math.floor(sec || 0));
    const h = Math.floor(s / 3600);
    const m = Math.floor((s % 3600) / 60);
    const r = s % 60;
    const p = (n) => String(n).padStart(2, "0");
    return h ? `${h}:${p(m)}:${p(r)}` : `${p(m)}:${p(r)}`;
  }

  function isAppleWebKit() {
    const ua = navigator.userAgent || "";
    const isIOS = /iPhone|iPad|iPod/i.test(ua) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
    const isSafari = /Safari/i.test(ua) && !/Chrome|Chromium|Android|Edg|OPR/i.test(ua);
    return isIOS || isSafari;
  }

  function isTouchPhone() {
    const narrow = window.matchMedia ? window.matchMedia("(max-width: 900px)").matches : window.innerWidth <= 900;
    const coarse = window.matchMedia ? window.matchMedia("(pointer: coarse)").matches : false;
    return narrow || coarse || /iPhone|iPad|iPod|Android/i.test(navigator.userAgent || "");
  }

  function supportsDashMse() {
    return typeof dashjs !== "undefined" && Boolean(window.MediaSource || window.ManagedMediaSource);
  }

  function canPlayCodec(mimeType, codecStr) {
    const ms = window.MediaSource || window.ManagedMediaSource;
    if (!ms || typeof ms.isTypeSupported !== "function") return true;
    if (codecStr) {
      if (codecStr.includes("codecs=") || codecStr.includes("/")) {
        return ms.isTypeSupported(codecStr);
      }
      if (mimeType) {
        return ms.isTypeSupported(`${mimeType}; codecs="${codecStr}"`);
      }
    }
    return mimeType ? ms.isTypeSupported(mimeType) : true;
  }

  function silenceOriginalContainer(orig) {
    if (!orig) return;
    orig.classList.add("yt-original-player-hidden");
    const origVid = orig.querySelector("video");
    if (!origVid) return;
    const killMedia = () => {
      try {
        origVid.muted = true;
        origVid.volume = 0;
        origVid.pause();
        if (origVid.getAttribute("src")) origVid.removeAttribute("src");
        origVid.querySelectorAll("source").forEach((s) => s.remove());
      } catch {}
    };
    if (!origVid.dataset.ytSilenced) {
      killMedia();
      origVid.dataset.ytSilenced = "1";
      ["play", "playing", "loadeddata"].forEach((ev) => {
        origVid.addEventListener(ev, killMedia, true);
      });
    }
  }

  function buildPlayerDOM(vid) {
    const wrapper = document.createElement("div");
    wrapper.id = "player-wrapper";
    wrapper.dataset.ytVid = vid;
    wrapper.innerHTML = `
      <media-controller id="miku-player" class="yt-miku-controller" noautohide keyboardbackwardseekoffset="5" keyboardforwardseekoffset="5">
        <video slot="media" id="player" poster="/vi/${encodeURIComponent(vid)}/maxres.jpg" playsinline webkit-playsinline x5-playsinline crossorigin="anonymous" preload="auto"></video>
        <div id="quality-menu" role="menu">
          <div id="quality-list"></div>
        </div>
        <div id="volume-menu" role="group">
          <media-mute-button media-controller="miku-player"></media-mute-button>
          <media-volume-range media-controller="miku-player"></media-volume-range>
        </div>
        <media-loading-indicator slot="centered-chrome" noautohide>
          <svg slot="icon" class="miku-m3-spinner" viewBox="0 0 44 44" aria-hidden="true">
            <circle cx="22" cy="22" r="20.2" />
          </svg>
        </media-loading-indicator>
        <div id="autoplay-overlay">
          <button id="autoplay-unlock-btn" type="button">${ICON_SVG.play}<span>点击播放</span></button>
        </div>
        <media-control-bar>
          <media-play-button></media-play-button>
          <media-seek-backward-button seekoffset="5"></media-seek-backward-button>
          <media-seek-forward-button seekoffset="5"></media-seek-forward-button>
          <button id="volume-btn" type="button" title="音量" class="miku-control-btn">${ICON_SVG.volume}</button>
          <media-time-range></media-time-range>
          <media-time-display showduration></media-time-display>
          <media-captions-button style="display:none"></media-captions-button>
          <button id="quality-btn" type="button" title="画质与设置" class="miku-control-btn">${ICON_SVG.gear}<span class="yt-q-badge"></span></button>
          <media-playback-rate-button></media-playback-rate-button>
          <button id="miku-fullscreen-btn" type="button" title="全屏" class="miku-control-btn">${ICON_SVG.expand}</button>
        </media-control-bar>
      </media-controller>
    `;
    return wrapper;
  }

  class YtMikuSession {
    constructor(vid, origContainer) {
      this.vid = vid;
      this.origContainer = origContainer;
      this.destroyed = false;
      this.wrapper = null;
      this.controller = null;
      this.video = null;
      this.dashPlayer = null;
      this.progressiveStreams = [];
      this.qualityOptions = [];
      this.activeQualityKey = "auto";
      this.audioOptions = [];
      this.activeAudioKey = "";
      this.fallbackTried = false;
      this.hudTimer = null;
      this.chromeVisible = true;
      this.chromeHideTimer = null;
      this.placeholder = null;
      this.savedScrollY = 0;
      this.cleanups = [];
      this.meta = null;
      this.resumeAtSec = 0;
      this.resumeApplied = false;
      this.progressTimer = null;
      this.sessionStartAt = Date.now();
      this.lastSyncedSec = -1;
    }

    on(target, evt, fn, opts) {
      if (!target) return;
      target.addEventListener(evt, fn, opts);
      this.cleanups.push(() => {
        try {
          target.removeEventListener(evt, fn, opts);
        } catch {}
      });
    }

    async init() {
      if (this.destroyed) return;
      if (typeof customElements !== "undefined" && customElements.whenDefined) {
        try {
          await customElements.whenDefined("media-controller");
        } catch {}
      }
      if (this.destroyed || !this.origContainer || !this.origContainer.isConnected) return;

      silenceOriginalContainer(this.origContainer);
      const existing = document.getElementById("player-wrapper");
      if (existing) existing.remove();

      this.wrapper = buildPlayerDOM(this.vid);
      this.origContainer.parentNode.insertBefore(this.wrapper, this.origContainer);

      this.controller = this.wrapper.querySelector("#miku-player");
      this.video = this.wrapper.querySelector("#player");

      // Critical for iOS 17+ ManagedMediaSource: allow MMS playback cleanly
      if (!window.MediaSource && window.ManagedMediaSource) {
        try {
          this.video.disableRemotePlayback = true;
        } catch {}
      }

      // Fallback thumbnail if maxres.jpg 404s
      const onImgFallback = () => {
        if (this.video && this.video.poster && this.video.poster.includes("maxres.jpg")) {
          this.video.poster = `/vi/${encodeURIComponent(this.vid)}/hqdefault.jpg`;
        }
      };
      this.video.addEventListener("error", onImgFallback, { once: true });

      this.installZeroSeekClamp();
      this.installReplayGuard();
      this.installFrozenFirstFrameGuard();
      this.installChromeControls();
      this.installMenuControls();
      this.installFullscreen();
      this.installTouchAndKeyboard();
      this.installProgressSync();
      this.buildQualityMenuShell();

      // Load metadata (captions, title, progressive fallback URLs) and DASH MPD in parallel
      const metaPromise = this.fetchMetadata();
      if (supportsDashMse()) {
        this.initDash(`/api/manifest/dash/id/${encodeURIComponent(this.vid)}?local=true`, metaPromise);
      } else {
        const meta = await metaPromise;
        this.initProgressiveFallback(meta);
      }
    }

    installZeroSeekClamp() {
      const v = this.video;
      if (!v || v._ytZeroClamp) return;
      try {
        const desc = Object.getOwnPropertyDescriptor(HTMLMediaElement.prototype, "currentTime");
        if (desc && typeof desc.set === "function") {
          Object.defineProperty(v, "currentTime", {
            get() {
              return desc.get.call(this);
            },
            set(val) {
              const t = Number(val);
              desc.set.call(this, t <= 0 && Number(this.duration) > 1 ? 0.1 : val);
            },
            configurable: true,
          });
          v._ytZeroClamp = true;
        }
      } catch {}
    }

    installReplayGuard() {
      const v = this.video;
      const c = this.controller;
      if (c && !c._ytReplay) {
        this.on(
          c,
          "mediaplayrequest",
          () => {
            if (v.ended || (v.duration > 1 && v.currentTime >= v.duration)) {
              v.currentTime = 0;
            }
          },
          true
        );
        c._ytReplay = true;
      }
      if (v && !v._ytPlayWrap) {
        const origPlay = v.play;
        v.play = function () {
          if (this.ended || (this.duration > 1 && this.currentTime >= this.duration)) {
            this.currentTime = 0;
          }
          return origPlay.apply(this, arguments);
        };
        v._ytPlayWrap = true;
      }
    }

    installFrozenFirstFrameGuard() {
      let checked = false;
      this.on(
        this.video,
        "playing",
        () => {
          if (checked || this.destroyed) return;
          checked = true;
          setTimeout(() => {
            if (this.destroyed || !this.video || this.video.paused) return;
            const q = typeof this.video.getVideoPlaybackQuality === "function" ? this.video.getVideoPlaybackQuality() : null;
            if (this.video.currentTime > 0.25 && q && q.totalVideoFrames <= 1) {
              this.video.currentTime = 0.1;
            }
          }, 450);
        },
        { once: true }
      );
    }

    installProgressSync() {
      if (!this.video) return;
      this.on(this.video, "loadedmetadata", () => this.tryApplyResume());
      this.on(this.video, "pause", () => this.syncProgressNow(false));
      this.on(window, "pagehide", () => this.syncProgressNow(true));
      this.progressTimer = setInterval(() => {
        if (!this.destroyed && this.video && !this.video.paused && !this.video.ended) {
          this.syncProgressNow(false);
        }
      }, 10000);
    }

    tryApplyResume() {
      if (this.destroyed || this.resumeApplied || !this.video) return;
      const resumeSec = Number(this.resumeAtSec || 0);
      const dur = Number(this.video.duration || 0);
      if (resumeSec >= 5 && Number.isFinite(dur) && dur > 15 && resumeSec < dur - 8) {
        if ((this.video.currentTime || 0) < 3) {
          this.resumeApplied = true;
          try {
            this.video.currentTime = resumeSec;
            this.showHud(`已续播至 ${fmtSec(resumeSec)}`, 1400);
          } catch {}
        } else {
          this.resumeApplied = true;
        }
      }
    }

    syncProgressNow(useKeepalive) {
      if (this.destroyed || !this.video || !this.vid) return;
      const cur = Math.floor(Number(this.video.currentTime || 0));
      const dur = Number(this.video.duration || 0);
      if (cur < 1) return;
      if (!useKeepalive && cur === this.lastSyncedSec) return;
      this.lastSyncedSec = cur;
      const prog = dur > 0 ? Math.min(1, cur / dur) : 0;
      const playedSec = Math.max(0, Math.round((Date.now() - this.sessionStartAt) / 1000));
      try {
        fetch("/api/recsys/watch-ping", {
          method: "POST",
          keepalive: Boolean(useKeepalive),
          credentials: "same-origin",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            videoId: this.vid,
            played_sec: playedSec,
            current_sec: cur,
            progress: Number(prog.toFixed(3)),
          }),
        }).catch(() => {});
      } catch {}
    }

    async fetchMetadata() {
      try {
        const [vidResp, histResp] = await Promise.all([
          fetch(`/api/v1/videos/${encodeURIComponent(this.vid)}?local=true&region=TW&hl=zh-CN`, {
            credentials: "same-origin",
          }),
          fetch(`/api/recsys/history?video_id=${encodeURIComponent(this.vid)}`, {
            credentials: "same-origin",
            cache: "no-store",
          }).catch(() => null),
        ]);
        if (histResp && histResp.ok) {
          try {
            const hd = await histResp.json();
            const p = Number(hd && hd.item && hd.item.progress_sec ? hd.item.progress_sec : 0);
            if (p >= 5) {
              this.resumeAtSec = p;
              this.tryApplyResume();
            }
          } catch {}
        }
        if (!vidResp || !vidResp.ok) return null;
        const d = await vidResp.json();
        if (this.destroyed || !d) return null;
        this.meta = d;
        if (Array.isArray(d.formatStreams)) {
          this.progressiveStreams = d.formatStreams;
        }
        this.attachCaptions(d.captions);
        this.updateMediaSession(d);
        return d;
      } catch {
        return null;
      }
    }

    attachCaptions(captions) {
      if (!this.video || !Array.isArray(captions) || !captions.length) return;
      const capBtn = this.wrapper.querySelector("media-captions-button");
      let added = 0;
      for (const cap of captions.slice(0, 8)) {
        if (!cap || !cap.url) continue;
        const tr = document.createElement("track");
        tr.kind = "subtitles";
        tr.label = String(cap.label || cap.language_code || "字幕");
        tr.srclang = String(cap.language_code || "en");
        tr.src = cap.url;
        this.video.appendChild(tr);
        added += 1;
      }
      if (capBtn && added > 0) {
        capBtn.style.display = "inline-flex";
      }
    }

    updateMediaSession(d) {
      if (!("mediaSession" in navigator) || !d) return;
      try {
        navigator.mediaSession.metadata = new MediaMetadata({
          title: d.title || this.vid,
          artist: d.author || "YouTube",
          artwork: [{ src: `${location.origin}/vi/${encodeURIComponent(this.vid)}/hqdefault.jpg`, sizes: "480x360", type: "image/jpeg" }],
        });
        navigator.mediaSession.setActionHandler("play", () => this.video && this.video.play().catch(() => {}));
        navigator.mediaSession.setActionHandler("pause", () => this.video && this.video.pause());
        navigator.mediaSession.setActionHandler("seekbackward", (det) => {
          if (this.video) this.video.currentTime = Math.max(0.1, (this.video.currentTime || 0) - (det.seekOffset || 10));
        });
        navigator.mediaSession.setActionHandler("seekforward", (det) => {
          if (this.video) this.video.currentTime = Math.min(this.video.duration || 0, (this.video.currentTime || 0) + (det.seekOffset || 10));
        });
      } catch {}
    }

    showAutoplayOverlay() {
      const overlay = this.wrapper && this.wrapper.querySelector("#autoplay-overlay");
      const btn = this.wrapper && this.wrapper.querySelector("#autoplay-unlock-btn");
      if (!overlay || !btn) return;
      overlay.classList.add("is-visible");
      btn.onclick = (e) => {
        e.stopPropagation();
        overlay.classList.remove("is-visible");
        if (this.video) this.video.play().catch(() => {});
      };
    }

    hideAutoplayOverlay() {
      const overlay = this.wrapper && this.wrapper.querySelector("#autoplay-overlay");
      if (overlay) overlay.classList.remove("is-visible");
    }

    showHud(text, autoHideMs) {
      if (!this.wrapper) return;
      let hudEl = this.wrapper.querySelector(".miku-seek-hud");
      if (!hudEl) {
        hudEl = document.createElement("div");
        hudEl.className = "miku-seek-hud";
        this.wrapper.appendChild(hudEl);
      }
      hudEl.textContent = text;
      clearTimeout(this.hudTimer);
      if (autoHideMs > 0) {
        this.hudTimer = setTimeout(() => {
          if (hudEl && hudEl.isConnected) hudEl.remove();
        }, autoHideMs);
      }
      return hudEl;
    }

    clearHud() {
      clearTimeout(this.hudTimer);
      const hudEl = this.wrapper && this.wrapper.querySelector(".miku-seek-hud");
      if (hudEl) hudEl.remove();
    }

    setChromeVisible(visible, scheduleHide = true) {
      if (!this.controller) return;
      this.chromeVisible = Boolean(visible);
      this.controller.classList.toggle("yt-chrome-hidden", !this.chromeVisible);
      clearTimeout(this.chromeHideTimer);
      if (!this.chromeVisible) {
        this.closeMenus();
        return;
      }
      if (scheduleHide && this.video && !this.video.paused && !this.isAnyMenuOpen()) {
        this.chromeHideTimer = setTimeout(() => {
          if (!this.destroyed && this.video && !this.video.paused && !this.isAnyMenuOpen()) {
            this.setChromeVisible(false, false);
          }
        }, 3500);
      }
    }

    installChromeControls() {
      this.on(this.video, "play", () => {
        this.hideAutoplayOverlay();
        this.setChromeVisible(true, true);
      });
      this.on(this.video, "pause", () => {
        this.setChromeVisible(true, false);
      });
      this.on(this.controller, "mousemove", () => {
        if (!isTouchPhone()) this.setChromeVisible(true, true);
      });
      const bar = this.wrapper.querySelector("media-control-bar");
      this.on(bar, "pointerdown", () => this.setChromeVisible(true, true));
      this.on(bar, "click", () => this.setChromeVisible(true, true));

      try {
        const savedRate = parseFloat(localStorage.getItem(PLAYBACK_RATE_KEY) || "1");
        if (Number.isFinite(savedRate) && savedRate >= 0.25 && savedRate <= 3) {
          this.video.playbackRate = savedRate;
        }
      } catch {}
      this.on(this.video, "ratechange", () => {
        try {
          localStorage.setItem(PLAYBACK_RATE_KEY, String(this.video.playbackRate || 1));
        } catch {}
        this.syncSpeedMenu();
      });
      this.setChromeVisible(true, true);
    }

    isAnyMenuOpen() {
      const qm = this.wrapper && this.wrapper.querySelector("#quality-menu");
      const vm = this.wrapper && this.wrapper.querySelector("#volume-menu");
      return Boolean((qm && qm.classList.contains("is-open")) || (vm && vm.classList.contains("is-open")));
    }

    closeMenus() {
      const qm = this.wrapper && this.wrapper.querySelector("#quality-menu");
      const vm = this.wrapper && this.wrapper.querySelector("#volume-menu");
      if (qm) qm.classList.remove("is-open");
      if (vm) vm.classList.remove("is-open");
    }

    installMenuControls() {
      const qBtn = this.wrapper.querySelector("#quality-btn");
      const qMenu = this.wrapper.querySelector("#quality-menu");
      const vBtn = this.wrapper.querySelector("#volume-btn");
      const vMenu = this.wrapper.querySelector("#volume-menu");

      if (qBtn && qMenu) {
        this.on(qBtn, "click", (e) => {
          e.stopPropagation();
          const opening = !qMenu.classList.contains("is-open");
          if (vMenu) vMenu.classList.remove("is-open");
          if (opening) {
            this.showMenuView("main", "forward");
            this.syncSpeedMenu();
            qMenu.classList.add("is-open");
            clearTimeout(this.chromeHideTimer);
          } else {
            qMenu.classList.remove("is-open");
            this.setChromeVisible(true, true);
          }
        });
      }

      if (vBtn && vMenu) {
        this.on(vBtn, "click", (e) => {
          e.stopPropagation();
          const opening = !vMenu.classList.contains("is-open");
          if (qMenu) qMenu.classList.remove("is-open");
          vMenu.classList.toggle("is-open", opening);
          if (opening) clearTimeout(this.chromeHideTimer);
          else this.setChromeVisible(true, true);
        });
      }

      this.on(document, "click", (e) => {
        if (!this.wrapper) return;
        const target = e.target;
        if (qMenu && qBtn && !qMenu.contains(target) && !qBtn.contains(target)) {
          qMenu.classList.remove("is-open");
        }
        if (vMenu && vBtn && !vMenu.contains(target) && !vBtn.contains(target)) {
          vMenu.classList.remove("is-open");
        }
      });
    }

    showMenuView(name, dir) {
      const list = this.wrapper && this.wrapper.querySelector("#quality-list");
      const menu = this.wrapper && this.wrapper.querySelector("#quality-menu");
      if (!list) return;
      list.querySelectorAll("[data-menu-view]").forEach((v) => {
        const on = v.dataset.menuView === name;
        v.hidden = !on;
        if (on) v.dataset.menuDir = dir || "forward";
      });
      if (menu) menu.scrollTop = 0;
    }

    buildQualityMenuShell() {
      const list = this.wrapper && this.wrapper.querySelector("#quality-list");
      if (!list) return;
      list.innerHTML = "";

      const backBtn = (target) => {
        const b = document.createElement("button");
        b.type = "button";
        b.className = "yt-menu-back";
        b.innerHTML = `${ICON_SVG.chevLeft}<span>返回</span>`;
        b.onclick = (e) => {
          e.stopPropagation();
          this.showMenuView(target, "back");
        };
        return b;
      };

      const navRow = (label, attr, target, defVal) => {
        const b = document.createElement("button");
        b.type = "button";
        const l = document.createElement("span");
        l.textContent = label;
        const r = document.createElement("span");
        r.className = "yt-menu-val";
        const v = document.createElement("span");
        v.setAttribute(attr, "1");
        v.textContent = defVal;
        r.appendChild(v);
        r.insertAdjacentHTML("beforeend", ICON_SVG.chevRight);
        b.appendChild(l);
        b.appendChild(r);
        b.onclick = (e) => {
          e.stopPropagation();
          if (target === "speed") this.syncSpeedMenu();
          this.showMenuView(target, "forward");
        };
        return b;
      };

      const main = document.createElement("div");
      main.dataset.menuView = "main";
      main.appendChild(navRow("画质", "data-res-val", "video", "加载中"));
      main.appendChild(navRow("音轨", "data-audio-val", "audio", "默认"));
      main.appendChild(navRow("倍速", "data-speed-val", "speed", "1x"));
      list.appendChild(main);

      const videoView = document.createElement("div");
      videoView.dataset.menuView = "video";
      videoView.hidden = true;
      videoView.appendChild(backBtn("main"));
      const vOpts = document.createElement("div");
      vOpts.dataset.videoOptions = "1";
      vOpts.style.display = "flex";
      vOpts.style.flexDirection = "column";
      vOpts.style.gap = "2px";
      videoView.appendChild(vOpts);
      list.appendChild(videoView);

      const audioView = document.createElement("div");
      audioView.dataset.menuView = "audio";
      audioView.hidden = true;
      audioView.appendChild(backBtn("main"));
      const aOpts = document.createElement("div");
      aOpts.dataset.audioOptions = "1";
      aOpts.style.display = "flex";
      aOpts.style.flexDirection = "column";
      aOpts.style.gap = "2px";
      audioView.appendChild(aOpts);
      list.appendChild(audioView);

      const speedView = document.createElement("div");
      speedView.dataset.menuView = "speed";
      speedView.hidden = true;
      speedView.appendChild(backBtn("main"));
      for (const rate of [2, 1.5, 1.25, 1, 0.75, 0.5]) {
        const b = document.createElement("button");
        b.type = "button";
        b.dataset.speedRate = String(rate);
        b.innerHTML = `<span>${rate}x</span>${ICON_SVG.check}`;
        b.onclick = (e) => {
          e.stopPropagation();
          if (this.video) this.video.playbackRate = rate;
          this.syncSpeedMenu();
          this.closeMenus();
          this.setChromeVisible(true, true);
        };
        speedView.appendChild(b);
      }
      list.appendChild(speedView);
      this.syncSpeedMenu();
    }

    syncSpeedMenu() {
      const list = this.wrapper && this.wrapper.querySelector("#quality-list");
      if (!list || !this.video) return;
      const cur = Number(this.video.playbackRate || 1);
      list.querySelectorAll("button[data-speed-rate]").forEach((b) => {
        b.classList.toggle("active", Number(b.dataset.speedRate) === cur);
      });
      const sv = list.querySelector("[data-speed-val]");
      if (sv) sv.textContent = `${cur}x`;
    }

    initDash(mpdUrl, metaPromise) {
      if (this.destroyed) return;
      try {
        const absUrl = new URL(mpdUrl, window.location.href).href;
        this.dashPlayer = dashjs.MediaPlayer().create();
        try {
          if (typeof this.dashPlayer.setInitialMediaSettingsFor === "function") {
            this.dashPlayer.setInitialMediaSettingsFor("audio", { lang: "zh" });
          }
        } catch {}
        this.dashPlayer.initialize(this.video, absUrl, false);
        this.dashPlayer.updateSettings({
          streaming: {
            fragmentRequestTimeout: 45000,
            retryAttempts: { MediaSegment: 5, InitializationSegment: 5, IndexSegment: 5 },
            buffer: {
              fastSwitchEnabled: true,
              bufferTimeAtTopQuality: 45,
              bufferTimeDefault: 25,
              bufferToKeep: 600,
              bufferPruningInterval: 30,
            },
            gaps: { jumpGaps: true, jumpLargeGaps: true, smallGapLimit: 1.5 },
            abr: {
              autoSwitchBitrate: { video: false, audio: false },
              rules: { abandonRequestsRule: { active: true } },
            },
          },
        });

        this.dashPlayer.on(dashjs.MediaPlayer.events.STREAM_INITIALIZED, () => {
          if (this.destroyed) return;
          this.onDashStreamInitialized();
        });

        this.dashPlayer.on(dashjs.MediaPlayer.events.QUALITY_CHANGE_RENDERED, (ev) => {
          if (this.destroyed) return;
          if (!ev || ev.mediaType === "video") this.syncDashRenderedQuality();
        });

        this.dashPlayer.on(dashjs.MediaPlayer.events.ERROR, async (ev) => {
          if (this.destroyed || this.fallbackTried) return;
          const err = ev && ev.error;
          const code = err && err.code;
          // If manifest/stream initialization fails fatally before playback advances, fall back to progressive MP4
          if (!this.video || this.video.currentTime < 1) {
            if (code === 10 || code === 11 || code === 25 || code === 29 || !code) {
              this.fallbackTried = true;
              this.destroyDashOnly();
              const meta = this.meta || (await metaPromise);
              this.initProgressiveFallback(meta);
            }
          }
        });

        // Keep video paused by default on initial load; user taps Play to start.
      } catch {
        metaPromise.then((meta) => this.initProgressiveFallback(meta));
      }
    }

    onDashStreamInitialized() {
      if (!this.dashPlayer) return;
      const apple = isAppleWebKit();

      const formatAudioLang = (lang, rawLabel) => {
        const l = String(lang || "").trim().toLowerCase();
        const lbl = String(rawLabel || "").trim();
        if (!l) return lbl || "未知语言";
        if (l === "zh-hans" || l === "zh-cn" || l === "zh-sg" || l === "zh") return "中文(简体)";
        if (l === "zh-hant" || l === "zh-tw" || l === "zh-hk" || l === "zh-mo") return "中文(繁体)";
        try {
          if (typeof Intl !== "undefined" && typeof Intl.DisplayNames === "function") {
            const dn = new Intl.DisplayNames(["zh-CN"], { type: "language" });
            const name = dn.of(lang);
            if (name && name.toLowerCase() !== l) return name;
          }
        } catch {}
        return lbl || String(lang);
      };

      const getZhRank = (lang, rawLabel) => {
        const l = String(lang || "").trim().toLowerCase();
        const lbl = String(rawLabel || "").trim().toLowerCase();
        if (l === "zh" || l === "zh-cn" || l === "zh-hans" || l === "zh-sg") return 0;
        if (l.startsWith("zh") || lbl.includes("chinese") || lbl.includes("中文") || lbl.includes("mandarin")) return 1;
        return 2;
      };

      // 1. Audio selection: prefer Chinese (Simplified > Traditional) > Original > Dubbed, plus mp4a + highest bitrate
      try {
        const atracks = this.dashPlayer.getTracksFor("audio") || [];
        const candidates = [];
        for (const t of atracks) {
          if (!canPlayCodec(t.mimeType, t.codec)) continue;
          const roles = Array.isArray(t.roles) ? t.roles.map((r) => String(r).toLowerCase()) : [];
          const rawLabel = Array.isArray(t.labels) && t.labels[0] && t.labels[0].text ? t.labels[0].text : "";
          const isDub = roles.includes("dub") || /dubbed/i.test(rawLabel);
          const isMain = roles.includes("main") || (!isDub && !roles.includes("alternate"));
          const isOriginal = !isDub && (!roles.includes("alternate") || /original/i.test(rawLabel));
          const zhRank = getZhRank(t.lang, rawLabel);
          const langDisplay = formatAudioLang(t.lang, rawLabel);
          const origTag = isOriginal && rawLabel.toLowerCase().includes("original") ? " (原声)" : (!t.lang && isMain ? "原声" : "");
          const isMp4 = (t.mimeType || "").includes("mp4");
          const bl = Array.isArray(t.bitrateList) ? t.bitrateList : [];
          const reps = bl.length ? bl : [{ id: t.id, bandwidth: t.bitrate || 128000 }];
          for (const rep of reps) {
            const bw = Number(rep.bandwidth || 0);
            const kbps = Math.round(bw / 1000) || 128;
            candidates.push({
              key: `${t.index}:${rep.id || kbps}`,
              track: t,
              repId: rep.id ? String(rep.id) : null,
              zhRank,
              isOriginal,
              isMain,
              isMp4,
              bw,
              label: `${langDisplay}${origTag} · ${kbps}k`,
            });
          }
        }
        candidates.sort((a, b) => {
          if (a.zhRank !== b.zhRank) return a.zhRank - b.zhRank;
          if (a.isOriginal !== b.isOriginal) return a.isOriginal ? -1 : 1;
          if (a.isMain !== b.isMain) return a.isMain ? -1 : 1;
          if (apple && a.isMp4 !== b.isMp4) return a.isMp4 ? -1 : 1;
          return b.bw - a.bw;
        });
        this.audioOptions = candidates;
        if (candidates[0]) {
          this.selectDashAudio(candidates[0]);
        }
        this.renderAudioOptions();
      } catch {}

      // 2. Video resolution options across playable tracks
      try {
        const vtracks = this.dashPlayer.getTracksFor("video") || [];
        const rawList = [];
        for (const t of vtracks) {
          if (!canPlayCodec(t.mimeType, t.codec)) continue;
          const isAvc = /avc1/i.test(t.codec || "");
          const isMp4 = (t.mimeType || "").includes("mp4");
          const bl = Array.isArray(t.bitrateList) ? t.bitrateList : [];
          for (const rep of bl) {
            const w = Number(rep.width || 0);
            const h = Number(rep.height || 0);
            const dim = w && h ? Math.min(w, h) : h || w || 0;
            if (!dim) continue;
            const fps = Math.round(Number(rep.frameRate || 30)) || 30;
            const bw = Number(rep.bandwidth || 0);
            rawList.push({
              track: t,
              repId: rep.id != null ? String(rep.id) : null,
              height: dim,
              fps,
              bw,
              isAvc,
              isMp4,
              dedupKey: `${dim}:${fps >= 50 ? 60 : 30}`,
              label: fps >= 50 ? `${dim}p 60fps` : `${dim}p`,
            });
          }
        }

        // Deduplicate by (height, 30/60fps): prefer AVC (H.264) on iOS/Safari & desktop reliability, then higher bitrate
        const byRes = new Map();
        for (const item of rawList) {
          const prev = byRes.get(item.dedupKey);
          if (!prev) {
            byRes.set(item.dedupKey, item);
          } else {
            const itemPref = (item.isAvc ? 2 : 0) + (item.isMp4 ? 1 : 0);
            const prevPref = (prev.isAvc ? 2 : 0) + (prev.isMp4 ? 1 : 0);
            if (itemPref > prevPref || (itemPref === prevPref && item.bw > prev.bw)) {
              byRes.set(item.dedupKey, item);
            }
          }
        }

        const sorted = Array.from(byRes.values()).sort((a, b) => {
          if (b.height !== a.height) return b.height - a.height;
          if (b.fps !== a.fps) return b.fps - a.fps;
          return b.bw - a.bw;
        });
        this.qualityOptions = sorted;
        this.renderVideoOptions();

        // Pick initial quality: saved preference or highest <= 1080p (never stuck at 360p!)
        let pref = "";
        try {
          pref = localStorage.getItem(PREFERRED_QUALITY_KEY) || "";
        } catch {}

        if (pref === "auto") {
          this.enableAutoAbr();
        } else {
          const targetH = parseInt(pref, 10) || 1080;
          let pick = sorted.find((x) => x.height <= targetH);
          if (!pick) pick = sorted[sorted.length - 1];
          if (pick) this.selectDashQuality(pick, false);
        }
      } catch {}
    }

    selectDashAudio(item) {
      if (!this.dashPlayer || !item) return;
      try {
        const curT = this.dashPlayer.getCurrentTrackFor("audio");
        if (item.track && (!curT || curT.index !== item.track.index)) {
          this.dashPlayer.setCurrentTrack(item.track);
        }
        if (item.repId) {
          this.dashPlayer.setRepresentationForTypeById("audio", item.repId, true);
        }
        this.activeAudioKey = item.key;
        this.syncAudioUI(item.label);
      } catch {}
    }

    enableAutoAbr() {
      if (!this.dashPlayer) return;
      try {
        this.dashPlayer.updateSettings({
          streaming: { abr: { autoSwitchBitrate: { video: true } } },
        });
        this.activeQualityKey = "auto";
        this.syncQualityUI("自动", "自动");
        try {
          localStorage.setItem(PREFERRED_QUALITY_KEY, "auto");
        } catch {}
      } catch {}
    }

    selectDashQuality(item, savePref = true) {
      if (!this.dashPlayer || !item) return;
      try {
        this.dashPlayer.updateSettings({
          streaming: { abr: { autoSwitchBitrate: { video: false } } },
        });
        const curT = this.dashPlayer.getCurrentTrackFor("video");
        if (item.track && (!curT || curT.index !== item.track.index)) {
          this.dashPlayer.setCurrentTrack(item.track);
        }
        if (item.repId) {
          this.dashPlayer.setRepresentationForTypeById("video", item.repId, true);
        }
        this.activeQualityKey = item.dedupKey;
        this.syncQualityUI(item.label, `${item.height}p`);
        if (savePref) {
          try {
            localStorage.setItem(PREFERRED_QUALITY_KEY, String(item.height));
          } catch {}
        }
      } catch {}
    }

    syncDashRenderedQuality() {
      if (!this.dashPlayer || this.activeQualityKey !== "auto") return;
      try {
        const rep = this.dashPlayer.getCurrentRepresentationForType("video");
        if (!rep) return;
        const dim = rep.width && rep.height ? Math.min(rep.width, rep.height) : rep.height || 0;
        if (dim) {
          this.syncQualityUI(`自动 (${dim}p)`, `${dim}p`);
        }
      } catch {}
    }

    renderVideoOptions() {
      const box = this.wrapper && this.wrapper.querySelector("[data-video-options]");
      if (!box) return;
      box.innerHTML = "";

      if (this.dashPlayer && this.qualityOptions.length > 0) {
        const autoBtn = document.createElement("button");
        autoBtn.type = "button";
        autoBtn.dataset.qKey = "auto";
        autoBtn.innerHTML = `<span>自动 (ABR)</span>${ICON_SVG.check}`;
        autoBtn.onclick = (e) => {
          e.stopPropagation();
          this.enableAutoAbr();
          this.closeMenus();
          this.setChromeVisible(true, true);
        };
        box.appendChild(autoBtn);
      }

      for (const item of this.qualityOptions) {
        const b = document.createElement("button");
        b.type = "button";
        b.dataset.qKey = item.dedupKey;
        b.innerHTML = `<span>${item.label}</span>${ICON_SVG.check}`;
        b.onclick = (e) => {
          e.stopPropagation();
          if (this.dashPlayer) {
            this.selectDashQuality(item, true);
          } else if (item.url) {
            this.switchProgressiveSource(item);
          }
          this.closeMenus();
          this.setChromeVisible(true, true);
        };
        box.appendChild(b);
      }
    }

    renderAudioOptions() {
      const box = this.wrapper && this.wrapper.querySelector("[data-audio-options]");
      if (!box) return;
      box.innerHTML = "";
      for (const item of this.audioOptions) {
        const b = document.createElement("button");
        b.type = "button";
        b.dataset.aKey = item.key;
        b.innerHTML = `<span>${item.label}</span>${ICON_SVG.check}`;
        b.onclick = (e) => {
          e.stopPropagation();
          this.selectDashAudio(item);
          this.closeMenus();
          this.setChromeVisible(true, true);
        };
        box.appendChild(b);
      }
      if (this.audioOptions[0]) {
        this.syncAudioUI(this.audioOptions[0].label);
      }
    }

    syncQualityUI(menuLabel, badgeText) {
      const list = this.wrapper && this.wrapper.querySelector("#quality-list");
      if (list) {
        list.querySelectorAll("[data-video-options] button").forEach((b) => {
          b.classList.toggle("active", b.dataset.qKey === this.activeQualityKey);
        });
        const rv = list.querySelector("[data-res-val]");
        if (rv) rv.textContent = menuLabel;
      }
      const badge = this.wrapper && this.wrapper.querySelector("#quality-btn .yt-q-badge");
      if (badge) badge.textContent = badgeText || "";
    }

    syncAudioUI(label) {
      const list = this.wrapper && this.wrapper.querySelector("#quality-list");
      if (!list) return;
      list.querySelectorAll("[data-audio-options] button").forEach((b) => {
        b.classList.toggle("active", b.dataset.aKey === this.activeAudioKey);
      });
      const av = list.querySelector("[data-audio-val]");
      if (av) av.textContent = label || "默认";
    }

    initProgressiveFallback(meta) {
      if (this.destroyed || !this.video) return;
      const streams = (meta && Array.isArray(meta.formatStreams) ? meta.formatStreams : this.progressiveStreams) || [];
      if (!streams.length) return;
      const parsed = streams
        .map((s) => {
          const m = /(\d+)p/i.exec(String(s.qualityLabel || s.resolution || "360p"));
          const h = m ? parseInt(m[1], 10) : 360;
          return {
            dedupKey: `prog:${h}:${s.itag || s.qualityLabel}`,
            height: h,
            label: String(s.qualityLabel || `${h}p`),
            url: s.url,
          };
        })
        .filter((s) => s.url)
        .sort((a, b) => b.height - a.height);
      if (!parsed.length) return;
      this.qualityOptions = parsed;
      this.renderVideoOptions();
      this.switchProgressiveSource(parsed[0], false);
    }

    switchProgressiveSource(item, resume = true) {
      if (!this.video || !item || !item.url) return;
      const t = resume ? this.video.currentTime || 0 : 0;
      const wasPaused = resume ? this.video.paused : false;
      this.video.src = item.url;
      this.video.load();
      this.activeQualityKey = item.dedupKey;
      this.syncQualityUI(item.label, `${item.height}p`);
      if (t > 0.2) {
        const onMeta = () => {
          try {
            this.video.currentTime = t;
          } catch {}
          if (!wasPaused) this.video.play().catch(() => {});
        };
        this.video.addEventListener("loadedmetadata", onMeta, { once: true });
      } else if (!wasPaused) {
        // Keep video paused by default on initial load; user taps Play to start.
      }
    }

    isRotatedLandscape() {
      return Boolean(
        this.wrapper &&
          this.wrapper.classList.contains("miku-web-fullscreen") &&
          this.wrapper.classList.contains("miku-web-landscape") &&
          window.innerHeight > window.innerWidth
      );
    }

    installFullscreen() {
      const fsBtn = this.wrapper.querySelector("#miku-fullscreen-btn");
      if (!fsBtn) return;

      const updateIcon = (isFs) => {
        fsBtn.innerHTML = isFs ? ICON_SVG.compress : ICON_SVG.expand;
      };

      const toggleWebFullscreen = (force) => {
        if (!this.wrapper) return;
        const next = typeof force === "boolean" ? force : !this.wrapper.classList.contains("miku-web-fullscreen");
        if (next) {
          this.savedScrollY = window.scrollY || 0;
          if (!this.placeholder) {
            this.placeholder = document.createElement("div");
            this.placeholder.style.display = "none";
          }
          if (this.wrapper.parentNode && this.wrapper.parentNode !== document.body) {
            this.wrapper.parentNode.insertBefore(this.placeholder, this.wrapper);
            document.body.appendChild(this.wrapper);
          }
          document.documentElement.classList.add("miku-lock-scroll");
          document.body.classList.add("miku-lock-scroll");
          this.wrapper.classList.add("miku-web-fullscreen");
          this.wrapper.classList.toggle("miku-web-landscape", isTouchPhone());
        } else {
          this.wrapper.classList.remove("miku-web-fullscreen", "miku-web-landscape");
          document.documentElement.classList.remove("miku-lock-scroll");
          document.body.classList.remove("miku-lock-scroll");
          if (this.placeholder && this.placeholder.parentNode) {
            this.placeholder.parentNode.insertBefore(this.wrapper, this.placeholder);
            this.placeholder.remove();
          }
          window.scrollTo(0, this.savedScrollY);
        }
        updateIcon(next);
        window.dispatchEvent(new Event("resize"));
      };

      this._exitWebFullscreen = () => toggleWebFullscreen(false);
      this._toggleFullscreen = () => {
        const useWebOnly = isAppleWebKit() || isTouchPhone();
        const isNativeSupported = Boolean(this.wrapper.requestFullscreen || this.wrapper.webkitRequestFullscreen);
        if (!useWebOnly && isNativeSupported) {
          if (document.fullscreenElement || document.webkitFullscreenElement) {
            (document.exitFullscreen || document.webkitExitFullscreen).call(document);
          } else {
            const req = this.wrapper.requestFullscreen || this.wrapper.webkitRequestFullscreen;
            Promise.resolve(req.call(this.wrapper)).catch(() => toggleWebFullscreen());
          }
        } else {
          toggleWebFullscreen();
        }
      };

      this.on(fsBtn, "click", (e) => {
        e.stopPropagation();
        this._toggleFullscreen();
      });

      ["fullscreenchange", "webkitfullscreenchange"].forEach((evt) => {
        this.on(document, evt, () => {
          updateIcon(Boolean(document.fullscreenElement || document.webkitFullscreenElement));
        });
      });

      this.on(document, "keydown", (e) => {
        if (e.key === "Escape" && this.wrapper && this.wrapper.classList.contains("miku-web-fullscreen")) {
          toggleWebFullscreen(false);
        }
      });
    }

    installTouchAndKeyboard() {
      const c = this.controller;
      const v = this.video;
      if (!c || !v) return;

      // Rotated <media-time-range> touch seeking (exact 1:1 from mikuinvidious)
      const timeRange = c.querySelector("media-time-range");
      if (timeRange) {
        const seekFromRotated = (e) => {
          if (!this.isRotatedLandscape() || !v.duration || !e.touches.length) return;
          e.preventDefault();
          e.stopPropagation();
          const rect = timeRange.getBoundingClientRect();
          const ratio = Math.max(0, Math.min(1, (e.touches[0].clientY - rect.top) / Math.max(rect.height, 1)));
          v.currentTime = Math.max(0.1, ratio * v.duration);
        };
        this.on(timeRange, "touchstart", seekFromRotated, { passive: false });
        this.on(timeRange, "touchmove", seekFromRotated, { passive: false });
      }

      const isOverlayTarget = (el) =>
        Boolean(el && el.closest && el.closest("media-control-bar, #quality-menu, #volume-menu, #autoplay-overlay"));

      // Touch: gentle swipe seek + single tap hide/show chrome + double tap play/pause
      let startX = 0;
      let startY = 0;
      let startTime = 0;
      let swiping = false;
      let targetTime = 0;
      let lastTapAt = 0;
      let singleTapTimer = null;

      this.on(
        c,
        "touchstart",
        (e) => {
          if (e.touches.length !== 1 || isOverlayTarget(e.target)) return;
          startX = e.touches[0].clientX;
          startY = e.touches[0].clientY;
          startTime = v.currentTime || 0;
          targetTime = startTime;
          swiping = false;
        },
        { passive: true }
      );

      this.on(
        c,
        "touchmove",
        (e) => {
          if (e.touches.length !== 1 || !v.duration || isOverlayTarget(e.target)) return;
          const dxRaw = e.touches[0].clientX - startX;
          const dyRaw = e.touches[0].clientY - startY;
          const rotated = this.isRotatedLandscape();
          const primaryDelta = rotated ? dyRaw : dxRaw;
          const secondaryDelta = rotated ? dxRaw : dyRaw;

          if (!swiping) {
            if (Math.abs(primaryDelta) > 18 && Math.abs(primaryDelta) > Math.abs(secondaryDelta) * 1.25) {
              swiping = true;
              clearTimeout(singleTapTimer);
            } else {
              return;
            }
          }

          e.preventDefault();
          const span = rotated ? Math.max(window.innerHeight || 667, 300) : Math.max(this.wrapper.clientWidth || 320, 300);
          // Gentle seek range: at most 60s across full player width (20% of short videos, min 30s)
          const maxSpanSec = Math.min(Math.max(v.duration * 0.2, 30), 60);
          const deltaSec = (primaryDelta / span) * maxSpanSec;
          targetTime = Math.max(0.1, Math.min(v.duration - 0.5, startTime + deltaSec));
          const diff = Math.round(targetTime - startTime);
          const sign = diff >= 0 ? "+" : "-";
          this.showHud(`${sign}${fmtSec(Math.abs(diff))}  ·  ${fmtSec(targetTime)} / ${fmtSec(v.duration)}`, 0);
        },
        { passive: false }
      );

      const endTouch = (e) => {
        if (swiping && v.duration) {
          v.currentTime = targetTime;
          swiping = false;
          this.clearHud();
          lastTapAt = 0;
          return;
        }
        swiping = false;
        if (e.type !== "touchend" || isOverlayTarget(e.target)) return;

        // If any menu was open, a single tap closes the menu first
        if (this.isAnyMenuOpen()) {
          this.closeMenus();
          this.setChromeVisible(true, true);
          lastTapAt = 0;
          return;
        }

        const now = Date.now();
        if (now - lastTapAt < 240) {
          lastTapAt = 0;
          clearTimeout(singleTapTimer);
          if (v.paused) {
            v.play().catch(() => {});
            this.showHud("播放", 600);
          } else {
            v.pause();
            this.showHud("暂停", 600);
          }
        } else {
          lastTapAt = now;
          clearTimeout(singleTapTimer);
          singleTapTimer = setTimeout(() => {
            if (!this.destroyed) {
              this.setChromeVisible(!this.chromeVisible, true);
            }
          }, 240);
        }
      };
      this.on(c, "touchend", endTouch, { passive: true });
      this.on(c, "touchcancel", endTouch, { passive: true });

      // Desktop mouse click & double click
      let lastTouchEndAt = 0;
      this.on(c, "touchend", () => { lastTouchEndAt = Date.now(); }, { passive: true });
      this.on(c, "click", (e) => {
        if (Date.now() - lastTouchEndAt < 450 || isOverlayTarget(e.target)) return;
        if (this.isAnyMenuOpen()) {
          this.closeMenus();
          return;
        }
        if (v.paused) v.play().catch(() => {});
        else v.pause();
      });
      this.on(c, "dblclick", (e) => {
        if (isOverlayTarget(e.target)) return;
        e.preventDefault();
        if (this._toggleFullscreen) this._toggleFullscreen();
      });

      // Keyboard shortcuts (Left/Right ±5s, Space play/pause)
      this.on(
        document,
        "keydown",
        (e) => {
          if (e.metaKey || e.ctrlKey || e.altKey) return;
          const act = document.activeElement;
          if (act && act.closest && act.closest("input, textarea, select, [contenteditable='true'], [contenteditable='']")) return;
          if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
            if (!Number.isFinite(v.duration) || v.duration <= 0) return;
            e.preventDefault();
            e.stopPropagation();
            const step = e.key === "ArrowRight" ? 5 : -5;
            const next = Math.max(0.1, Math.min(v.duration - 0.5, (v.currentTime || 0) + step));
            v.currentTime = next;
            this.showHud(`${step > 0 ? "快进 5s" : "快退 5s"}  ·  ${fmtSec(next)} / ${fmtSec(v.duration)}`, 700);
          }
        },
        true
      );
    }

    destroyDashOnly() {
      if (this.dashPlayer) {
        try {
          this.dashPlayer.reset();
        } catch {}
        this.dashPlayer = null;
      }
    }

    destroy() {
      this.syncProgressNow(true);
      this.destroyed = true;
      clearInterval(this.progressTimer);
      clearTimeout(this.hudTimer);
      clearTimeout(this.chromeHideTimer);
      if (this._exitWebFullscreen && this.wrapper && this.wrapper.classList.contains("miku-web-fullscreen")) {
        this._exitWebFullscreen();
      }
      this.destroyDashOnly();
      for (const fn of this.cleanups) fn();
      this.cleanups = [];
      if (this.wrapper && this.wrapper.isConnected) {
        this.wrapper.remove();
      }
      this.wrapper = null;
    }
  }

  function reconcile() {
    const vid = extractVideoId(location.href);
    const orig = document.getElementById("player-container");

    if (!vid) {
      if (activeSession) {
        activeSession.destroy();
        activeSession = null;
      }
      return;
    }

    if (!orig) return;

    if (activeSession && activeSession.vid === vid && activeSession.wrapper && activeSession.wrapper.isConnected) {
      silenceOriginalContainer(orig);
      return;
    }

    if (activeSession) {
      activeSession.destroy();
      activeSession = null;
    }
    activeSession = new YtMikuSession(vid, orig);
    activeSession.init();
  }

  function installObservers() {
    if (globalListenersInstalled) return;
    globalListenersInstalled = true;

    let scheduled = false;
    function schedule() {
      if (scheduled) return;
      scheduled = true;
      queueMicrotask(() => {
        scheduled = false;
        reconcile();
      });
    }
    for (const method of ["pushState", "replaceState"]) {
      const original = history[method];
      history[method] = function (...args) {
        const result = original.apply(this, args);
        schedule();
        return result;
      };
    }
    window.addEventListener("popstate", schedule);
    if (document.body) {
      const selector = "#player-container, #player-wrapper";
      const obs = new MutationObserver(records => {
        for (const record of records) {
          if (record.target.closest?.("#player-wrapper")) continue;
          if (record.target.closest?.("#player-container")) {
            if (Array.from(record.addedNodes).some(node => node.matches?.("video") || node.querySelector?.("video"))) schedule();
            continue;
          }
          for (const nodes of [record.addedNodes, record.removedNodes]) {
            if (Array.from(nodes).some(node => node.matches?.(selector) || node.querySelector?.(selector))) {
              schedule();
              return;
            }
          }
        }
      });
      obs.observe(document.body, { childList: true, subtree: true });
    }
    reconcile();
  }

  window.YtMikuPlayer = { reconcile };
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", installObservers);
  } else {
    installObservers();
  }
})();
