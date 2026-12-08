(function () {
  function waitNC(cb) {
    if (window.NotifyCenter) return cb(window.NotifyCenter);
    var n = 0;
    var t = setInterval(function () {
      n++;
      if (window.NotifyCenter) { clearInterval(t); cb(window.NotifyCenter); }
      else if (n > 60) clearInterval(t);
    }, 100);
  }

  waitNC(function (nc) {
    nc.setTheme('youtube');
    nc.ensureStyles();
    var subCache = {};
    var resolvedChannels = {};

    function refreshCache() {
      return nc.listSubs('youtube').then(function (items) {
        subCache = {};
        items.forEach(function (s) { subCache[s.id] = s; });
        syncAllButtons();
      }).catch(function () {});
    }

    function applyBtnState(btn, subId) {
      var active = !!subCache[subId];
      btn.classList.toggle('subscribed', active);
      var iconName = active ? 'notifications_active' : 'notifications';
      var label = active ? '已开推送' : '定时推送';
      btn.innerHTML =
        '<i style="font-family:\'Material Symbols Outlined\';font-style:normal;font-size:18px;line-height:1;font-variation-settings:\'FILL\' ' +
        (active ? 1 : 0) + ';">' + iconName + '</i><span>' + label + '</span>';
    }

    function syncAllButtons() {
      document.querySelectorAll('[data-nc-yt-id]').forEach(function (btn) {
        applyBtnState(btn, btn.getAttribute('data-nc-yt-id'));
      });
    }

    function bindToggle(btn, subId, buildPayload) {
      btn.setAttribute('data-nc-yt-id', subId);
      applyBtnState(btn, subId);
      btn.onclick = function (e) {
        e.preventDefault();
        e.stopPropagation();
        btn.disabled = true;
        if (subCache[subId]) {
          nc.removeSub(subId).then(function () {
            delete subCache[subId];
            applyBtnState(btn, subId);
            nc.toast('已取消定时推送', true);
          }).catch(function (err) {
            nc.toast('取消失败: ' + err.message, false);
          }).finally(function () { btn.disabled = false; });
        } else {
          var payload = buildPayload();
          nc.addSub(payload).then(function () {
            subCache[subId] = payload;
            applyBtnState(btn, subId);
            nc.toast('已开启定时推送: ' + (payload.title || subId), true);
          }).catch(function (err) {
            nc.toast('订阅失败: ' + err.message, false);
          }).finally(function () { btn.disabled = false; });
        }
      };
    }

    function ensureTopbarBtn() {
      if (document.getElementById('nc-yt-mgr-btn')) return;
      var topNav = document.querySelector('nav#top-content, nav.top');
      if (!topNav) return;

      var peerBtn = topNav.querySelector('button, a.button');
      var btn = document.createElement('button');
      btn.type = 'button';
      btn.id = 'nc-yt-mgr-btn';
      btn.title = '定时推送管理';
      btn.setAttribute('aria-label', '定时推送管理');
      if (peerBtn && peerBtn.className) {
        btn.className = peerBtn.className;
      } else {
        btn.className = 'circle transparent';
      }
      var peerW = peerBtn ? getComputedStyle(peerBtn).width : '40px';
      var peerH = peerBtn ? getComputedStyle(peerBtn).height : '40px';
      var size = (parseFloat(peerH) >= 32 && parseFloat(peerH) <= 56) ? peerH : '40px';
      btn.style.cssText = 'width:' + size + ';height:' + size + ';min-width:' + size + ';min-height:' + size + ';padding:0;border:none;border-radius:50%;display:inline-flex;align-items:center;justify-content:center;flex-shrink:0;cursor:pointer;';
      btn.innerHTML = '<i style="font-family:\'Material Symbols Outlined\';font-style:normal;font-size:22px;line-height:1;">notifications</i>';
      btn.onclick = function () { nc.openManager('youtube', this); };

      // 插入到顶栏最右侧按钮之前，与其他圆形按钮自然并排
      var rightBtns = topNav.querySelectorAll(':scope > a, :scope > button, :scope > div');
      var inserted = false;
      for (var i = rightBtns.length - 1; i >= 0; i--) {
        var el = rightBtns[i];
        if (el.tagName === 'A' || el.tagName === 'BUTTON') {
          topNav.insertBefore(btn, el);
          inserted = true;
          break;
        }
      }
      if (!inserted) topNav.appendChild(btn);
    }

    function mountChannelButton(cid, chTitle) {
      if (document.getElementById('nc-yt-channel-btn')) return;
      var main = document.querySelector('main#main-content') || document.body;

      // 1. 优先找原生订阅按钮并排插入
      var nativeSubBtn = null;
      var btns = main.querySelectorAll('button');
      for (var i = 0; i < btns.length; i++) {
        var txt = (btns[i].textContent || '').trim();
        if (/^(订阅|已订阅|Subscribe|Subscribed)$/i.test(txt)) {
          nativeSubBtn = btns[i];
          break;
        }
      }

      var subId = 'yt:channel:' + cid;
      var btn = document.createElement('button');
      btn.type = 'button';
      btn.id = 'nc-yt-channel-btn';
      btn.className = nc.themeClass() + ' nc-inline-btn';
      bindToggle(btn, subId, function () {
        var heading = main.querySelector('h1, h2, h3, h4, h5');
        var name = chTitle || (heading ? heading.textContent : '') || document.title || cid;
        return {
          platform: 'youtube',
          mode: 'channel',
          channel_id: cid,
          title: name.replace(/\s*[-–|]\s*(YouTube|Materialious).*$/i, '').trim(),
          url: location.origin + '/channel/' + cid
        };
      });

      if (nativeSubBtn && nativeSubBtn.parentElement) {
        var cs = getComputedStyle(nativeSubBtn);
        btn.style.height = cs.height;
        btn.style.minHeight = cs.minHeight;
        btn.style.padding = cs.paddingTop + ' ' + cs.paddingRight + ' ' + cs.paddingBottom + ' ' + cs.paddingLeft;
        btn.style.fontSize = cs.fontSize;
        btn.style.fontWeight = cs.fontWeight;
        btn.style.lineHeight = cs.lineHeight;
        btn.style.borderRadius = cs.borderRadius || '9999px';
        btn.style.margin = '0';
        var parent = nativeSubBtn.parentElement;
        parent.style.display = parent.style.display || 'flex';
        parent.style.flexWrap = 'wrap';
        parent.style.alignItems = 'center';
        parent.style.gap = '8px';
        nativeSubBtn.insertAdjacentElement('afterend', btn);
        return;
      }

      // 2. 兜底找频道页主标题（Materialious 常用 h4/h5/h3/h2/h1）
      var headingEl = main.querySelector('h4, h5, h3, h2, h1');
      if (headingEl) {
        var wrap = document.createElement('div');
        wrap.className = nc.themeClass();
        wrap.style.cssText = 'margin:8px 0 4px;display:flex;flex-wrap:wrap;gap:8px;align-items:center;';
        wrap.appendChild(btn);
        headingEl.insertAdjacentElement('afterend', wrap);
      }
    }

    function scanPage() {
      ensureTopbarBtn();
      var p = location.pathname;
      var qs = new URLSearchParams(location.search);

      // 1. 博主主页 /channel/<id or @handle>
      var cm = p.match(/^\/channel\/([^/?#]+)/);
      if (cm) {
        var slug = decodeURIComponent(cm[1]);
        if (/^UC[\w-]+$/.test(slug)) {
          mountChannelButton(slug, '');
        } else if (resolvedChannels[slug]) {
          var rc = resolvedChannels[slug];
          if (rc.id) mountChannelButton(rc.id, rc.name);
        } else {
          resolvedChannels[slug] = { loading: true };
          fetch('/api/v1/channels/' + encodeURIComponent(slug), { credentials: 'same-origin' })
            .then(function (r) { return r.ok ? r.json() : null; })
            .then(function (d) {
              if (d && d.authorId) {
                resolvedChannels[slug] = { id: d.authorId, name: d.author || '' };
                mountChannelButton(d.authorId, d.author || '');
              }
            }).catch(function () {});
        }
      }

      // 2. 播放列表页 /playlist?list=...
      if (p === '/playlist' && qs.get('list')) {
        var pid = qs.get('list');
        var pSubId = 'yt:playlist:' + pid;
        var main = document.querySelector('main#main-content') || document.body;
        var ph = main.querySelector('h4, h5, h3, h2, h1');
        if (ph && !document.getElementById('nc-yt-playlist-btn')) {
          var pwrap = document.createElement('div');
          pwrap.className = nc.themeClass();
          pwrap.style.cssText = 'margin:8px 0 4px;display:flex;flex-wrap:wrap;gap:8px;align-items:center;';
          var pbtn = document.createElement('button');
          pbtn.type = 'button';
          pbtn.id = 'nc-yt-playlist-btn';
          pbtn.className = 'nc-inline-btn';
          bindToggle(pbtn, pSubId, function () {
            return {
              platform: 'youtube',
              mode: 'playlist',
              playlist_id: pid,
              title: (ph.textContent || document.title || pid).replace(/\s*[-–|]\s*(YouTube|Materialious).*$/i, '').trim(),
              url: location.origin + '/playlist?list=' + encodeURIComponent(pid)
            };
          });
          pwrap.appendChild(pbtn);
          ph.insertAdjacentElement('afterend', pwrap);
        }
      }

      // 3. 视频页 /watch?v=...：在作者频道链接旁挂载
      if ((p === '/watch' || p.indexOf('/watch/') === 0) && !document.getElementById('nc-yt-watch-btn')) {
        var wMain = document.querySelector('main#main-content') || document.body;
        var links = wMain.querySelectorAll('a[href*="/channel/UC"]');
        for (var i = 0; i < links.length; i++) {
          var a = links[i];
          var am = (a.getAttribute('href') || '').match(/\/channel\/(UC[\w-]+)/);
          if (!am || a.closest('nav') || a.closest('header')) continue;
          var wcid = am[1];
          var wSubId = 'yt:channel:' + wcid;
          var wbtn = document.createElement('button');
          wbtn.type = 'button';
          wbtn.id = 'nc-yt-watch-btn';
          wbtn.className = nc.themeClass() + ' nc-inline-btn';
          wbtn.style.cssText = 'flex-shrink:0;';
          bindToggle(wbtn, wSubId, function () {
            return {
              platform: 'youtube',
              mode: 'channel',
              channel_id: wcid,
              title: (a.textContent || wcid).trim(),
              url: location.origin + '/channel/' + wcid
            };
          });
          var parent = a.parentElement;
          if (parent && getComputedStyle(parent).display === 'flex') {
            parent.style.flexWrap = 'wrap';
            parent.style.gap = '6px';
          } else {
            wbtn.style.marginLeft = '8px';
          }
          a.insertAdjacentElement('afterend', wbtn);
          break;
        }
      }
    }

    refreshCache();
    window.addEventListener('notify-subs-changed', refreshCache);

    var scanTimer = null;
    function scheduleScan() {
      if (scanTimer) clearTimeout(scanTimer);
      scanTimer = setTimeout(scanPage, 250);
    }
    var obs = new MutationObserver(scheduleScan);
    obs.observe(document.body, { childList: true, subtree: true });
    window.addEventListener('popstate', scheduleScan);
    setTimeout(scanPage, 400);
  });
})();
