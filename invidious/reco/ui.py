"""Google Material Design 3 (Kazumi-style) management page for /filters."""

from __future__ import annotations

import html
import time
from typing import Any


def _fmt_time(ts: int) -> str:
    if not ts:
        return ""
    diff = max(0, int(time.time()) - int(ts))
    if diff < 60:
        return "刚刚"
    if diff < 3600:
        return f"{diff // 60} 分钟前"
    if diff < 86400:
        return f"{diff // 3600} 小时前"
    return f"{diff // 86400} 天前"


def render_filters_page(
    *,
    user_id: str = "",
    keywords: list[str],
    feedback: list[dict[str, Any]],
    watches: list[dict[str, Any]],
    history: list[dict[str, Any]],
    top_authors: list[dict[str, Any]],
    stats: dict[str, Any],
    ollama: dict[str, Any],
    notice: str = "",
) -> str:
    safe_user = html.escape(user_id or "当前账号")
    level = stats.get("intervention_level") or "balanced"
    ollama_ok = bool(ollama.get("ollama_ok") and ollama.get("model_ready"))
    status_pill = (
        f"Ollama {html.escape(str(ollama.get('model', 'qwen3-embedding:0.6b')))} 在线"
        if ollama_ok
        else "向量离线（自动回退文本匹配）"
    )
    pool_count = int(stats.get("pool_count") or 0)
    emb_count = int(stats.get("embedded_count") or 0)
    total_v = max(1, int(stats.get("total_videos") or 1))

    def _level_btn(val: str, label: str, desc: str) -> str:
        active = "active" if level == val else ""
        return (
            f'<form method="post" action="/filters" style="flex:1;min-width:120px">'
            f'<input type="hidden" name="action" value="reco_level"/>'
            f'<input type="hidden" name="level" value="{val}"/>'
            f'<button type="submit" class="seg-btn {active}" title="{html.escape(desc)}">{label}</button>'
            f'</form>'
        )

    kw_chips = "".join(
        f'<form method="post" action="/filters" class="chip-form">'
        f'<input type="hidden" name="action" value="remove"/>'
        f'<input type="hidden" name="keyword" value="{html.escape(kw, quote=True)}"/>'
        f'<span class="chip">{html.escape(kw)}'
        f'<button type="submit" class="chip-close" title="移除" aria-label="移除">&times;</button>'
        f'</span></form>'
        for kw in keywords
    ) or '<p class="empty">当前未设置屏蔽词；YouTube 屏蔽词独立于 B 站，可按需手动添加。</p>'

    watch_rows = "".join(
        f'<div class="list-row">'
        f'<img class="thumb" src="{html.escape(str(w.get("thumbnail") or f"/vi/{w["video_id"]}/mqdefault.jpg"), quote=True)}" loading="lazy" alt=""/>'
        f'<div class="meta">'
        f'<a class="title" href="/watch/{html.escape(w["video_id"], quote=True)}">{html.escape(str(w.get("title") or w["video_id"]))}</a>'
        f'<div class="sub">{html.escape(str(w.get("author") or "未知频道"))}'
        f'{(" · " + html.escape(str(w["genre"]))) if w.get("genre") else ""} · 有效停留 {int(w.get("dwell_sec") or 0)}s · {_fmt_time(int(w.get("last_watched_at") or 0))}</div>'
        f'</div>'
        f'<form method="post" action="/filters">'
        f'<input type="hidden" name="action" value="reco_mute_watch"/>'
        f'<input type="hidden" name="video_id" value="{html.escape(w["video_id"], quote=True)}"/>'
        f'<button type="submit" class="btn-text">移出参考</button>'
        f'</form></div>'
        for w in watches
    ) or '<p class="empty">暂无有效观看参考，真实播放满 15 秒后会自动记录。</p>'

    type_map = {"author": "屏蔽频道", "genre": "减少分类", "tname": "减少分类", "video": "不感兴趣"}
    fb_chips = "".join(
        f'<form method="post" action="/filters" class="chip-form">'
        f'<input type="hidden" name="action" value="reco_remove_fb"/>'
        f'<input type="hidden" name="fb_id" value="{int(fb["id"])}"/>'
        f'<span class="chip tonal">{type_map.get(fb["target_type"], html.escape(str(fb["target_type"])))}: '
        f'{html.escape(str(fb.get("target_label") or fb.get("target_key") or ""))}'
        f'<button type="submit" class="chip-close" title="恢复" aria-label="恢复">&times;</button>'
        f'</span></form>'
        for fb in feedback
    ) or '<p class="empty">暂无负反馈记录，可在首页视频卡片右上角菜单中操作。</p>'

    author_chips = "".join(
        f'<a class="chip link-chip" href="/channel/{html.escape(a["authorId"], quote=True)}">'
        f'{html.escape(str(a["author"] or a["authorId"]))}'
        f'<span class="badge">{a["score"]:.2f}</span></a>'
        for a in top_authors[:12]
    ) or '<p class="empty">暂无频道观看频率记录。</p>'

    hist_rows = "".join(
        f'<div class="list-row">'
        f'<img class="thumb" src="{html.escape(str(h.get("thumbnail") or f"/vi/{h["video_id"]}/mqdefault.jpg"), quote=True)}" loading="lazy" alt=""/>'
        f'<div class="meta">'
        f'<a class="title" href="/watch/{html.escape(h["video_id"], quote=True)}">{html.escape(str(h.get("title") or h["video_id"]))}</a>'
        f'<div class="sub">{html.escape(str(h.get("author") or ""))} · {_fmt_time(int(h.get("watched_at") or 0))}</div>'
        f'</div>'
        f'</div>'
        for h in history[:25]
    ) or '<p class="empty">暂无 NAS 跨设备观看历史。</p>'

    notice_html = f'<div class="snackbar-inline">{html.escape(notice)}</div>' if notice else ""

    clear_btn = (
        '<form method="post" action="/filters">'
        '<input type="hidden" name="action" value="clear_all"/>'
        '<button type="submit" class="btn-tonal">清空全部屏蔽词</button>'
        "</form>"
        if keywords
        else ""
    )

    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>推荐偏好与内容过滤 - YouTube</title>
