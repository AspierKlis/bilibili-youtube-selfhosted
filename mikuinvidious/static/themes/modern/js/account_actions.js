(function () {
  "use strict";

  function getCsrfToken() {
    return (
      document.querySelector('meta[name="csrf-token"]')?.getAttribute("content") || ""
    );
  }

  async function postJson(url, payload) {
    const resp = await fetch(url, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": getCsrfToken(),
      },
      body: JSON.stringify(payload),
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok || !data.ok) {
      throw new Error(data.message || `HTTP ${resp.status}`);
    }
    return data;
  }

  function updateUnreadBadges() {
    const badges = document.querySelectorAll(".msg-unread-badge");
    if (!badges.length) return;
    fetch("/api/account/messages/unread")
      .then((r) => (r.ok ? r.json() : null))
      .then((data) => {
        if (!data || !data.ok || !data.unread) return;
        const total = Number(data.unread.total || 0);
        badges.forEach((el) => {
          if (total > 0) {
            el.textContent = total > 99 ? "99+" : String(total);
            el.classList.remove("hidden");
          } else {
            el.classList.add("hidden");
          }
        });
      })
      .catch(() => {});
  }

  function setupFavModal() {
    const favBtn = document.getElementById("video-fav-btn");
    const modal = document.getElementById("fav-modal");
    const listEl = document.getElementById("fav-folders-list");
    const saveBtn = document.getElementById("fav-save-btn");
    const closeBtns = document.querySelectorAll("[data-close-fav]");
    const statusEl = document.getElementById("fav-status-msg");
    const createForm = document.getElementById("fav-create-form");
    const newTitleInput = document.getElementById("fav-new-title");
    if (!favBtn || !modal || !listEl || !saveBtn) return;

    let initialChecked = new Set();
    let selectedIds = new Set();
    let allFolders = [];
    let customExpanded = false;
    let customPage = 1;
    const PAGE_SIZE = 8;

    function createFolderRow(f) {
      const fid = String(f.id);
      const label = document.createElement("label");
      label.className =
        "flex items-center justify-between p-2.5 rounded-xl hover:bg-surface-container-high cursor-pointer";
      const left = document.createElement("div");
      left.className = "flex items-center gap-3 min-w-0";
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.value = fid;
      cb.checked = selectedIds.has(fid);
      cb.className = "w-4 h-4 accent-primary shrink-0";
      cb.addEventListener("change", () => {
        if (cb.checked) selectedIds.add(fid);
        else selectedIds.delete(fid);
      });
      const title = document.createElement("span");
      title.className = "text-sm font-medium text-on-surface truncate";
      title.textContent = f.title || `收藏夹 ${f.id}`;
      left.appendChild(cb);
      left.appendChild(title);
      const count = document.createElement("span");
      count.className = "text-xs text-on-surface-variant shrink-0 ml-2";
      count.textContent = `${f.media_count || 0}`;
      label.appendChild(left);
      label.appendChild(count);
      return label;
    }

    function renderFolderList() {
      listEl.innerHTML = "";
      if (!allFolders.length) {
        listEl.innerHTML =
          '<p class="text-sm text-on-surface-variant py-4 text-center">暂无收藏夹</p>';
        return;
      }

      const defIdx = allFolders.findIndex((f) => (f.title || "").trim() === "默认收藏夹");
      const defaultFolder = defIdx >= 0 ? allFolders[defIdx] : allFolders[0];
      const customFolders = allFolders.filter((f) => f !== defaultFolder);

      if (defaultFolder) {
        const defHeader = document.createElement("div");
        defHeader.className = "text-xs font-semibold text-on-surface-variant px-1 pb-1";
        defHeader.textContent = "默认文件夹";
        listEl.appendChild(defHeader);
        listEl.appendChild(createFolderRow(defaultFolder));
      }

      if (customFolders.length) {
        const checkedCustomCount = customFolders.filter((f) => selectedIds.has(String(f.id))).length;
        const toggleBtn = document.createElement("button");
        toggleBtn.type = "button";
        toggleBtn.className =
          "w-full flex items-center justify-between px-2.5 py-2 mt-2 rounded-xl bg-surface-container hover:bg-surface-container-high text-xs font-semibold text-on-surface transition-colors cursor-pointer";
        const leftTxt = document.createElement("span");
        leftTxt.textContent =
          `自定义文件夹 (${customFolders.length})` +
          (checkedCustomCount ? ` · 已选 ${checkedCustomCount}` : "");
        const arrow = document.createElement("i");
        arrow.className = `icon ${customExpanded ? "ion-ios-arrow-up" : "ion-ios-arrow-down"} text-sm`;
        toggleBtn.appendChild(leftTxt);
        toggleBtn.appendChild(arrow);
        toggleBtn.addEventListener("click", () => {
          customExpanded = !customExpanded;
          renderFolderList();
        });
        listEl.appendChild(toggleBtn);

        if (customExpanded) {
          const totalPages = Math.max(1, Math.ceil(customFolders.length / PAGE_SIZE));
          if (customPage > totalPages) customPage = totalPages;
          const start = (customPage - 1) * PAGE_SIZE;
          const pageItems = customFolders.slice(start, start + PAGE_SIZE);

          const wrap = document.createElement("div");
          wrap.className = "mt-1 space-y-1 pl-1";
          pageItems.forEach((f) => wrap.appendChild(createFolderRow(f)));
          listEl.appendChild(wrap);

          if (totalPages > 1) {
            const pager = document.createElement("div");
            pager.className = "flex items-center justify-between pt-2 px-1 text-xs text-on-surface-variant";
            const prevBtn = document.createElement("button");
            prevBtn.type = "button";
            prevBtn.className = "md3-button md3-button-tonal h-7 px-3 text-xs";
            prevBtn.textContent = "上一页";
            prevBtn.disabled = customPage <= 1;
            prevBtn.addEventListener("click", () => {
              if (customPage > 1) {
                customPage -= 1;
                renderFolderList();
              }
            });

            const pageInfo = document.createElement("span");
            pageInfo.textContent = `${customPage} / ${totalPages}`;

            const nextBtn = document.createElement("button");
            nextBtn.type = "button";
            nextBtn.className = "md3-button md3-button-tonal h-7 px-3 text-xs";
            nextBtn.textContent = "下一页";
            nextBtn.disabled = customPage >= totalPages;
            nextBtn.addEventListener("click", () => {
              if (customPage < totalPages) {
                customPage += 1;
                renderFolderList();
              }
            });

            pager.appendChild(prevBtn);
            pager.appendChild(pageInfo);
            pager.appendChild(nextBtn);
            listEl.appendChild(pager);
          }
        }
      }
    }

    function closeModal() {
      modal.classList.add("hidden");
    }

    closeBtns.forEach((btn) => btn.addEventListener("click", closeModal));
    modal.addEventListener("click", (e) => {
      if (e.target === modal) closeModal();
    });

    if (createForm && newTitleInput) {
      createForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        const title = newTitleInput.value.trim();
        if (!title) return;
        const submitBtn = createForm.querySelector("button[type='submit']");
        if (submitBtn) submitBtn.disabled = true;
        try {
          const res = await postJson("/api/account/fav/create", { title });
          if (res.folder && res.folder.id) {
            const nf = { id: res.folder.id, title: res.folder.title || title, media_count: 0 };
            allFolders.push(nf);
            selectedIds.add(String(nf.id));
            customExpanded = true;
            customPage = Math.max(1, Math.ceil((allFolders.length - 1) / PAGE_SIZE));
            renderFolderList();
            newTitleInput.value = "";
          }
        } catch (err) {
          if (statusEl) {
            statusEl.textContent = err.message;
            statusEl.className = "text-xs text-error";
          }
        } finally {
          if (submitBtn) submitBtn.disabled = false;
        }
      });
    }

    favBtn.addEventListener("click", async () => {
      const vid = favBtn.dataset.vid;
      modal.classList.remove("hidden");
      listEl.innerHTML =
        '<p class="text-sm text-on-surface-variant py-4 text-center">加载收藏夹中...</p>';
      if (statusEl) statusEl.textContent = "";
      saveBtn.disabled = true;
      try {
        const r = await fetch(
          `/api/account/fav/folders?vid=${encodeURIComponent(vid)}`
        );
        const data = await r.json();
        if (!r.ok || !data.ok) {
          throw new Error(data.message || `HTTP ${r.status}`);
        }
        allFolders = data.folders || [];
        initialChecked = new Set();
        selectedIds = new Set();
        allFolders.forEach((f) => {
          if (Number(f.fav_state) === 1) {
            const fid = String(f.id);
            initialChecked.add(fid);
            selectedIds.add(fid);
          }
        });
        customExpanded = false;
        customPage = 1;
        renderFolderList();
        saveBtn.disabled = false;
      } catch (err) {
        listEl.innerHTML = `<p class="text-sm text-error py-4 text-center">${err.message}</p>`;
      }
    });

    saveBtn.addEventListener("click", async () => {
      const vid = favBtn.dataset.vid;
      const addIds = [];
      const delIds = [];
      selectedIds.forEach((fid) => {
        if (!initialChecked.has(fid)) addIds.push(Number(fid));
      });
      initialChecked.forEach((fid) => {
        if (!selectedIds.has(fid)) delIds.push(Number(fid));
      });
      if (!addIds.length && !delIds.length) {
        closeModal();
        return;
      }
      saveBtn.disabled = true;
      try {
        await postJson("/api/account/fav/deal", {
          vid,
          add_ids: addIds,
          del_ids: delIds,
        });
        if (statusEl) {
          statusEl.textContent = "已保存收藏状态";
          statusEl.className = "text-xs text-primary";
        }
        setTimeout(closeModal, 500);
      } catch (err) {
        if (statusEl) {
          statusEl.textContent = err.message;
          statusEl.className = "text-xs text-error";
        }
      } finally {
        saveBtn.disabled = false;
      }
    });
  }

  function setupCommentInteractions() {
    document.addEventListener("submit", async (e) => {
      const form = e.target.closest("#comment-add-form");
      if (!form) return;
      e.preventDefault();
      const input = form.querySelector("textarea[name='message']");
      const btn = form.querySelector("button[type='submit']");
      const status = form.querySelector(".comment-form-status");
      const msg = (input?.value || "").trim();
      if (!msg) return;
      if (btn) btn.disabled = true;
      if (status) status.textContent = "发送中...";
      try {
        await postJson("/api/account/comment/add", {
          vid: form.dataset.vid,
          type: Number(form.dataset.commentType || 1),
          message: msg,
        });
        if (input) input.value = "";
        if (status) {
          status.textContent = "评论成功！刷新页面或切换排序可见";
          status.className = "comment-form-status text-xs text-primary";
        }
      } catch (err) {
        if (status) {
          status.textContent = err.message;
          status.className = "comment-form-status text-xs text-error";
        }
      } finally {
        if (btn) btn.disabled = false;
      }
    });

    document.addEventListener("click", async (e) => {
      const likeBtn = e.target.closest(".comment-like-btn");
      if (likeBtn) {
        e.preventDefault();
        const liked = likeBtn.dataset.liked === "1";
        const nextAction = liked ? 0 : 1;
        likeBtn.disabled = true;
        try {
          await postJson("/api/account/comment/like", {
            vid: likeBtn.dataset.vid,
            rpid: Number(likeBtn.dataset.rpid),
            action: nextAction,
            type: Number(likeBtn.dataset.commentType || 1),
          });
          likeBtn.dataset.liked = nextAction ? "1" : "0";
          const countEl = likeBtn.querySelector(".like-count");
          if (countEl) {
            const cur = Number(countEl.textContent.replace(/,/g, "")) || 0;
            countEl.textContent = String(Math.max(0, cur + (nextAction ? 1 : -1)));
          }
          likeBtn.classList.toggle("text-primary", Boolean(nextAction));
        } catch (err) {
          alert(err.message);
        } finally {
          likeBtn.disabled = false;
        }
        return;
      }

      const replyBtn = e.target.closest(".comment-reply-btn");
      if (replyBtn) {
        e.preventDefault();
        const parentEl = replyBtn.closest("[data-rpid]");
        if (!parentEl) return;
        const existing = parentEl.querySelector(".inline-reply-box");
        if (existing) {
          existing.remove();
          return;
        }
        const box = document.createElement("form");
        box.className = "inline-reply-box mt-2 flex flex-col gap-2";
        const ta = document.createElement("textarea");
        ta.rows = 2;
        ta.placeholder = `回复 @${replyBtn.dataset.uname || ""}：`;
        ta.className =
          "w-full rounded-xl bg-surface-container px-3 py-2 text-sm text-on-surface focus:outline-none focus:ring-2 focus:ring-primary";
        const row = document.createElement("div");
        row.className = "flex items-center justify-between gap-2";
        const st = document.createElement("span");
        st.className = "text-xs text-on-surface-variant";
        const send = document.createElement("button");
        send.type = "submit";
        send.className = "md3-button md3-button-filled text-xs h-8 px-4";
        send.textContent = "发送回复";
        row.appendChild(st);
        row.appendChild(send);
        box.appendChild(ta);
        box.appendChild(row);
        replyBtn.parentElement.after(box);
        ta.focus();

        box.addEventListener("submit", async (ev) => {
          ev.preventDefault();
          const text = ta.value.trim();
          if (!text) return;
          send.disabled = true;
          st.textContent = "发送中...";
          try {
            await postJson("/api/account/comment/add", {
              vid: replyBtn.dataset.vid,
              type: Number(replyBtn.dataset.commentType || 1),
              root: Number(replyBtn.dataset.root),
              parent: Number(replyBtn.dataset.parent),
              message: text,
            });
            st.textContent = "回复成功";
            st.className = "text-xs text-primary";
            setTimeout(() => box.remove(), 700);
          } catch (err) {
            st.textContent = err.message;
            st.className = "text-xs text-error";
            send.disabled = false;
          }
        });
      }
    });
  }

  function setupMessagePage() {
    document.addEventListener("click", (e) => {
      const btn = e.target.closest(".msg-reply-toggle");
      if (!btn) return;
      const card = btn.closest(".msg-item-card");
      const form = card?.querySelector(".msg-reply-form");
      if (form) {
        form.classList.toggle("hidden");
        const ta = form.querySelector("textarea");
        if (ta && !form.classList.contains("hidden")) ta.focus();
      }
    });

    document.addEventListener("submit", async (e) => {
      const replyForm = e.target.closest(".msg-reply-form");
      if (replyForm) {
        e.preventDefault();
        const ta = replyForm.querySelector("textarea");
        const btn = replyForm.querySelector("button[type='submit']");
        const st = replyForm.querySelector(".msg-reply-status");
        const text = (ta?.value || "").trim();
        if (!text) return;
        if (btn) btn.disabled = true;
        if (st) st.textContent = "发送中...";
        try {
          await postJson("/api/account/messages/reply", {
            oid: Number(replyForm.dataset.oid),
            type: Number(replyForm.dataset.type || 1),
            root: Number(replyForm.dataset.root || 0),
            parent: Number(replyForm.dataset.parent || 0),
            message: text,
          });
          if (ta) ta.value = "";
          if (st) {
            st.textContent = "回复成功";
            st.className = "msg-reply-status text-xs text-primary";
          }
        } catch (err) {
          if (st) {
            st.textContent = err.message;
            st.className = "msg-reply-status text-xs text-error";
          }
        } finally {
          if (btn) btn.disabled = false;
        }
        return;
      }

      const dmForm = e.target.closest("#dm-send-form");
      if (dmForm) {
        e.preventDefault();
        const ta = dmForm.querySelector("textarea[name='content']");
        const btn = dmForm.querySelector("button[type='submit']");
        const st = dmForm.querySelector("#dm-send-status");
        const content = (ta?.value || "").trim();
        if (!content) return;
        if (btn) btn.disabled = true;
        if (st) st.textContent = "发送中...";
        try {
          await postJson("/api/account/dm/send", {
            receiver_id: Number(dmForm.dataset.receiverId),
            content,
          });
          const list = document.getElementById("dm-messages-list");
          if (list) {
            const wrap = document.createElement("div");
            wrap.className = "flex justify-end";
            const bubble = document.createElement("div");
            bubble.className =
              "max-w-[75%] rounded-2xl px-4 py-2.5 text-sm bg-primary text-on-primary whitespace-pre-wrap break-words";
            bubble.textContent = content;
            wrap.appendChild(bubble);
            list.appendChild(wrap);
            list.scrollTop = list.scrollHeight;
          }
          if (ta) ta.value = "";
          if (st) st.textContent = "";
        } catch (err) {
          if (st) {
            st.textContent = err.message;
            st.className = "text-xs text-error";
          }
        } finally {
          if (btn) btn.disabled = false;
        }
      }
    });

    const dmList = document.getElementById("dm-messages-list");
    if (dmList) {
      dmList.scrollTop = dmList.scrollHeight;
    }
  }

  function setupBewlyShell() {
    const dockActionBtn = document.getElementById("bewly-dock-action");
    if (dockActionBtn) {
      const isHome = dockActionBtn.dataset.isHome === "1";
      const iconEl = dockActionBtn.querySelector("i");

      let lastAtTop = null;
      let scrollRaf = 0;
      function syncDockActionIcon() {
        scrollRaf = 0;
        if (!iconEl) return;
        const atTop = window.scrollY < 140;
        if (lastAtTop === atTop) return;
        lastAtTop = atTop;
        if (isHome && atTop) {
          iconEl.className = "icon ion-ios-refresh text-xl";
          dockActionBtn.title = "换一换";
        } else {
          iconEl.className = "icon ion-ios-arrow-up text-xl";
          dockActionBtn.title = "回到顶部";
        }
      }

      window.addEventListener(
        "scroll",
        () => {
          if (!scrollRaf) scrollRaf = requestAnimationFrame(syncDockActionIcon);
        },
        { passive: true }
      );
      syncDockActionIcon();

      const undoBtn = document.getElementById("bewly-dock-undo");
      let activeFeedOperation = null;
      let pendingFeedRequest = null;

      async function updateFeed(action, button) {
        if (activeFeedOperation) return;
        activeFeedOperation = action;
        button.disabled = true;
        if (action === "refresh" && iconEl) iconEl.classList.add("bewly-spin");
        try {
          if (pendingFeedRequest?.action !== action) {
            const bytes = crypto.getRandomValues(new Uint8Array(16));
            const operationId = Array.from(bytes, (value) => value.toString(16).padStart(2, "0")).join("");
            pendingFeedRequest = {
              action,
              revision: Number(dockActionBtn.dataset.feedRevision),
              operation_id: operationId,
            };
          }
          await postJson("/api/recsys/home-feed", pendingFeedRequest);
          window.location.replace("/?tab=rcmd");
        } catch (error) {
          button.title = error.message;
          button.disabled = false;
          activeFeedOperation = null;
          if (iconEl) iconEl.classList.remove("bewly-spin");
        }
      }

      dockActionBtn.addEventListener("click", () => {
        if (isHome && window.scrollY < 140) {
          updateFeed("refresh", dockActionBtn);
        } else {
          window.scrollTo({ top: 0, behavior: "smooth" });
        }
      });
      undoBtn?.addEventListener("click", () => updateFeed("restore", undoBtn));
      if (isHome) {
        window.addEventListener("pageshow", (event) => {
          if (event.persisted) window.location.reload();
        });
      }
    }

    function closeDrawer(backdrop) {
      if (!backdrop) return;
      const iframe = backdrop.querySelector("iframe");
      if (iframe) {
        iframe.src = "about:blank";
        iframe.remove();
      }
      backdrop.remove();
    }

    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        const existing = document.getElementById("bewly-video-drawer");
        if (existing) closeDrawer(existing);
      }
    });

    document.addEventListener("click", (e) => {
      if (e.ctrlKey || e.metaKey) return;
      const trigger = e.target.closest(".bewly-drawer-trigger");
      if (!trigger) return;
      e.preventDefault();
      e.stopPropagation();
      const url = trigger.dataset.drawerUrl;
      if (!url) return;
      const title = trigger.dataset.drawerTitle || "抽屉播放";

      const existing = document.getElementById("bewly-video-drawer");
      if (existing) closeDrawer(existing);

      const backdrop = document.createElement("div");
      backdrop.id = "bewly-video-drawer";
      backdrop.className = "bewly-drawer-backdrop";
      backdrop.innerHTML =
        '<div class="bewly-drawer-panel">' +
        '<div class="flex items-center justify-between px-4 py-2.5 border-b border-outline-variant/20">' +
        `<span class="text-sm font-bold text-on-surface">${title}</span>` +
        '<div class="flex items-center gap-2">' +
        `<a href="${url.replace("?drawer=1", "")}" class="md3-button md3-button-tonal h-8 px-3 text-xs">新页面打开</a>` +
        '<button type="button" class="bewly-drawer-close md3-icon-btn w-8 h-8 rounded-full flex items-center justify-center"><i class="icon ion-ios-close text-2xl"></i></button>' +
        "</div></div>" +
        `<iframe src="${url}" class="w-full grow border-0" allow="autoplay; fullscreen"></iframe>` +
        "</div>";

      backdrop.addEventListener("click", (ev) => {
        if (ev.target === backdrop || ev.target.closest(".bewly-drawer-close")) {
          closeDrawer(backdrop);
        }
      });
      document.body.appendChild(backdrop);
    });
  }

  function setupDanmakuPrefButton() {
    const btn = document.getElementById("pref_danmaku_default");
    if (!btn) return;
    function sync() {
      const on = localStorage.getItem("miku_danmaku_default") === "1";
      btn.textContent = on ? "默认开启" : "默认关闭";
    }
    sync();
    btn.addEventListener("click", () => {
      const next = localStorage.getItem("miku_danmaku_default") === "1" ? "0" : "1";
      localStorage.setItem("miku_danmaku_default", next);
      sync();
    });
  }

  function setupRecommendations() {
    document.querySelectorAll("[data-reco-level]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const level = btn.dataset.recoLevel;
        if (!level) return;
        btn.disabled = true;
        try {
          await postJson("/api/recsys/pref", { intervention_level: level });
          window.location.href = "/?tab=rcmd";
        } catch (err) {
          btn.disabled = false;
        }
      });
    });

    document.querySelectorAll("[data-reco-focus]").forEach((button) => {
      button.addEventListener("click", async () => {
        const enabled = button.getAttribute("aria-pressed") !== "true";
        const status = document.getElementById("reco-focus-status");
        button.disabled = true;
        try {
          await postJson("/api/recsys/pref", { topic_focus: enabled ? "personal" : "" });
          button.setAttribute("aria-pressed", String(enabled));
          button.classList.toggle("md3-button-filled", enabled);
          button.classList.toggle("md3-button-tonal", !enabled);
          if (status) status.textContent = enabled ? "已开启" : "已关闭";
        } catch {
          if (status) status.textContent = "保存失败，请重试";
        } finally {
          button.disabled = false;
        }
      });
    });

    function showUndoToast(label, fbId, cardEl) {
      const prev = document.getElementById("bewly-reco-toast");
      if (prev) prev.remove();
      const toast = document.createElement("div");
      toast.id = "bewly-reco-toast";
      toast.className = "bewly-reco-toast";
      const txt = document.createElement("span");
      txt.textContent = label;
      toast.appendChild(txt);
      if (fbId) {
        const undoBtn = document.createElement("button");
        undoBtn.type = "button";
        undoBtn.className = "bewly-reco-toast-undo";
        undoBtn.textContent = "撤销";
        undoBtn.addEventListener("click", async () => {
          try {
            await postJson("/api/recsys/feedback", { action: "undo", id: fbId });
            if (cardEl) window.location.reload();
          } catch {}
          toast.remove();
        });
        toast.appendChild(undoBtn);
      }
      document.body.appendChild(toast);
      setTimeout(() => {
        if (toast.isConnected) toast.remove();
      }, 4200);
    }

    function closeAllMenus(except) {
      document.querySelectorAll(".bewly-card-fb-menu").forEach((m) => {
        if (m !== except) {
          m.classList.add("hidden");
          m.classList.remove("fb-menu-up");
          m.closest(".bewly-card")?.classList.remove("fb-menu-open");
        }
      });
    }

    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") closeAllMenus();
    });

    document.addEventListener("click", async (e) => {
      const fbBtn = e.target.closest(".bewly-card-fb-btn");
      if (fbBtn) {
        e.preventDefault();
        e.stopPropagation();
        const menu = fbBtn.parentElement?.querySelector(".bewly-card-fb-menu");
        if (!menu) return;
        const willOpen = menu.classList.contains("hidden");
        closeAllMenus(menu);
        menu.classList.toggle("hidden", !willOpen);
        const card = fbBtn.closest(".bewly-card");
        menu.classList.remove("fb-menu-up");
        if (willOpen) {
          card?.classList.add("fb-menu-open");
          const btnRect = fbBtn.getBoundingClientRect();
          const menuH = menu.offsetHeight || 120;
          if (window.innerHeight - btnRect.bottom < menuH + 16 && btnRect.top > menuH + 16) {
            menu.classList.add("fb-menu-up");
          }
        } else {
          card?.classList.remove("fb-menu-open");
        }
        return;
      }

      const fbItem = e.target.closest(".bewly-card-fb-item");
      if (fbItem) {
        e.preventDefault();
        e.stopPropagation();
        const menu = fbItem.closest(".bewly-card-fb-menu");
        const card = fbItem.closest(".bewly-card");
        if (!menu) return;
        const action = fbItem.dataset.fbAction;
        let payload = null;
        let toastMsg = "已减少此类推荐";
        if (action === "watched") {
          payload = {
            action: "watched",
            target_type: "video",
            target_key: menu.dataset.bvid,
            target_label: menu.dataset.title || menu.dataset.bvid,
            bvid: menu.dataset.bvid,
            event_id: Number(menu.dataset.eventId || 0),
          };
          toastMsg = "已标记为已看完（计入喜好，不再重复推荐）";
        } else if (action === "dislike") {
          payload = {
            action: "dislike",
            target_type: "video",
            target_key: menu.dataset.bvid,
            target_label: menu.dataset.title || menu.dataset.bvid,
            bvid: menu.dataset.bvid,
            event_id: Number(menu.dataset.eventId || 0),
          };
          toastMsg = "已隐藏该视频";
        } else if (action === "reduce") {
          payload = {
            action: "reduce",
            target_type: "tname",
            target_key: menu.dataset.tname,
            target_label: menu.dataset.tname,
            bvid: menu.dataset.bvid,
            event_id: Number(menu.dataset.eventId || 0),
          };
          toastMsg = `已减少「${menu.dataset.tname}」推荐`;
        } else if (action === "block") {
          payload = {
            action: "block",
            target_type: "author",
            target_key: menu.dataset.authorId,
            target_label: menu.dataset.author || menu.dataset.authorId,
            bvid: menu.dataset.bvid,
            event_id: Number(menu.dataset.eventId || 0),
          };
          toastMsg = `已屏蔽 UP 主「${menu.dataset.author || menu.dataset.authorId}」`;
        }
        closeAllMenus();
        if (!payload || !payload.target_key) return;
        try {
          const res = await postJson("/api/recsys/feedback", payload);
          const hiddenCards = action === "block"
            ? Array.from(document.querySelectorAll(".bewly-card-fb-menu"))
              .filter((item) => item.dataset.authorId === menu.dataset.authorId)
              .map((item) => item.closest(".bewly-card"))
            : [card];
          hiddenCards.filter(Boolean).forEach((item) => {
            item.style.transition = "opacity 0.2s ease";
            item.style.opacity = "0";
            setTimeout(() => {
              item.style.display = "none";
            }, 200);
          });
          showUndoToast(toastMsg, res.id, card);
        } catch {}
        return;
      }

      if (!e.target.closest(".bewly-card-fb-wrap")) {
        closeAllMenus();
      }
    });

    setupVisibleImpressionTracker();
  }

  function setupVisibleImpressionTracker() {
    const cards = document.querySelectorAll("[data-reco-event-id]");
    if (!cards.length || typeof IntersectionObserver === "undefined") return;

    const sentIds = new Set();
    const queuedIds = new Set();
    const visibleCards = new Map();
    const timers = new Map();
    let sending = false;

    async function flushVisible(leaving = false) {
      if (!queuedIds.size || sending) return;
      const batch = Array.from(queuedIds).slice(0, 64);
      const body = JSON.stringify({ event_ids: batch, csrf_token: getCsrfToken() });
      if (leaving && navigator.sendBeacon &&
          navigator.sendBeacon("/api/recsys/impressions/visible", new Blob([body], { type: "application/json" }))) return;

      sending = true;
      try {
        const response = await fetch("/api/recsys/impressions/visible", {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-CSRF-Token": getCsrfToken() },
          body,
          keepalive: true,
        });
        if (response.ok) {
          batch.forEach((id) => {
            queuedIds.delete(id);
            sentIds.add(id);
          });
        }
      } catch {
      } finally {
        sending = false;
      }
    }

    function startTimer(id) {
      if (document.hidden || sentIds.has(id) || queuedIds.has(id) || timers.has(id)) return;
      timers.set(id, setTimeout(() => {
        timers.delete(id);
        if (!document.hidden && visibleCards.has(id)) queuedIds.add(id);
      }, 800));
    }

    const observer = new IntersectionObserver((entries) => {
      entries.forEach((entry) => {
        const id = Number(entry.target.dataset.recoEventId || 0);
        if (!id || sentIds.has(id)) return;
        if (entry.isIntersecting && entry.intersectionRatio >= 0.5) {
          visibleCards.set(id, entry.target);
          startTimer(id);
        } else {
          visibleCards.delete(id);
          clearTimeout(timers.get(id));
          timers.delete(id);
        }
      });
    }, { threshold: 0.5 });

    cards.forEach((card) => observer.observe(card));
    setInterval(() => flushVisible(), 2000);
    window.addEventListener("pagehide", () => flushVisible(true));
    document.addEventListener("visibilitychange", () => {
      if (document.hidden) {
        timers.forEach((timer) => clearTimeout(timer));
        timers.clear();
        flushVisible(true);
      } else {
        visibleCards.forEach((_, id) => startTimer(id));
      }
    });
  }

  function setupImageLightbox() {
    function closeLightbox() {
      const box = document.getElementById("miku-img-lightbox");
      if (!box) return;
      const img = box.querySelector("img");
      if (img) img.removeAttribute("src");
      box.remove();
    }

    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") closeLightbox();
    });

    document.addEventListener("click", (e) => {
      const link = e.target.closest("a.miku-comment-pic-link");
      if (!link) return;
      if (e.ctrlKey || e.metaKey || e.shiftKey) return;
      e.preventDefault();
      e.stopPropagation();

      const src = link.dataset.fullSrc || link.getAttribute("href");
      if (!src) return;

      closeLightbox();
      const box = document.createElement("div");
      box.id = "miku-img-lightbox";
      box.className = "miku-img-lightbox";

      const closeBtn = document.createElement("button");
      closeBtn.type = "button";
      closeBtn.className = "miku-img-lightbox-close";
      closeBtn.setAttribute("aria-label", "关闭图片");
      closeBtn.innerHTML = '<i class="icon ion-ios-close"></i>';
      closeBtn.addEventListener("click", (ev) => {
        ev.stopPropagation();
        closeLightbox();
      });

      const img = document.createElement("img");
      img.className = "miku-img-lightbox-img";
      img.src = src;
      img.alt = "评论图片预览";
      img.addEventListener("click", (ev) => {
        ev.stopPropagation();
        closeLightbox();
      });

      box.addEventListener("click", closeLightbox);
      box.appendChild(closeBtn);
      box.appendChild(img);
      document.body.appendChild(box);
    });
  }

  function setupLangFallback() {
    const btn = document.getElementById("lang_btn");
    const menu = document.getElementById("lang_menu");
    if (!btn || !menu) return;
    if (typeof HTMLElement !== "undefined" && "popover" in HTMLElement.prototype) return;
    btn.addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      menu.classList.toggle("miku-popover-open");
    });
    document.addEventListener("click", (e) => {
      if (!btn.contains(e.target) && !menu.contains(e.target)) {
        menu.classList.remove("miku-popover-open");
      }
    });
  }

  function setupLocalExtras() {
    document.addEventListener("click", async (e) => {
      const expBtn = e.target.closest(".comment-expand-btn");
      if (expBtn) {
        e.preventDefault();
        const body = expBtn.previousElementSibling;
        if (body && body.classList.contains("comment-body")) {
          const clamped = body.classList.toggle("line-clamp-5");
          expBtn.textContent = clamped ? "展开全文" : "收起";
        }
        return;
      }

      const delHistBtn = e.target.closest(".history-del-btn");
      if (delHistBtn) {
        e.preventDefault();
        e.stopPropagation();
        const bvid = delHistBtn.dataset.bvid || "";
        if (!bvid) return;
        delHistBtn.disabled = true;
        try {
          await postJson("/api/recsys/history/delete", { bvid });
          const card = delHistBtn.closest(".bewly-card");
          if (card) card.remove();
        } catch (err) {
          delHistBtn.disabled = false;
        }
        return;
      }

      const folBtn = e.target.closest("#local-follow-btn");
      if (folBtn) {
        e.preventDefault();
        const cur = folBtn.dataset.following === "1";
        const next = !cur;
        folBtn.disabled = true;
        try {
          const res = await postJson("/api/local/follow", {
            mid: Number(folBtn.dataset.mid || 0),
            uname: folBtn.dataset.uname || "",
            face: folBtn.dataset.face || "",
            sign: folBtn.dataset.sign || "",
            follow: next,
          });
          const active = Boolean(res && res.following);
          folBtn.dataset.following = active ? "1" : "0";
          folBtn.classList.toggle("bg-primary", active);
          folBtn.classList.toggle("text-on-primary", active);
          folBtn.classList.toggle("bg-surface-container", !active);
          folBtn.classList.toggle("text-on-surface", !active);
          const icon = folBtn.querySelector("i");
          const span = folBtn.querySelector("span");
          if (icon) icon.className = `icon ${active ? "ion-ios-checkmark-circle" : "ion-ios-add-circle-outline"}`;
          if (span) span.textContent = active ? "已关注（本地）" : "关注 UP 主";
        } catch (err) {
          alert(err.message);
        } finally {
          folBtn.disabled = false;
        }
      }
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    setupDanmakuPrefButton();
    setupBewlyShell();
    setupLangFallback();
    setupRecommendations();
    setupImageLightbox();
    updateUnreadBadges();
    setupFavModal();
    setupCommentInteractions();
    setupMessagePage();
    setupLocalExtras();
  });
})();
