# MikuInvidious 首页推荐系统重构验收报告（Vowpal Wabbit SquareCB）

## 一、核心架构变更

1. **Vowpal Wabbit 在线学习容器 `miku_vw`**：
   - 新增 [vw_service/Dockerfile](file://../../mikuinvidious/vw_service/Dockerfile) 与 [vw_service/server.py](file://../../mikuinvidious/vw_service/server.py)，接入 [compose.yml](file://../../mikuinvidious/compose.yml)。
   - 采用微软研究院开源上下文多臂老虎机算法 `--cb_explore_adf --squarecb --gamma_scale 10 --gamma_exponent 0.5 --cb_type mtr --learning_rate 0.1 --l2 1e-5 --interactions ua`。
   - 按 `user_id` 独立加载与原子持久化模型文件 `/data/vw_models/user_{uid}.vw`，多账号严格隔离。
2. **4 级硬时效过滤与粗粒度防窄化特征**：
   - 新增 [taxonomy.py](file://../../mikuinvidious/python/miku/reco/taxonomy.py)，覆盖 B 站 13 个官方大类领域与强时效关键词/资讯分区检测。
   - **普通视频**：最长 `14 天`；**时效相关视频（新闻/日报/资讯/新番导视等）**：普通 UP 最长 `24 小时`，经常看的 UP（本地关注或跨日有效观看 `>= 3` 条）放宽至 `48 小时`；**曾看过的非长期 UP**：绝不翻推早于已看视频的老稿。
   - 只喂入大类、播放量分桶、新鲜度分桶、时长分桶等粗粒度特征，禁止标题词与细粒度 tag 进入 VW。
3. **上游新鲜池与反事实闭环**：
   - [recall.py](file://../../mikuinvidious/python/miku/reco/recall.py)：移除失效/陈旧源（`dynamic/region`、`precious`、`c4:rcmd`），切断 `vrelated` 灌入首页 `candidate_pool`（视频详情页右侧相关推荐继续保留）；仅保留 `popular`（1~12 页）、WBI `ranking/v2?rid=0`、`weekly` 及常看 UP 最新投稿轮询。
   - [store.py](file://../../mikuinvidious/python/miku/reco/store.py)、[ranker.py](file://../../mikuinvidious/python/miku/reco/ranker.py)、[home.py](file://../../mikuinvidious/python/miku/views/home.py) 与 [account_actions.js](file://../../mikuinvidious/static/themes/modern/js/account_actions.js)：新增 `bandit_slates` / `bandit_events` 无损日志表，接入前端 `IntersectionObserver`（`>=50%` 可见停留 `>=800ms`）真实曝光上报接口 `/api/recsys/impressions/visible`，实现点踩（`cost=+1.0`）、有效/深度观看（`cost=-0.6/-1.0`）与真实曝光未点（`cost=0.0`）在线闭环。

---

## 二、10,000 步工业仿真实验结果（[bench_vw_bandit.py](file://../../mikuinvidious/tools/bench_vw_bandit.py)）

- **9 项时效边界断言**：20h/25h 普通新闻、30h/49h 常看 UP 新番导视、10d/15d 普通视频、非长期 UP 老稿全部精确通过。
- **实验 A（抗单视频劫持）**：新账号仅看 1 条装机视频后连续刷新 20 屏（560 张卡），`tech_digital` 占比 `5.5%`（`31/560`），绝不刷屏。
- **实验 B（10,000 步在线 SquareCB 收敛）**：
  - `100` 步：偏爱大类占比 `18.0%`、娱乐点踩类 `6.0%`、平均 cost `-0.0380`
  - `1,000` 步：偏爱大类占比 `27.6%`、娱乐点踩类 `5.6%`、平均 cost `-0.0304`
  - `5,000` 步：偏爱大类占比 `57.2%`、娱乐点踩类 `1.6%`、平均 cost `-0.1544`
  - `10,000` 步：偏爱大类占比 `72.0%`、娱乐点踩类 `0.4%`、平均 cost `-0.2432`（显著优于随机基线 `-0.0015`）
- **实验 C（多账号严格隔离）**：`user 99901` 训练 10,000 步后，独立账号 `user 99902` 保持 `examples_trained=0`、13 个大类严格均匀分布（`0.0769`）。

---

## 三、真实浏览器端到端实测与截图（`https://bilibili.example.com`）

使用 Playwright 驱动真实无头 Chromium 访问线上地址并注册临时测试账号（测试后已注销清理，真实账号 `user_a` 与 `user_b` 零变动）：
1. **首屏推荐渲染**：`28` 张卡片全部唯一、无老视频、全部携带 `data-reco-event-id`。
2. **真实可见曝光追踪**：滚动停留后浏览器实际发出 `POST /api/recsys/impressions/visible` 返回 `200`（`marked: 8 + 16 = 24`）。
3. **「换一换」刷新**：返回全新 `28` 张卡片，与首屏重合数 `0`。
4. **「不感兴趣」反馈与在线训练**：点击后卡片立即隐藏并弹出撤销提示，`/api/recsys/feedback` 返回 `200`，`/api/recsys/status` 显示 `vw_ok: true`（`vw_version: 9.11.9`）、`vw_examples_trained: 2`、模型落盘 `863` bytes，再次刷新该视频已彻底排除。
5. **视频详情页**：侧边栏相关推荐链接数 `198`，老视频相关推荐正常保留。

![首屏推荐加载](./e2e_home_1.png)
![换一换刷新](./e2e_home_2_refreshed.png)
![点踩不感兴趣与提示](./e2e_home_3_dislike.png)
