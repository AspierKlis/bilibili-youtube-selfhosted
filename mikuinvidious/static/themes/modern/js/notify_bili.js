(function () {
  function waitNotifyCenter(cb) {
    if (window.NotifyCenter) return cb(window.NotifyCenter);
    var tries = 0;
    var timer = setInterval(function () {
      tries++;
      if (window.NotifyCenter) {
        clearInterval(timer);
        cb(window.NotifyCenter);
      } else if (tries > 50) {
        clearInterval(timer);
      }
    }, 100);
  }

  function initBiliNotify(nc) {
    nc.setTheme("bili");
    nc.ensureStyles();

    // 1. 放到右侧 Dock 栏（.bewly-dock-inner）中管理所有订阅，与原生 <a> 图标完全一致
    var dockInner = document.querySelector(".bewly-dock-inner");
    if (dockInner && !document.getElementById("bili-notify-dock-btn")) {
      var dockBtn = document.createElement("a");
      dockBtn.href = "javascript:void(0)";
      dockBtn.setAttribute("role", "button");
      dockBtn.id = "bili-notify-dock-btn";
      dockBtn.title = "定时推送管理";
      dockBtn.setAttribute("aria-label", "定时推送管理");
      dockBtn.className = "bewly-dock-item";
      dockBtn.innerHTML = '<i class="icon ion-ios-notifications text-xl"></i>';
      dockBtn.onclick = function (e) {
        e.preventDefault();
        nc.openManager("bili", this);
      };
      dockInner.appendChild(dockBtn);
    }

    // 2. 严格仅在博主内部页面（/space/<mid> 或 /author/<mid>）挂载“定时推送”按钮
    var m = location.pathname.match(/^\/(?:space|author)\/(\d+)/);
    if (!m) {
      var oldV = document.getElementById("bili-notify-video-btn");
      if (oldV) oldV.remove();
      var oldS = document.getElementById("bili-notify-sub-btn");
      if (oldS) oldS.remove();
      return;
    }
    var followBtn = document.getElementById("local-follow-btn");
    var mid = (followBtn && followBtn.getAttribute("data-mid")) || m[1];

    if (!document.getElementById("bili-notify-sub-btn")) {
      var btn = document.createElement("button");
      btn.type = "button";
      btn.id = "bili-notify-sub-btn";
      btn.className = "px-4 py-2 rounded-full bg-surface-container hover:bg-surface-container-high text-on-surface transition-colors text-sm font-medium flex items-center gap-2 cursor-pointer";
      btn.style.border = "none";
      btn.innerHTML = '<i class="icon ion-ios-notifications-outline"></i><span>定时推送</span>';
      btn.onclick = function () { nc.openBiliModal(mid, this); };

      if (followBtn) {
        followBtn.insertAdjacentElement("afterend", btn);
      } else {
        // /author/<mid> 专栏页操作栏
        var spaceBtn = document.querySelector('a[href="/space/' + mid + '"]');
        if (spaceBtn && spaceBtn.parentElement) {
          spaceBtn.parentElement.appendChild(btn);
        }
      }

      function refreshState() {
        nc.listSubs("bili").then(function (items) {
          var hit = items.some(function (s) {
            return String(s.mid || s.uid || "") === String(mid);
          });
          if (hit) {
            btn.className = "px-4 py-2 rounded-full bg-primary text-on-primary transition-colors text-sm font-medium flex items-center gap-2 cursor-pointer";
            btn.innerHTML = '<i class="icon ion-ios-notifications"></i><span>已开推送</span>';
          } else {
            btn.className = "px-4 py-2 rounded-full bg-surface-container hover:bg-surface-container-high text-on-surface transition-colors text-sm font-medium flex items-center gap-2 cursor-pointer";
            btn.innerHTML = '<i class="icon ion-ios-notifications-outline"></i><span>定时推送</span>';
          }
        }).catch(function () {});
      }
      refreshState();
      window.addEventListener("notify-subs-changed", refreshState);
    }
  }

  function boot() {
    waitNotifyCenter(initBiliNotify);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }
})();
