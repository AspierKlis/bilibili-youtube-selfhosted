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

    parent.append(modeSeg, lvlSeg);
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

