/*!
 * yt-cloud-storage.js — 云端收藏 / 观看历史同步（重写版）
 *
 * 三条硬约束（缺一即复发首屏白屏 / 请求风暴）：
 *   1. 无同步 XHR —— 全部 fetch + AbortController 超时
 *   2. 不劫持 Storage.prototype —— 收藏/历史直接调服务端 API
 *   3. 由 nginx 以 defer 注入，绝不阻塞解析
 *
 * 兼容 nginx sub_filter 与 node 补丁的既有调用签名：
 *   listFavourites() / isFavourite(id) / setFavourite(id, fav)
 *   listHistory(opts) / getHistory(vid) / addHistory(video, progress)
 *   updateHistoryProgress(vid, progress) / deleteHistory(vid) / clearHistory()
 *   flush() / mapHistoryItem(item) / ready
 */
(function () {
  "use strict";

  // 安装 guard：重复注入时只装一次（防双 fetch 包装 / 双定时器）
  if (window.__YT_CLOUD__) return;

  var READ_TIMEOUT = 8000;
  var WRITE_TIMEOUT = 8000;
  var HISTORY_LIMIT = 120;
  var PROGRESS_COALESCE_MS = 5000;

  var favSet = new Set();
  var histMap = new Map();
  var hydrated = false;
  var currentUser = null;
  var lastError = null;

  // ---------------- 页面类型判断 ----------------
  // gate / 登录 / 设置等页面不做同步，避免把登录态请求打空
  function isSyncExemptPage() {
    var p = location.pathname || "/";
    return (
      p.indexOf("/gate") === 0 ||
      p.indexOf("/filters") === 0 ||
      p.indexOf("/account") === 0 ||
      p.indexOf("/favorites") === 0
    );
  }

  // ---------------- 带超时的请求封装 ----------------
  function api(path, options, timeoutMs) {
    var opts = options || {};
    var ms = timeoutMs || READ_TIMEOUT;
    var ctrl = null;
    var timer = null;

    try {
      ctrl = new AbortController();
      timer = setTimeout(function () {
        try { ctrl.abort(); } catch (e) {}
      }, ms);
    } catch (e) {
      ctrl = null;
    }

    var headers = { Accept: "application/json" };
    if (opts.body !== undefined) headers["Content-Type"] = "application/json";

    var init = {
      method: opts.method || "GET",
      credentials: "same-origin",
      cache: "no-store",
      headers: headers
    };
    if (ctrl) init.signal = ctrl.signal;
    if (opts.body !== undefined) init.body = JSON.stringify(opts.body);

    return fetch(path, init).then(
      function (resp) {
        if (timer) { clearTimeout(timer); timer = null; }
        if (resp.status === 401) {
          var e401 = new Error("unauthorized");
          e401.status = 401;
          throw e401;
        }
        if (!resp.ok) {
          var e = new Error("http " + resp.status);
          e.status = resp.status;
          throw e;
        }
        return resp.json().catch(function () { return null; });
      },
      function (err) {
        if (timer) { clearTimeout(timer); timer = null; }
        throw err;
      }
    );
  }

  // ---------------- 写队列：串行 + 去重 ----------------
  // 串行化避免同一 videoId 的 upsert 乱序覆盖
  var writeChain = Promise.resolve();
  function enqueue(task) {
    writeChain = writeChain.then(task, task).catch(function () {});
    return writeChain;
  }

  // ---------------- 数据映射 ----------------
  function mapHistoryItem(it) {
    if (!it || typeof it !== "object") return null;
    var vid = String(it.video_id || it.videoId || "");
    if (!vid) return null;
    var thumb = it.thumbnail || ("/vi/" + encodeURIComponent(vid) + "/mqdefault.jpg");
    var ts = Number(it.watched_at || 0);
    var pub = Number(it.published || 0);
    var item = {
      type: "historyVideo",
      id: vid,
      videoId: vid,
      title: it.title || vid,
      author: it.author || "",
      authorId: it.author_id || undefined,
      lengthSeconds: Number(it.duration || 0),
      viewCount: Number(it.views || 0),
      watched: ts > 0 ? new Date(ts * 1000) : new Date(),
      progress: Number(it.progress_sec || 0),
      thumbnail: thumb,
      videoThumbnails: [{ url: thumb, width: 320, height: 180 }]
    };
    if (pub > 0) item.published = pub;
    return item;
  }

  // ---------------- 启动 hydrate（异步，不阻塞） ----------------
  function hydrate() {
    if (isSyncExemptPage()) {
      hydrated = true;
      return Promise.resolve();
    }
    return api("/api/recsys/account-state", { method: "GET" }, READ_TIMEOUT)
      .then(function (data) {
        if (!data || !data.authenticated) return;
        currentUser = data.user || null;
        if (Array.isArray(data.favourites)) {
          for (var i = 0; i < data.favourites.length; i++) {
            var cid = data.favourites[i];
            if (cid) favSet.add(String(cid));
          }
        }
        if (Array.isArray(data.history)) {
          for (var j = 0; j < data.history.length; j++) {
            var mapped = mapHistoryItem(data.history[j]);
            if (mapped) histMap.set(mapped.videoId, mapped);
          }
        }
      })
      .catch(function (err) {
        // 401 / 超时 / 网络错误：静默降级为空结果，绝不跳转
        lastError = err;
      })
      .then(function () {
        hydrated = true;
      });
  }

  // 失败也要置位，避免调用方永久挂起
  var ready = hydrate();

  // ---------------- 收藏 ----------------
  // 同步接口：直接读内存缓存（供 nginx 补丁在 async 回调中同步取用）
  function listFavourites() {
    return Array.from(favSet);
  }

  function isFavourite(channelId) {
    return favSet.has(String(channelId || "").trim());
  }

  function setFavourite(channelId, fav) {
    var cid = String(channelId || "").trim();
    if (!cid) return Promise.resolve();
    var flag = Boolean(fav);

    // 乐观更新内存，保证 UI 立即一致
    if (flag) favSet.add(cid);
    else favSet.delete(cid);

    return enqueue(function () {
      return api(
        "/api/recsys/favourites",
        { method: "POST", body: { channelId: cid, fav: flag } },
        WRITE_TIMEOUT
      ).then(
        function (resp) {
          // 以服务端为准回填，避免并发下的偏差
          if (resp && Array.isArray(resp.favourites)) {
            favSet = new Set(resp.favourites.map(String));
          }
        },
        function () {
          // 写失败：回滚乐观更新，保持与服务端一致
          if (flag) favSet.delete(cid);
          else favSet.add(cid);
        }
      );
    });
  }

  // ---------------- 历史（读） ----------------
  function listHistory(opts) {
    var o = opts || {};
    var page = Number(o.page || 1);
    // 服务端只按时间倒序分页，第 2 页起不发请求
    if (page > 1 && !o.videoIds) return Promise.resolve([]);

    var url = "/api/recsys/history?limit=" + encodeURIComponent(String(o.limit || HISTORY_LIMIT));
    if (Array.isArray(o.videoIds) && o.videoIds.length > 0) {
      url = "/api/recsys/history?video_ids=" + encodeURIComponent(o.videoIds.join(","));
    }

    return api(url, { method: "GET" }, READ_TIMEOUT)
      .then(function (data) {
        if (!data || !data.authenticated || !Array.isArray(data.items)) return [];
        var out = [];
        for (var i = 0; i < data.items.length; i++) {
          var mapped = mapHistoryItem(data.items[i]);
          if (mapped) {
            out.push(mapped);
            histMap.set(mapped.videoId, mapped);
          }
        }
        return out;
      })
      .catch(function () {
        return [];
      });
  }

  function getHistory(vid) {
    var id = String(vid || "").trim();
    if (!id) return Promise.resolve(undefined);
    return api(
      "/api/recsys/history?video_id=" + encodeURIComponent(id),
      { method: "GET" },
      READ_TIMEOUT
    )
      .then(function (data) {
        return data && data.item ? mapHistoryItem(data.item) : undefined;
      })
      .catch(function () {
        return histMap.get(id);
      });
  }

  // ---------------- 历史（写） ----------------
  function addHistory(video, progressSec) {
    if (!video || !video.videoId) return Promise.resolve();

    var thumb = video.thumbnail || "";
    if (!thumb && Array.isArray(video.videoThumbnails) && video.videoThumbnails.length > 0) {
      thumb = video.videoThumbnails[0].url || "";
    }
    var prog = progressSec !== undefined ? Number(progressSec || 0) : 0;

    var mapped = mapHistoryItem({
      video_id: video.videoId,
      title: video.title || video.videoId,
      author: video.author || "",
      author_id: video.authorId || "",
      thumbnail: thumb,
      duration: Number(video.lengthSeconds || 0),
      views: Number(video.viewCount || 0),
      published: Number(video.published || 0),
      progress_sec: prog,
      watched_at: Math.floor(Date.now() / 1000)
    });
    if (mapped) histMap.set(mapped.videoId, mapped);

    var payload = {
      videoId: video.videoId,
      title: video.title || "",
      author: video.author || "",
      authorId: video.authorId || "",
      thumbnail: thumb,
      lengthSeconds: Number(video.lengthSeconds || 0),
      viewCount: Number(video.viewCount || 0),
      published: Number(video.published || 0),
      progress: prog
    };

    return enqueue(function () {
      return api("/api/recsys/history/upsert", { method: "POST", body: payload }, WRITE_TIMEOUT)
        .catch(function () {});
    });
  }

  // 播放进度：合并写。同一视频最多每 5s 一次，只发最新值。
  // 这是旧版 8755 次 POST 风暴的根治点。
  var progressPending = Object.create(null);

  function updateHistoryProgress(vid, progressSec) {
    var id = String(vid || "").trim();
    if (!id) return Promise.resolve();

    var sec = Math.max(0, Math.round(Number(progressSec || 0)));
    var prev = histMap.get(id);
    if (prev) {
      prev.progress = sec;
      prev.watched = new Date();
    }

    var rec = progressPending[id];
    if (!rec) {
      rec = { sec: sec, timer: null };
      progressPending[id] = rec;
    }
    rec.sec = sec;

    if (rec.timer) return Promise.resolve();

    rec.timer = setTimeout(function () {
      rec.timer = null;
      var latest = rec.sec;
      delete progressPending[id];
      enqueue(function () {
        return api(
          "/api/recsys/watch-ping",
          { method: "POST", body: { videoId: id, current_sec: latest, played_sec: 0, progress: 0 } },
          WRITE_TIMEOUT
        ).catch(function () {});
      });
    }, PROGRESS_COALESCE_MS);

    return Promise.resolve();
  }

  function deleteHistory(vid) {
    var id = String(vid || "").trim();
    if (!id) return Promise.resolve();
    histMap.delete(id);
    return enqueue(function () {
      return api("/api/recsys/history/delete", { method: "POST", body: { videoId: id } }, WRITE_TIMEOUT)
        .catch(function () {});
    });
  }

  function clearHistory() {
    histMap.clear();
    return enqueue(function () {
      return api("/api/recsys/history/clear", { method: "POST" }, WRITE_TIMEOUT)
        .catch(function () {});
    });
  }

  // ---------------- 兼容接口 ----------------
  // yt-enhance.js 会在页面隐藏时调用 flush()，保留空实现以免报错
  function flush() {
    return Promise.resolve();
  }

  // ---------------- 导出 ----------------
  window.__YT_CLOUD__ = {
    get user() { return currentUser; },
    get hydrated() { return hydrated; },
    ready: ready,
    flush: flush,
    mapHistoryItem: mapHistoryItem,
    listFavourites: listFavourites,
    isFavourite: isFavourite,
    setFavourite: setFavourite,
    listHistory: listHistory,
    getHistory: getHistory,
    addHistory: addHistory,
    updateHistoryProgress: updateHistoryProgress,
    deleteHistory: deleteHistory,
    clearHistory: clearHistory
  };
})();
