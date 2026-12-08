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

  function enhanceHomepage(roots = [document]) {
    protectIconsFromTranslate(roots);
    attachThumbnailFallback(roots);
    syncMobilePhoneClass();
    syncRecoSession(false);
    fetchStatus(false);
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