<link rel="icon" href="/logo.svg"/>
<link rel="icon" type="image/png" sizes="192x192" href="/icon-192.png"/>
<link rel="manifest" href="/manifest.webmanifest"/>
<link rel="apple-touch-icon" sizes="180x180" href="/apple-touch-icon.png"/>
<link rel="apple-touch-icon-precomposed" sizes="180x180" href="/apple-touch-icon.png"/>
<meta name="apple-mobile-web-app-capable" content="yes"/>
<meta name="mobile-web-app-capable" content="yes"/>
<meta name="apple-mobile-web-app-title" content="YouTube"/>
<meta name="apple-mobile-web-app-status-bar-style" content="default"/>
<meta name="theme-color" media="(prefers-color-scheme: light)" content="#fdf8fd"/>
<meta name="theme-color" media="(prefers-color-scheme: dark)" content="#141316"/>
<style>
:root {{
  color-scheme: light dark;
  --md-bg: #141316;
  --md-surface-low: #1c1b1f;
  --md-surface: #211f26;
  --md-surface-high: #2b2930;
  --md-surface-highest: #36343b;
  --md-on-surface: #e6e1e5;
  --md-on-variant: #cac4d0;
  --md-primary: #d0bcff;
  --md-on-primary: #381e72;
  --md-primary-container: #4f378b;
  --md-on-primary-container: #eaddff;
  --md-secondary-container: #4a4458;
  --md-on-secondary-container: #e8def8;
  --md-tertiary-container: #633b48;
  --md-on-tertiary-container: #ffd8e4;
  --md-outline-variant: #49454f;
}}
@media (prefers-color-scheme: light) {{
  :root {{
    --md-bg: #fef7ff;
    --md-surface-low: #f7f2fa;
    --md-surface: #f3edf7;
    --md-surface-high: #ece6f0;
    --md-surface-highest: #e6e0e9;
    --md-on-surface: #1d1b20;
    --md-on-variant: #49454f;
    --md-primary: #6750a4;
    --md-on-primary: #ffffff;
    --md-primary-container: #eaddff;
    --md-on-primary-container: #21005d;
    --md-secondary-container: #e8def8;
    --md-on-secondary-container: #1d192b;
    --md-tertiary-container: #ffd8e4;
    --md-on-tertiary-container: #31111d;
    --md-outline-variant: #cac4d0;
  }}
}}
* {{ box-sizing: border-box; scrollbar-width: none; -ms-overflow-style: none; }}
*::-webkit-scrollbar {{ display: none; }}
body {{
  margin: 0;
  background: var(--md-bg);
  color: var(--md-on-surface);
  font-family: "Inter", "PingFang SC", "Microsoft YaHei", system-ui, -apple-system, sans-serif;
  line-height: 1.5;
}}
.topbar {{
  position: sticky; top: 0; z-index: 20;
  background: var(--md-surface);
  border: none;
}}
.topbar-inner {{
  max-width: 960px; margin: 0 auto; padding: 14px 20px;
  display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap;
}}
.back-btn {{
  display: inline-flex; align-items: center; gap: 8px;
  padding: 9px 18px; border-radius: 9999px;
  background: var(--md-secondary-container); color: var(--md-on-secondary-container);
  text-decoration: none; font-size: 14px; font-weight: 500;
  transition: background-color 200ms cubic-bezier(0.2, 0, 0, 1), color 200ms cubic-bezier(0.2, 0, 0, 1), transform 160ms cubic-bezier(0.2, 0, 0, 1);
}}
.back-btn:hover {{ background: var(--md-primary-container); color: var(--md-on-primary-container); }}
.back-btn:active {{ transform: scale(0.95); }}
.status-pill {{
  display: inline-flex; align-items: center; gap: 8px;
  padding: 7px 14px; border-radius: 9999px; font-size: 12px; font-weight: 500;
  background: var(--md-tertiary-container); color: var(--md-on-tertiary-container);
}}
.dot {{ width: 8px; height: 8px; border-radius: 9999px; background: {"#4caf50" if ollama_ok else "#ff9800"}; }}
.container {{ max-width: 960px; margin: 0 auto; padding: 24px 20px 64px; display: flex; flex-direction: column; gap: 20px; }}
.card {{
  background: var(--md-surface-low);
  border-radius: 24px;
  padding: 22px 24px;
  border: none;
}}
.card-head {{ display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; flex-wrap: wrap; margin-bottom: 14px; }}
h1 {{ margin: 0; font-size: 20px; font-weight: 600; }}
h2 {{ margin: 0; font-size: 17px; font-weight: 600; }}
.desc {{ margin: 4px 0 0; font-size: 13px; color: var(--md-on-variant); }}
.seg-wrap {{
  display: flex; gap: 4px; padding: 4px; height: 46px; border-radius: 9999px;
  background: var(--md-surface-highest); flex-wrap: nowrap; align-items: stretch;
}}
.seg-wrap form {{ display: flex; margin: 0; }}
.seg-btn {{
  width: 100%; height: 100%; border: none; cursor: pointer;
  padding: 0 18px; border-radius: 9999px;
  background: transparent; color: var(--md-on-variant);
  font-size: 14px; font-weight: 500;
  transition: background-color 220ms cubic-bezier(0.2, 0, 0, 1), color 200ms cubic-bezier(0.2, 0, 0, 1), transform 140ms cubic-bezier(0.2, 0, 0, 1);
}}
.seg-btn:hover:not(.active) {{ background: var(--md-surface-high); color: var(--md-on-surface); }}
.seg-btn:active {{ transform: scale(0.95); }}
.seg-btn.active {{
  background: var(--md-primary-container);
  color: var(--md-on-primary-container);
  font-weight: 600;
}}
.actions-row {{ display: flex; gap: 10px; flex-wrap: wrap; margin-top: 14px; }}
.btn-filled {{
  border: none; cursor: pointer; padding: 11px 22px; border-radius: 9999px;
  background: var(--md-primary); color: var(--md-on-primary); font-size: 14px; font-weight: 600;
  transition: background-color 200ms cubic-bezier(0.2, 0, 0, 1), color 200ms cubic-bezier(0.2, 0, 0, 1), transform 160ms cubic-bezier(0.2, 0, 0, 1);
}}
.btn-filled:hover {{ background: var(--md-primary-container); color: var(--md-on-primary-container); }}
.btn-filled:active {{ transform: scale(0.95); }}
.btn-tonal {{
  border: none; cursor: pointer; padding: 9px 18px; border-radius: 9999px;
  background: var(--md-secondary-container); color: var(--md-on-secondary-container); font-size: 13px; font-weight: 500;
  transition: background-color 200ms cubic-bezier(0.2, 0, 0, 1), color 200ms cubic-bezier(0.2, 0, 0, 1), transform 160ms cubic-bezier(0.2, 0, 0, 1);
}}
.btn-tonal:hover {{ background: var(--md-primary-container); color: var(--md-on-primary-container); }}
.btn-tonal:active {{ transform: scale(0.95); }}
.btn-text {{
  border: none; cursor: pointer; padding: 8px 16px; border-radius: 9999px;
  background: var(--md-surface-high); color: var(--md-primary); font-size: 13px; font-weight: 500;
  transition: background-color 200ms cubic-bezier(0.2, 0, 0, 1), transform 160ms cubic-bezier(0.2, 0, 0, 1);
}}
.btn-text:hover {{ background: var(--md-surface-highest); }}
.btn-text:active {{ transform: scale(0.95); }}
.input-row {{ display: flex; gap: 10px; margin-bottom: 16px; flex-wrap: wrap; }}
.md-input {{
  flex: 1; min-width: 220px; border: none; outline: none;
  background: var(--md-surface-highest); color: var(--md-on-surface);
  border-radius: 9999px; padding: 11px 18px; font-size: 14px;
  transition: background-color 180ms cubic-bezier(0.2, 0, 0, 1), box-shadow 180ms cubic-bezier(0.2, 0, 0, 1);
}}
.md-input:focus {{ box-shadow: inset 0 0 0 2px var(--md-primary); background: var(--md-surface-high); }}
.chips {{ display: flex; flex-wrap: wrap; gap: 8px; max-height: 260px; overflow-y: auto; padding-right: 4px; }}
.chip-form {{ display: inline-flex; margin: 0; }}
.chip {{
  display: inline-flex; align-items: center; gap: 6px;
  padding: 7px 14px; border-radius: 9999px; font-size: 13px;
  background: var(--md-surface-high); color: var(--md-on-surface); text-decoration: none;
  transition: background-color 180ms cubic-bezier(0.2, 0, 0, 1), transform 140ms cubic-bezier(0.2, 0, 0, 1);
}}
.chip.tonal {{ background: var(--md-primary-container); color: var(--md-on-primary-container); }}
.chip.link-chip {{ background: var(--md-secondary-container); color: var(--md-on-secondary-container); }}
.chip.link-chip:hover {{ background: var(--md-primary-container); color: var(--md-on-primary-container); }}
.chip-close {{
  border: none; background: transparent; color: inherit; cursor: pointer;
  font-size: 16px; line-height: 1; padding: 0 2px;
}}
.chip-close:hover {{ color: #ff6b6b; }}
.badge {{ font-size: 11px; background: var(--md-surface); color: var(--md-on-surface); padding: 1px 7px; border-radius: 9999px; }}
.list-row {{
  display: flex; align-items: center; gap: 14px; padding: 10px 12px; border-radius: 16px;
  background: var(--md-surface);
  transition: background-color 180ms cubic-bezier(0.2, 0, 0, 1);
}}
.list-row:hover {{ background: var(--md-surface-high); }}
.list-col {{ display: flex; flex-direction: column; gap: 8px; max-height: 360px; overflow-y: auto; }}
.thumb {{ width: 96px; height: 54px; object-fit: cover; border-radius: 10px; flex-shrink: 0; background: var(--md-surface-high); }}
.meta {{ flex: 1; min-width: 0; }}
.title {{ display: block; color: var(--md-on-surface); text-decoration: none; font-size: 14px; font-weight: 500; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
.title:hover {{ color: var(--md-primary); }}
.sub {{ font-size: 12px; color: var(--md-on-variant); margin-top: 2px; }}
.empty {{ font-size: 13px; color: var(--md-on-variant); margin: 6px 0; }}
.snackbar-inline {{
  padding: 12px 18px; border-radius: 16px; font-size: 13px; font-weight: 500;
  background: var(--md-primary-container); color: var(--md-on-primary-container);
}}
</style>
</head>
<body>
  <header class="topbar">
    <div class="topbar-inner">
      <div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap;">
        <a class="back-btn" href="/">← 返回 YouTube 主页</a>
        <h1>推荐偏好与内容过滤</h1>
        <span class="chip tonal" style="font-weight:600;">账号：{safe_user}</span>
      </div>
      <div class="status-pill">
        <span class="dot"></span>
        <span>{status_pill} · 候选池 {pool_count} · 已向量化 {emb_count}/{total_v}</span>
      </div>
    </div>
  </header>

  <main class="container">
    {notice_html}

    <section class="card">
      <div class="card-head">
        <div>
          <h2>首页推荐贴合度（B 站同款算法）</h2>
          <p class="desc">基于 Ollama 本地语义向量、多兴趣 Top-3 画像、Thompson Sampling 探索与 MMR 多样性重排</p>
        </div>
      </div>
      <div class="seg-wrap">
        {_level_btn("explore", "自由探索", "更多破圈新发现与跨区精选（探索 55%）")}
        {_level_btn("balanced", "轻度贴合", "兼顾兴趣延伸、常看订阅与破圈探索（默认）")}
        {_level_btn("focused", "深度相关", "紧密围绕近期喜欢看的类型推荐（相关 55%）")}
      </div>
      <div class="actions-row">
        <form method="post" action="/filters">
          <input type="hidden" name="action" value="reco_replenish"/>
          <button type="submit" class="btn-tonal">立即刷新候选池</button>
        </form>
        <form method="post" action="/filters">
          <input type="hidden" name="action" value="reco_reset"/>
          <button type="submit" class="btn-text">重置推荐曝光与记忆</button>
        </form>
      </div>
    </section>

    <section class="card">
      <div class="card-head">
        <div>
          <h2>常看频道排序权重（用于“管理订阅”置顶）</h2>
          <p class="desc">按 14 天衰减后的实际观看频率排序；打开视频记轻权重，播放满 15 秒记完整权重</p>
        </div>
      </div>
      <div class="chips">{author_chips}</div>
    </section>

    <section class="card">
      <div class="card-head">
        <div>
          <h2>全站关键词与正则屏蔽（当前 {len(keywords)} 条）</h2>
          <p class="desc">匹配首页推荐、订阅流、搜索、侧边相关推荐与评论区（支持逗号批量添加，以及 re: 正则语法）</p>
        </div>
        {clear_btn}
      </div>
      <form method="post" action="/filters" class="input-row">
        <input type="hidden" name="action" value="add"/>
        <input type="text" name="keyword" class="md-input" required placeholder="输入屏蔽关键词或 re:正则，支持逗号分隔批量添加"/>
        <button type="submit" class="btn-filled">添加屏蔽</button>
      </form>
      <div class="chips">{kw_chips}</div>
    </section>

    <section class="card">
      <div class="card-head">
        <div>
          <h2>近期有效观看参考（仅实际播放满 15 秒计入画像）</h2>
          <p class="desc">避免手滑误点污染首页推荐；也可随时移出单条参考</p>
        </div>
      </div>
      <div class="list-col">{watch_rows}</div>
    </section>

    <section class="card">
      <div class="card-head">
        <div>
          <h2>负反馈屏蔽列表（{len(feedback)}）</h2>
          <p class="desc">点击「×」即可恢复推荐或解除频道屏蔽</p>
        </div>
      </div>
      <div class="chips">{fb_chips}</div>
    </section>

    <section class="card">
      <div class="card-head">
        <div>
          <h2>NAS 跨设备共享观看历史（当前账号最新 {len(history)} 条）</h2>
          <p class="desc">此账号在所有设备打开视频都会自动同步，与其他账号完全隔离</p>
        </div>
        <form method="post" action="/filters">
          <input type="hidden" name="action" value="history_clear"/>
          <button type="submit" class="btn-text">清空 NAS 历史</button>
        </form>
      </div>
      <div class="list-col">{hist_rows}</div>
    </section>
  </main>
</body>
</html>"""


def render_login_required_page() -> str:
    return """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>请先登录 - YouTube</title>
<link rel="icon" href="/logo.svg"/>
<link rel="icon" type="image/png" sizes="192x192" href="/icon-192.png"/>
<link rel="manifest" href="/manifest.webmanifest"/>
<link rel="apple-touch-icon" sizes="180x180" href="/apple-touch-icon.png"/>
<meta name="apple-mobile-web-app-capable" content="yes"/>
<meta name="apple-mobile-web-app-title" content="YouTube"/>
<meta name="theme-color" media="(prefers-color-scheme: light)" content="#fdf8fd"/>
<meta name="theme-color" media="(prefers-color-scheme: dark)" content="#141316"/>
<style>
:root {
  color-scheme: light dark;
  --md-bg: #141316;
  --md-surface: #211f26;
  --md-on-surface: #e6e1e5;
  --md-on-variant: #cac4d0;
  --md-primary: #d0bcff;
  --md-on-primary: #381e72;
  --md-secondary-container: #4a4458;
  --md-on-secondary-container: #e8def8;
}
@media (prefers-color-scheme: light) {
  :root {
    --md-bg: #fef7ff;
    --md-surface: #f3edf7;
    --md-on-surface: #1d1b20;
    --md-on-variant: #49454f;
    --md-primary: #6750a4;
    --md-on-primary: #ffffff;
    --md-secondary-container: #e8def8;
    --md-on-secondary-container: #1d192b;
  }
}
* { box-sizing: border-box; }
body {
  margin: 0; min-height: 100vh; display: flex; align-items: center; justify-content: center; padding: 24px;
  background: var(--md-bg); color: var(--md-on-surface);
  font-family: "Inter", "PingFang SC", "Microsoft YaHei", system-ui, sans-serif;
}
.card {
  width: min(460px, 100%); background: var(--md-surface); border-radius: 28px; padding: 32px 28px; text-align: center;
}
h1 { margin: 0 0 10px; font-size: 20px; font-weight: 600; }
p { margin: 0 0 24px; font-size: 14px; color: var(--md-on-variant); line-height: 1.6; }
.actions { display: flex; gap: 12px; justify-content: center; flex-wrap: wrap; }
a {
  display: inline-flex; align-items: center; justify-content: center; padding: 11px 24px; border-radius: 9999px;
  text-decoration: none; font-size: 14px; font-weight: 600;
}
.primary { background: var(--md-primary); color: var(--md-on-primary); }
.tonal { background: var(--md-secondary-container); color: var(--md-on-secondary-container); }
</style>
</head>
<body>
  <section class="card">
    <h1>推荐偏好与过滤按账号严格隔离</h1>
    <p>每个账号的首页 AI 推荐、屏蔽词库、常看频道权重与观看历史均相互独立。请先登录或注册你自己的账号后再管理。</p>
    <div class="actions">
      <a class="primary" href="/login">登录 / 注册账号</a>
      <a class="tonal" href="/">返回首页</a>
    </div>
  </section>
</body>
</html>"""


def render_gate_page(
    *,
    next_url: str = "/",
    error: str = "",
    tab: str = "login",
    username: str = "",
) -> str:
    """Render unified 1-step Username+Password Login / Invite-Code Register page in pure-opaque MD3."""
    safe_next = html.escape(next_url or "/", quote=True)
    safe_user = html.escape(username or "", quote=True)
    active_tab = "register" if tab == "register" else "login"
    error_html = (
        f'<div class="error-banner" role="alert">{html.escape(error)}</div>'
        if error
        else ""
    )
    login_active = "active" if active_tab == "login" else ""
    reg_active = "active" if active_tab == "register" else ""
    login_hidden = "" if active_tab == "login" else "hidden"
    reg_hidden = "" if active_tab == "register" else "hidden"

    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
  <title>登录 · YouTube</title>
  <meta name="apple-mobile-web-app-capable" content="yes">
  <meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
  <meta name="apple-mobile-web-app-title" content="YouTube">
  <link rel="apple-touch-icon" href="/apple-touch-icon.png">
  <link rel="icon" type="image/png" href="/favicon.png">
  <link rel="manifest" href="/manifest.webmanifest">
  <meta name="theme-color" content="#141218" media="(prefers-color-scheme: dark)">
  <meta name="theme-color" content="#FEF7FF" media="(prefers-color-scheme: light)">
  <style>
    :root {{
      color-scheme: light dark;
      --bg: #141218;
      --surface: #1D1B20;
      --surface-high: #2B2930;
      --outline: #49454F;
      --outline-focus: #D0BCFF;
      --text: #E6E0E9;
      --muted: #CAC4D0;
      --primary: #D0BCFF;
      --on-primary: #381E72;
      --primary-hover: #EADDFF;
      --seg-bg: #2B2930;
      --seg-active-bg: #4F378B;
      --seg-active-fg: #EADDFF;
      --err-bg: #8C1D18;
      --err-fg: #F9DEDC;
      --err-border: #F2B8B5;
      --input-bg: #2B2930;
      --check-accent: #D0BCFF;
    }}
    @media (prefers-color-scheme: light) {{
      :root {{
        --bg: #FEF7FF;
        --surface: #F3EDF7;
        --surface-high: #FFFFFF;
        --outline: #79747E;
        --outline-focus: #6750A4;
        --text: #1D1B20;
        --muted: #49454F;
        --primary: #6750A4;
        --on-primary: #FFFFFF;
        --primary-hover: #7F67BE;
        --seg-bg: #E6E0E9;
        --seg-active-bg: #6750A4;
        --seg-active-fg: #FFFFFF;
        --err-bg: #F9DEDC;
        --err-fg: #410E0B;
        --err-border: #B3261E;
        --input-bg: #FFFFFF;
        --check-accent: #6750A4;
      }}
    }}
    * {{ box-sizing: border-box; }}
    html, body {{
      min-height: 100%;
      margin: 0;
    }}
    body {{
      font-family: "Roboto", "PingFang SC", "Noto Sans SC", system-ui, -apple-system, sans-serif;
      background: var(--bg);
      color: var(--text);
      display: flex;
      align-items: center;
      justify-content: center;
      padding: max(24px, env(safe-area-inset-top)) 20px max(24px, env(safe-area-inset-bottom));
      -webkit-font-smoothing: antialiased;
    }}
    .gate-card {{
      width: 100%;
      max-width: 410px;
      background: var(--surface);
      border: 1px solid var(--outline);
      border-radius: 28px;
      padding: 28px 26px 26px;
    }}
    .brand {{
      display: flex;
      align-items: center;
      gap: 14px;
      margin-bottom: 18px;
    }}
    .brand img {{
      width: 46px;
      height: 46px;
      border-radius: 14px;
      display: block;
      flex: none;
    }}
    .brand-title {{
      margin: 0;
      font-size: 21px;
      font-weight: 700;
      letter-spacing: -0.01em;
      line-height: 1.25;
    }}
    .brand-sub {{
      margin: 3px 0 0;
      font-size: 13px;
      color: var(--muted);
      line-height: 1.4;
    }}
    .tabs {{
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 4px;
      padding: 4px;
      background: var(--seg-bg);
      border-radius: 9999px;
      margin-bottom: 18px;
    }}
    .tab-btn {{
      height: 36px;
      border: none;
      border-radius: 9999px;
      background: transparent;
      color: var(--muted);
      font-size: 13.5px;
      font-weight: 600;
      cursor: pointer;
      transition: background-color 160ms ease, color 160ms ease;
    }}
    .tab-btn.active {{
      background: var(--seg-active-bg);
      color: var(--seg-active-fg);
    }}
    .error-banner {{
      background: var(--err-bg);
      color: var(--err-fg);
      border: 1px solid var(--err-border);
      border-radius: 14px;
      padding: 10px 14px;
      font-size: 13px;
      font-weight: 500;
      margin-bottom: 14px;
    }}
    .field {{
      margin-bottom: 14px;
    }}
    .field-label {{
      display: block;
      font-size: 13px;
      font-weight: 500;
      color: var(--muted);
      margin-bottom: 6px;
    }}
    .input-wrap {{
      position: relative;
      display: flex;
      align-items: center;
    }}
    input[type="text"],
    input[type="password"] {{
      width: 100%;
      height: 46px;
      padding: 0 16px;
      background: var(--input-bg);
      color: var(--text);
      border: 1px solid var(--outline);
      border-radius: 14px;
      font-size: 15.5px;
      outline: none;
      transition: border-color 140ms ease, box-shadow 140ms ease;
    }}
    .input-wrap input {{
      padding-right: 54px;
    }}
    input[type="text"]:focus,
    input[type="password"]:focus {{
      border-color: var(--outline-focus);
      box-shadow: 0 0 0 2px color-mix(in srgb, var(--outline-focus) 28%, transparent);
    }}
    .toggle-btn {{
      position: absolute;
      right: 8px;
      height: 30px;
      padding: 0 10px;
      border: none;
      border-radius: 9999px;
      background: var(--surface);
      color: var(--muted);
      font-size: 12px;
      font-weight: 500;
      cursor: pointer;
    }}
    .remember-row {{
      display: flex;
      align-items: center;
      gap: 10px;
      margin: 6px 0 18px;
      font-size: 13px;
      color: var(--muted);
      cursor: pointer;
      user-select: none;
    }}
    .remember-row input[type="checkbox"] {{
      width: 17px;
      height: 17px;
      margin: 0;
      accent-color: var(--check-accent);
      cursor: pointer;
    }}
    .submit-btn {{
      width: 100%;
      height: 46px;
      border: none;
      border-radius: 9999px;
      background: var(--primary);
      color: var(--on-primary);
      font-size: 15px;
      font-weight: 600;
      cursor: pointer;
      transition: background-color 140ms ease, transform 120ms ease;
    }}
    .submit-btn:hover {{
      background: var(--primary-hover);
    }}
    .submit-btn:active {{
      transform: scale(0.985);
    }}
    .hint {{
      margin: 12px 0 0;
      font-size: 12px;
      color: var(--muted);
      text-align: center;
      line-height: 1.5;
    }}
    form[hidden] {{
      display: none !important;
    }}
  </style>
</head>
<body>
  <main class="gate-card">
    <div class="brand">
      <img src="/icon-192.png" alt="YouTube" width="46" height="46">
      <div>
        <h1 class="brand-title">YouTube</h1>
        <p class="brand-sub">输入账号密码即可一步进入，各账号数据严格隔离</p>
      </div>
    </div>

    <div class="tabs" role="tablist">
      <button type="button" class="tab-btn {login_active}" data-tab="login" role="tab">账号登录</button>
      <button type="button" class="tab-btn {reg_active}" data-tab="register" role="tab">注册新账号</button>
    </div>

    {error_html}

    <form id="form-login" method="post" action="/gate" autocomplete="on" {login_hidden}>
      <input type="hidden" name="_form" value="1">
      <input type="hidden" name="mode" value="login">
      <input type="hidden" name="next" value="{safe_next}">
      <div class="field">
        <label class="field-label" for="login-username">账号（用户名）</label>
        <input id="login-username" name="username" type="text" value="{safe_user}" autocomplete="username" autocapitalize="none" spellcheck="false" placeholder="请输入用户名" required>
      </div>
      <div class="field">
        <label class="field-label" for="login-password">密码</label>
        <div class="input-wrap">
          <input id="login-password" name="password" type="password" autocomplete="current-password" placeholder="请输入账号密码" required>
          <button class="toggle-btn" type="button" data-toggle-for="login-password">显示</button>
        </div>
      </div>
      <label class="remember-row">
        <input type="checkbox" name="remember" value="1" checked>
        <span>31 天内保持登录状态</span>
      </label>
      <button class="submit-btn" type="submit">登录</button>
      <p class="hint">订阅、观看历史、AI 推荐与屏蔽词均按账号独立保存</p>
    </form>

    <form id="form-register" method="post" action="/gate" autocomplete="off" {reg_hidden}>
      <input type="hidden" name="_form" value="1">
      <input type="hidden" name="mode" value="register">
      <input type="hidden" name="next" value="{safe_next}">
      <div class="field">
        <label class="field-label" for="reg-username">新用户名</label>
        <input id="reg-username" name="username" type="text" value="{safe_user}" autocomplete="username" autocapitalize="none" spellcheck="false" placeholder="字母、数字或下划线（2-32位）" required>
      </div>
      <div class="field">
        <label class="field-label" for="reg-password">设置密码</label>
        <div class="input-wrap">
          <input id="reg-password" name="password" type="password" autocomplete="new-password" placeholder="至少 4 位密码" required>
          <button class="toggle-btn" type="button" data-toggle-for="reg-password">显示</button>
        </div>
      </div>
      <div class="field">
        <label class="field-label" for="reg-invite">站点访问密码（邀请码，防陌生人注册）</label>
        <div class="input-wrap">
          <input id="reg-invite" name="invite" type="password" autocomplete="off" placeholder="必须输入站点访问密码才能注册" required>
          <button class="toggle-btn" type="button" data-toggle-for="reg-invite">显示</button>
        </div>
      </div>
      <label class="remember-row">
        <input type="checkbox" name="remember" value="1" checked>
        <span>31 天内保持登录状态</span>
      </label>
      <button class="submit-btn" type="submit">注册并进入</button>
    </form>
  </main>
  <script>
    (function () {{
      var tabs = document.querySelectorAll(".tab-btn");
      var fLogin = document.getElementById("form-login");
      var fReg = document.getElementById("form-register");
      tabs.forEach(function (btn) {{
        btn.addEventListener("click", function () {{
          var t = btn.getAttribute("data-tab");
          tabs.forEach(function (b) {{ b.classList.toggle("active", b === btn); }});
          if (fLogin) fLogin.hidden = t !== "login";
          if (fReg) fReg.hidden = t !== "register";
        }});
      }});
      document.querySelectorAll(".toggle-btn").forEach(function (btn) {{
        btn.addEventListener("click", function () {{
          var inp = document.getElementById(btn.getAttribute("data-toggle-for"));
          if (!inp) return;
          var show = inp.type === "password";
          inp.type = show ? "text" : "password";
          btn.textContent = show ? "隐藏" : "显示";
          inp.focus();
        }});
      }});
    }})();
  </script>
</body>
</html>"""


def render_gate_handoff_page(*, username: str, token: str, next_url: str = "/") -> str:
    """Wipe any legacy client storage/caches and jump into the app (session hydrates via HttpOnly cookies)."""
    import json as _json

    _ = (username, token)
    next_json = _json.dumps(next_url or "/", ensure_ascii=False)
    safe_next = html.escape(next_url or "/", quote=True)
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
  <title>正在进入 · YouTube</title>
  <meta http-equiv="refresh" content="2;url={safe_next}">
  <style>
    :root {{ color-scheme: light dark; --bg: #141218; --fg: #E6E0E9; }}
    @media (prefers-color-scheme: light) {{ :root {{ --bg: #FEF7FF; --fg: #1D1B20; }} }}
    html, body {{ height: 100%; margin: 0; background: var(--bg); color: var(--fg); display: flex; align-items: center; justify-content: center; font-family: system-ui, -apple-system, sans-serif; }}
  </style>
</head>
<body>
  <p style="font-size:14px;opacity:.8;">正在进入账号…</p>
  <script>
    try {{ localStorage.clear(); }} catch (e) {{}}
    try {{ sessionStorage.clear(); }} catch (e) {{}}
    try {{ if (window.indexedDB) window.indexedDB.deleteDatabase("materialious"); }} catch (e) {{}}
    (function () {{
      var done = false;
      function go() {{
        if (done) return;
        done = true;
        window.location.replace({next_json});
      }}
      function waitCookieAndGo(attempt) {{
        fetch("/api/recsys/account-state", {{ credentials: "same-origin", cache: "no-store" }})
          .then(function (r) {{ return r.ok ? r.json() : null; }})
          .then(function (d) {{
            if (d && d.authenticated) {{
              go();
              return;
            }}
            if (attempt < 5) {{
              setTimeout(function () {{ waitCookieAndGo(attempt + 1); }}, 80);
            }} else {{
              go();
            }}
          }})
          .catch(function () {{
            if (attempt < 3) {{
              setTimeout(function () {{ waitCookieAndGo(attempt + 1); }}, 80);
            }} else {{
              go();
            }}
          }});
      }}
      var clearPromise = (window.caches && typeof window.caches.keys === "function")
        ? Promise.race([
            window.caches.keys().then(function (ks) {{
              return Promise.all(ks.map(function (k) {{ return window.caches.delete(k); }}));
            }}),
            new Promise(function (r) {{ setTimeout(r, 250); }}),
          ]).catch(function () {{}})
        : Promise.resolve();
      clearPromise.finally(function () {{
        setTimeout(function () {{ waitCookieAndGo(0); }}, 50);
      }});
    }})();
  </script>
</body>
</html>"""


def render_gate_logout_page() -> str:
    """Clear any client storage/caches and redirect cleanly back to the login screen."""
    return """<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta http-equiv="refresh" content="1;url=/gate">
  <title>已退出 · YouTube</title>
  <style>
    :root { color-scheme: light dark; --bg: #141218; --fg: #E6E0E9; }
    @media (prefers-color-scheme: light) { :root { --bg: #FEF7FF; --fg: #1D1B20; } }
    html, body { height: 100%; margin: 0; background: var(--bg); color: var(--fg); display: flex; align-items: center; justify-content: center; font-family: system-ui, -apple-system, sans-serif; }
  </style>
</head>
<body>
  <p style="font-size:14px;opacity:.8;">已退出登录，正在返回…</p>
  <script>
    try { localStorage.clear(); } catch (e) {}
    try { sessionStorage.clear(); } catch (e) {}
    try { if (window.indexedDB) window.indexedDB.deleteDatabase("materialious"); } catch (e) {}
    window.location.replace("/gate");
  </script>
</body>
</html>"""


def render_account_page(
    *,
    username: str,
    is_primary: bool,
    stats: dict[str, Any],
    notice: str = "",
    error: str = "",
) -> str:
    """Render the self-service /account page (details, password change, clear data, delete account)."""
    safe_user = html.escape(username or "用户")
    role_badge = "主账号（受保护）" if is_primary else "家庭成员账号"
    notice_html = f'<div class="msg-ok">{html.escape(notice)}</div>' if notice else ""
    error_html = f'<div class="msg-err">{html.escape(error)}</div>' if error else ""

    delete_card = (
        """
    <section class="card">
      <h2>注销账号</h2>
      <p class="desc">当前为主账号，受系统保护不可永久注销；如需重置个人记录，可使用上方「清空我的全部数据」。</p>
    </section>
        """
        if is_primary
        else """
    <section class="card danger-card">
      <h2>永久注销账号</h2>
      <p class="desc">注销后将永久删除当前账号及服务端保存的全部观看历史、收藏、屏蔽词与推荐数据，无法恢复。</p>
      <form method="post" action="/account/delete" class="form-col" onsubmit="return confirm('确认永久注销当前账号并删除全部数据？');">
        <input class="md-input" type="password" name="password" placeholder="输入当前密码以确认注销" required autocomplete="current-password">
        <button type="submit" class="btn-danger">永久注销此账号</button>
      </form>
    </section>
        """
    )

    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover"/>
<title>账号管理 - YouTube</title>
<link rel="icon" href="/logo.svg"/>
<link rel="icon" type="image/png" sizes="192x192" href="/icon-192.png"/>
<link rel="manifest" href="/manifest.webmanifest"/>
<link rel="apple-touch-icon" sizes="180x180" href="/apple-touch-icon.png"/>
<meta name="apple-mobile-web-app-capable" content="yes"/>
<meta name="apple-mobile-web-app-title" content="YouTube"/>
<meta name="theme-color" media="(prefers-color-scheme: light)" content="#fdf8fd"/>
<meta name="theme-color" media="(prefers-color-scheme: dark)" content="#141316"/>
<style>
:root {{
  color-scheme: light dark;
  --md-bg: #141316;
  --md-surface: #211f26;
  --md-surface-high: #2b2930;
  --md-surface-highest: #36343b;
  --md-on-surface: #e6e1e5;
  --md-on-variant: #cac4d0;
  --md-primary: #d0bcff;
  --md-on-primary: #381e72;
  --md-primary-container: #4f378b;
  --md-on-primary-container: #eaddff;
  --md-secondary-container: #4a4458;
  --md-on-secondary-container: #e8def8;
  --md-err-bg: rgba(242, 184, 181, 0.16);
  --md-err-fg: #f2b8b5;
}}
@media (prefers-color-scheme: light) {{
  :root {{
    --md-bg: #fef7ff;
    --md-surface: #f3edf7;
    --md-surface-high: #ece6f0;
    --md-surface-highest: #e6e0e9;
    --md-on-surface: #1d1b20;
    --md-on-variant: #49454f;
    --md-primary: #6750a4;
    --md-on-primary: #ffffff;
    --md-primary-container: #eaddff;
    --md-on-primary-container: #21005d;
    --md-secondary-container: #e8def8;
    --md-on-secondary-container: #1d192b;
    --md-err-bg: rgba(179, 38, 30, 0.10);
    --md-err-fg: #b3261e;
  }}
}}
* {{ box-sizing: border-box; }}
body {{
  margin: 0; background: var(--md-bg); color: var(--md-on-surface);
  font-family: "Inter", "PingFang SC", "Microsoft YaHei", system-ui, sans-serif;
  padding-bottom: 40px;
}}
.topbar {{
  position: sticky; top: 0; z-index: 20; background: var(--md-surface);
  padding: 12px 18px;
}}
.topbar-inner {{
  max-width: 820px; margin: 0 auto; display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap;
}}
.nav-btn {{
  display: inline-flex; align-items: center; gap: 6px; padding: 8px 16px; border-radius: 9999px;
  text-decoration: none; font-size: 13.5px; font-weight: 600;
  background: var(--md-secondary-container); color: var(--md-on-secondary-container);
}}
.nav-btn:hover {{ background: var(--md-primary-container); color: var(--md-on-primary-container); }}
.container {{ max-width: 820px; margin: 20px auto 0; padding: 0 16px; display: flex; flex-direction: column; gap: 16px; }}
.card {{ background: var(--md-surface); border-radius: 24px; padding: 22px; }}
h1 {{ margin: 0; font-size: 18px; font-weight: 600; }}
h2 {{ margin: 0 0 8px; font-size: 16px; font-weight: 600; }}
.desc {{ margin: 0 0 16px; font-size: 13px; color: var(--md-on-variant); line-height: 1.55; }}
.profile-row {{ display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; margin-bottom: 16px; }}
.user-title {{ font-size: 20px; font-weight: 700; }}
.badge {{
  display: inline-block; padding: 5px 12px; border-radius: 9999px; font-size: 12px; font-weight: 600;
  background: var(--md-primary-container); color: var(--md-on-primary-container);
}}
.stats-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(120px, 1fr)); gap: 10px; }}
.stat-box {{ background: var(--md-surface-high); border-radius: 16px; padding: 12px 14px; }}
.stat-num {{ font-size: 20px; font-weight: 700; }}
.stat-lbl {{ font-size: 12px; color: var(--md-on-variant); margin-top: 2px; }}
.form-col {{ display: flex; flex-direction: column; gap: 12px; max-width: 420px; }}
.md-input {{
  width: 100%; border: none; outline: none; background: var(--md-surface-highest); color: var(--md-on-surface);
  border-radius: 14px; padding: 12px 15px; font-size: 14px;
}}
.md-input:focus {{ box-shadow: inset 0 0 0 2px var(--md-primary); }}
.btn-row {{ display: flex; gap: 12px; flex-wrap: wrap; align-items: center; }}
.btn-filled, .btn-tonal, .btn-danger {{
  border: none; cursor: pointer; padding: 11px 20px; border-radius: 9999px; font-size: 14px; font-weight: 600;
}}
.btn-filled {{ background: var(--md-primary); color: var(--md-on-primary); }}
.btn-tonal {{ background: var(--md-secondary-container); color: var(--md-on-secondary-container); }}
.btn-danger {{ background: var(--md-err-bg); color: var(--md-err-fg); }}
.msg-ok {{ padding: 12px 16px; border-radius: 16px; background: var(--md-primary-container); color: var(--md-on-primary-container); font-size: 13.5px; font-weight: 500; }}
.msg-err {{ padding: 12px 16px; border-radius: 16px; background: var(--md-err-bg); color: var(--md-err-fg); font-size: 13.5px; font-weight: 500; }}
</style>
</head>
<body>
  <header class="topbar">
    <div class="topbar-inner">
      <div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap;">
        <a class="nav-btn" href="/">← 返回主页</a>
        <h1>账号管理</h1>
      </div>
      <a class="nav-btn" href="/filters">推荐与屏蔽词 →</a>
    </div>
  </header>

  <main class="container">
    {notice_html}
    {error_html}

    <section class="card">
      <div class="profile-row">
        <div>
          <div class="user-title">{safe_user}</div>
          <div class="desc" style="margin:4px 0 0;">所有观看记录、偏好设置、收藏与推荐画像均保存在服务器并与其他账号完全隔离</div>
        </div>
        <span class="badge">{role_badge}</span>
      </div>
      <div class="stats-grid">
        <div class="stat-box"><div class="stat-num">{int(stats.get("history_count", 0))}</div><div class="stat-lbl">云端历史</div></div>
        <div class="stat-box"><div class="stat-num">{int(stats.get("effective_watch_count", 0))}</div><div class="stat-lbl">有效观看</div></div>
        <div class="stat-box"><div class="stat-num">{int(stats.get("favourites_count", 0))}</div><div class="stat-lbl">收藏频道</div></div>
        <div class="stat-box"><div class="stat-num">{int(stats.get("keyword_count", 0))}</div><div class="stat-lbl">屏蔽词</div></div>
        <div class="stat-box"><div class="stat-num">{int(stats.get("feedback_count", 0))}</div><div class="stat-lbl">负反馈屏蔽</div></div>
      </div>
    </section>

    <section class="card">
      <h2>修改密码</h2>
      <p class="desc">修改后当前设备会自动保持新密码的登录状态；其他旧设备将在下次访问时自动切换为重新登录。</p>
      <form method="post" action="/account/password" class="form-col">
        <input class="md-input" type="password" name="old_password" placeholder="当前密码" required autocomplete="current-password">
        <input class="md-input" type="password" name="new_password" placeholder="新密码（至少 4 位）" required minlength="4" autocomplete="new-password">
        <input class="md-input" type="password" name="confirm_password" placeholder="确认新密码" required minlength="4" autocomplete="new-password">
        <div><button type="submit" class="btn-filled">保存新密码</button></div>
      </form>
    </section>

    <section class="card">
      <h2>会话与数据清理</h2>
      <p class="desc">退出登录会清除当前浏览器的会话与缓存；清空数据会删除此账号的云端历史、收藏、搜索记录、屏蔽词及推荐记忆（保留账号本身）。</p>
      <div class="btn-row">
        <form method="post" action="/account/logout" style="margin:0;">
          <button type="submit" class="btn-tonal">退出当前账号</button>
        </form>
        <form method="post" action="/account/clear" style="margin:0;" onsubmit="return confirm('确认清空当前账号的全部个人数据（历史、收藏、设置、屏蔽词与推荐画像）？');">
          <button type="submit" class="btn-danger">清空我的全部数据</button>
        </form>
      </div>
    </section>

    {delete_card}
  </main>
</body>
</html>"""


def render_favorites_page(
    *,
    username: str,
    folders: list[dict[str, Any]],
    active_folder_id: int,
    items: list[dict[str, Any]],
    notice: str = "",
) -> str:
    """Render per-user multi-folder local favorites page (/favorites)."""
    safe_user = html.escape(username or "用户")
    notice_html = f'<div class="msg-ok">{html.escape(notice)}</div>' if notice else ""
    folder_chips = []
    active_folder = None
    for f in folders:
        fid = int(f["id"])
        is_act = fid == active_folder_id
        if is_act:
            active_folder = f
        cls = "chip active" if is_act else "chip"
        folder_chips.append(
            f'<a class="{cls}" href="/favorites?folder_id={fid}">{html.escape(str(f["title"]))} <span class="cnt">{int(f["media_count"])}</span></a>'
        )
    chips_html = "".join(folder_chips)

    del_folder_html = ""
    if active_folder and not int(active_folder.get("is_default") or 0):
        del_folder_html = f"""
        <form method="post" action="/favorites" style="margin:0;" onsubmit="return confirm('确认删除此收藏夹及其内所有收藏条目？');">
          <input type="hidden" name="action" value="delete_folder">
          <input type="hidden" name="folder_id" value="{active_folder_id}">
          <button type="submit" class="btn-danger">删除当前收藏夹</button>
        </form>
        """

    cards_html = []
    for it in items:
        vid = html.escape(str(it["video_id"]), quote=True)
        title = html.escape(str(it.get("title") or vid))
        author = html.escape(str(it.get("author") or ""))
        thumb = html.escape(str(it.get("thumbnail") or f"/vi/{vid}/mqdefault.jpg"), quote=True)
        dur_s = int(it.get("duration") or 0)
        dur_txt = f"{dur_s // 60}:{dur_s % 60:02d}" if dur_s > 0 else ""
        dur_badge = f'<span class="dur">{dur_txt}</span>' if dur_txt else ""
        cards_html.append(f"""
        <article class="vcard">
          <a class="thumb-wrap" href="/watch/{vid}">
            <img src="{thumb}" loading="lazy" alt="{title}"/>
            {dur_badge}
          </a>
          <div class="vmeta">
            <a class="vtitle" href="/watch/{vid}">{title}</a>
            <div class="vsub">{author}</div>
            <form method="post" action="/favorites" style="margin-top:8px;">
              <input type="hidden" name="action" value="remove_item">
              <input type="hidden" name="folder_id" value="{active_folder_id}">
              <input type="hidden" name="video_id" value="{vid}">
              <button type="submit" class="btn-mini">移出收藏夹</button>
            </form>
          </div>
        </article>
        """)
    grid_html = "".join(cards_html) or '<div class="empty">当前收藏夹暂无视频，在首页视频卡片「⋮」菜单或播放页点击「收藏」即可添加。</div>'

    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover"/>
<title>本地收藏夹 - YouTube</title>
<link rel="icon" href="/logo.svg"/>
<link rel="icon" type="image/png" sizes="192x192" href="/icon-192.png"/>
<link rel="manifest" href="/manifest.webmanifest"/>
<link rel="apple-touch-icon" sizes="180x180" href="/apple-touch-icon.png"/>
<meta name="theme-color" media="(prefers-color-scheme: light)" content="#fdf8fd"/>
<meta name="theme-color" media="(prefers-color-scheme: dark)" content="#141316"/>
<style>
:root {{
  color-scheme: light dark;
  --md-bg: #141316; --md-surface: #211f26; --md-surface-high: #2b2930;
  --md-on-surface: #e6e1e5; --md-on-variant: #cac4d0;
  --md-primary: #d0bcff; --md-on-primary: #381e72;
  --md-primary-container: #4f378b; --md-on-primary-container: #eaddff;
  --md-secondary-container: #4a4458; --md-on-secondary-container: #e8def8;
  --md-err-bg: rgba(242, 184, 181, 0.16); --md-err-fg: #f2b8b5;
}}
@media (prefers-color-scheme: light) {{
  :root {{
    --md-bg: #fef7ff; --md-surface: #f3edf7; --md-surface-high: #ece6f0;
    --md-on-surface: #1d1b20; --md-on-variant: #49454f;
    --md-primary: #6750a4; --md-on-primary: #ffffff;
    --md-primary-container: #eaddff; --md-on-primary-container: #21005d;
    --md-secondary-container: #e8def8; --md-on-secondary-container: #1d192b;
    --md-err-bg: rgba(179, 38, 30, 0.10); --md-err-fg: #b3261e;
  }}
}}
* {{ box-sizing: border-box; }}
body {{ margin: 0; background: var(--md-bg); color: var(--md-on-surface); font-family: "Inter", "PingFang SC", "Microsoft YaHei", system-ui, sans-serif; padding-bottom: 40px; }}
.topbar {{ position: sticky; top: 0; z-index: 20; background: var(--md-surface); padding: 12px 18px; }}
.topbar-inner {{ max-width: 1240px; margin: 0 auto; display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; }}
.nav-btn {{ display: inline-flex; align-items: center; padding: 8px 16px; border-radius: 9999px; text-decoration: none; font-size: 13.5px; font-weight: 600; background: var(--md-secondary-container); color: var(--md-on-secondary-container); }}
.container {{ max-width: 1240px; margin: 18px auto 0; padding: 0 16px; display: flex; flex-direction: column; gap: 14px; }}
.bar {{ background: var(--md-surface); border-radius: 20px; padding: 16px; display: flex; flex-direction: column; gap: 12px; }}
.chips {{ display: flex; flex-wrap: wrap; gap: 8px; }}
.chip {{ display: inline-flex; align-items: center; gap: 6px; padding: 7px 14px; border-radius: 9999px; text-decoration: none; font-size: 13.5px; font-weight: 500; background: var(--md-surface-high); color: var(--md-on-surface); }}
.chip.active {{ background: var(--md-primary-container); color: var(--md-on-primary-container); font-weight: 600; }}
.cnt {{ font-size: 11.5px; opacity: .8; }}
.row {{ display: flex; gap: 10px; flex-wrap: wrap; align-items: center; }}
.md-input {{ border: none; outline: none; background: var(--md-surface-high); color: var(--md-on-surface); border-radius: 9999px; padding: 9px 16px; font-size: 13.5px; min-width: 200px; }}
.btn-filled {{ border: none; cursor: pointer; padding: 9px 18px; border-radius: 9999px; font-size: 13.5px; font-weight: 600; background: var(--md-primary); color: var(--md-on-primary); }}
.btn-danger {{ border: none; cursor: pointer; padding: 9px 16px; border-radius: 9999px; font-size: 13px; font-weight: 600; background: var(--md-err-bg); color: var(--md-err-fg); }}
.grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 14px; }}
.vcard {{ background: var(--md-surface); border-radius: 16px; overflow: hidden; display: flex; flex-direction: column; }}
.thumb-wrap {{ position: relative; display: block; aspect-ratio: 16/9; background: var(--md-surface-high); }}
.thumb-wrap img {{ width: 100%; height: 100%; object-fit: cover; display: block; }}
.dur {{ position: absolute; right: 6px; bottom: 6px; padding: 2px 6px; border-radius: 6px; background: #141316; color: #f4eff4; font-size: 11px; font-weight: 600; }}
.vmeta {{ padding: 12px; flex: 1; display: flex; flex-direction: column; }}
.vtitle {{ color: var(--md-on-surface); text-decoration: none; font-size: 14px; font-weight: 600; line-height: 1.38; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }}
.vsub {{ font-size: 12px; color: var(--md-on-variant); margin-top: 4px; }}
.btn-mini {{ border: none; cursor: pointer; padding: 5px 12px; border-radius: 9999px; font-size: 12px; background: var(--md-surface-high); color: var(--md-on-variant); }}
.empty {{ padding: 36px 16px; text-align: center; color: var(--md-on-variant); background: var(--md-surface); border-radius: 20px; font-size: 14px; }}
.msg-ok {{ padding: 11px 16px; border-radius: 14px; background: var(--md-primary-container); color: var(--md-on-primary-container); font-size: 13.5px; }}
</style>
</head>
<body>
  <header class="topbar">
    <div class="topbar-inner">
      <div class="row">
        <a class="nav-btn" href="/">← 返回主页</a>
        <strong style="font-size:17px;">本地多文件夹收藏夹</strong>
        <span style="font-size:12.5px;color:var(--md-on-variant);">账号：{safe_user}</span>
      </div>
      <a class="nav-btn" href="/account">账号管理</a>
    </div>
  </header>
  <main class="container">
    {notice_html}
    <section class="bar">
      <div class="chips">{chips_html}</div>
      <div class="row">
        <form method="post" action="/favorites" class="row" style="margin:0;">
          <input type="hidden" name="action" value="create_folder">
          <input class="md-input" type="text" name="title" placeholder="新建收藏夹名称…" required maxlength="40">
          <button type="submit" class="btn-filled">新建收藏夹</button>
        </form>
        {del_folder_html}
      </div>
    </section>
    <section class="grid">{grid_html}</section>
  </main>
</body>
</html>"""
