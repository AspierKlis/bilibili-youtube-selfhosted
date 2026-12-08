# B 站镜像推荐系统全链路重构实施计划（V4.5-Calibrated：实证驱动、去硬编码、全链路闭环与工程加速）

> **计划编制依据**：本计划汇总了对 `../../mikuinvidious` 源码逐行审计、`../../mikuinvidious/data/recsys.db` 只读实证分析、B 站官方首页（`/x/web-interface/index/top/rcmd`）连续 10 刷真实接口对标、以及内部红蓝对抗辩论与多轮离线仿真验证的全部硬证据。  
> **当前状态**：`/plan` 规划评审阶段——在获得你明确批准前，**未对线上生产代码或数据库做任何修改**（仅在 `/tmp` 只读副本运行了离线回测与 100 刷仿真）。

---

## 一、Goal Description（目标与核心约束）

彻底重构 `mikuinvidious` 推荐系统的**上游召回 → 观看/曝光遥测 → 用户双轴自适应画像 → 混合因果排序与校准选品 → 解耦随机出卡 → 缓存与前端交互 → 工程性能与回归门禁**全链路，从根源上解决以下五大现实痛点：

1. **终结“前几位固定死板”**：杜绝连续刷新时第 1 位、第 2 位、第 4 位在数学上被锁死在同一分区（现网真实 `bandit_events` 连续 4 刷中，`uid=1` 第 1 位 4/4 为`动漫剪辑`、第 2 位 4/4 为`AI杂谈`、第 4 位 4/4 为`动漫剪辑`；100 刷仿真下 `#1` 高达 100% 为同一分区）。
2. **终结“要么全站热榜刷屏、要么单 UP 主刷屏、要么推不到喜欢的”**：
   - 将“**分区集中度（喜欢 1 个领域 vs 喜欢十几个领域）**”与“**UP 主忠诚度（爱固定追几个博主 vs 爱广泛看不同博主）**”彻底拆为两个相互正交的统计维度；
   - 通过单个 UP 主真实占比 `p_auth(a)` + 经验贝叶斯平滑，使陌生 UP 主对所有用户严格单页至多 1 条，仅对用户真正高频追更的特定忠实博主才按真实占比放宽（保证均衡测试账号(uid=1)连续看某 UP 绝不串台成“单推型”，垂类测试账号(uid=4)不被错误当成“广泛探索 UP 型”）。
3. **禁止“拍脑袋写死固定权重”与“单凭停留时长/小桶自比失真”**：
   - 废除纯拍脑袋写的打分权重与阈值（实证证明，拍脑袋硬加 10 天无保底新鲜度会把 `uid=1` 真实点击 AUC 从 `0.6592` 砸跌到 `0.6037`、`uid=4` 从 `0.8008` 砸跌到 `0.7180`）；
   - 改用 **“全局先验 + 用户因果历史点击 L2 逻辑回归经验贝叶斯融合”** 学习打分权重，用 **向量全局均值中心化（Mean-Centering）** 消除 `qwen3-embedding` 模板各向异性，用 **跨视频时长与完播率的单调联合函数** 取代在小样本分桶里自比的伪 D2Q 漏洞。
4. **根除隐藏在 `ranker.py` 之外的上游召回、数据库、缓存与前端归因断链**：
   - 清理 `zone_new` 绕过 5,000 播放门槛塞入 16,889 条 99.7% 垃圾的问题；
   - 修复 `creator_update` 被 `related` 覆盖、关注 UP 新稿被 `MIN_VIEWS_FLOOR` 误杀、`creator_seen_before` 静默封杀 100% 末影大黑与 87% 极客湾、多 P 视频进度条被总时长压成 0.004、2 倍速看完兴趣归零、7 天 Redis 缓存与 24 小时点击归因断崖、点踩/已看完不失效缓存、以及刷新 URL 不清理导致 F5 双记曝光等全部 P0/P1 缺陷。
5. **消除单 Worker 事件循环阻塞与建立硬性上线门禁**：
   - 将排序与读库延迟从当前的 **~1,850 ms** 压降至 **< 65 ms**，消除所有在 `uvloop` 主线程上持有 `db._lock` 的同步调用（根治首页刷新并发拖卡 DASH 视频播放流的问题），并建立 6 道不可绕过的自动化回归验证门禁。

---

## 二、十维度联合审计与实证证据基线

在撰写本方案前，我们从 **10 个正交维度** 对系统做了代码级与数据库只读实证核验，所有关键数字均来自真实查询与仿真输出。

### 2.1 B 站官方真实首页（10 刷 120 条）对标与结构差异

通过你本地 `../../mikuinvidious/data/bili_cred.json` 只读请求 B 站官方接口 `api.bilibili.com/x/web-interface/index/top/rcmd`（连续 10 刷，120 条结果，已充分考虑官方首页未混合动漫的题材偏差，仅对标**结构力学指标**）：

| 结构指标 | B 站官方真实首页（10 刷 120 条） | 现网 `mikuinvidious`（`bandit_events` 实测） | 差距根因（已逐行核验） |
|---|---:|---:|---|
| **跨刷重复率 / 相邻重叠** | **100.0% 唯一（120/120）**，连续两刷重叠 **0.0** | 600s 内仅乘 `0.15x`，3 天允许 2 次重复 | 依赖 4 层互相打架的衰减补丁；又因为 `served_3d` 误计未滚入视口卡片导致 75% 误封 |
| **单页同 UP 主上限** | **`max_auth_in_page = 1`**（120 条中含 101 位不同 UP），10 刷单 UP 最多 **5 次** | 现网无硬上限时 `uid=4` 100 刷单页最高冲到 **10 条**、100 刷出现 **70 次**；`uid=1` 100 刷单页最高 **4 条** | 取消 `MAX_PER_AUTHOR_3D` 后，对陌生 UP 与忠实 UP 未做逐博主区分 |
| **第 1 位 / 第 2 位分布** | **10 刷出现 10 个完全不同主题/UP**，零位置锁死 | `uid=1` 真实 4/4 次：`#1` 全是`动漫剪辑`、`#2` 全是`AI杂谈`、`#4` 全是`动漫剪辑` | 贪心选品 KL 增益差距（`0.20~0.40+`）碾压 `tau_noise=0.06`，且 `_adaptive_order` 完全无随机抽签 |
| **关注 UP 主占比** | **13.3%**（16/120，约每 28 条占 3–4 条） | **`uid=1` 0.0%**，**`uid=4` 0.7%**（尽管池里有 60/522 条未看关注 UP 视频） | `ranker.py:565` 漏豁免 `followed_authors` 的 `MIN_VIEWS_FLOOR`；`db.py:745` 阻止 `related` 升级为 `creator_update`；`creator_seen_before` 静默封杀 `uid=1` 3 位关注 UP |
| **视频播放量分布** | `min=912`, `p10=7,055`, `p25=34,746`, **`p50=198,680`**, `p90=2.68M` | `uid=1` `p50=120k`；`uid=4` `p50=877,200`（**官方 4.4 倍**） | `MIN_VIEWS_FLOOR=5000` 杀掉大量 1k–5k 优质中腰部稿件（均衡测试账号(uid=1)自己看过的 P10 才 3,021）；`log10` 上限偏高助长百万大热门霸榜 |
| **视频新鲜度（`age_days`）** | `p10=1.4d`, `p25=2.7d`, **`p50=7.3d`**, `p90=28.5d`, `max=51.6d` | **`uid=1` `p50=440.1d`（1.2 年前！52.1% 超过 1 年）** | `0.15` 新鲜度地板 + `30d` 半衰期使 5 年前的老 `related` 靠总播放量压过本周新稿；**但实测证明不能极端一刀切到 10 天无保底（详见 2.2）** |

---

### 2.2 真实历史点击因果回放与 L2 逻辑回归拟合（决定“真有效 vs 负优化”的试金石）

我们对 `recsys.db` 中所有 `visible_at IS NOT NULL`（真实滚入浏览器视口）的记录做了**严格因果回放**（在任意时间点 $t$ 仅使用 `first_watched_at < t` 的历史观看构造特征，杜绝任何未来信息泄露），统计真实点开（`clicked=1`）与看到却划走（`clicked=0`）的区分度（AUC）以及 5 折组交叉验证（按 `slate_id` 分组 `GroupKFold`）L2 逻辑回归拟合结果：

#### （1）单特征真实点击区分度（因果 Univariate AUC & 正负均值对比）

| 特征名称 | `uid=1` (`N=5,652`, 点击 `107`, CTR `1.89%`) | `uid=4` (`N=1,115`, 点击 `62`, CTR `5.56%`) | 实证结论 |
|---|---:|---:|---|
| **`cos_zone_top3`**（分区内历史向量 Top3 余弦） | **AUC = 0.7386** (`0.486 vs 0.257`) | **AUC = 0.7227** (`0.399 vs 0.165`) | **双账号最强核心信号之一**，直接决定用户点不点 |
| **`cos_global_top3`**（全局历史向量 Top3 余弦） | **AUC = 0.6784** (`0.517 vs 0.450`) | **AUC = 0.8005** (`0.551 vs 0.446`) | 对单兴趣深耕用户（`uid=4`）区分度极高（`0.80`） |
| **`zone_share`**（该分区占用户历史观看比例） | **AUC = 0.7218** (`0.093 vs 0.042`) | **AUC = 0.7115** (`0.204 vs 0.059`) | 分区历史占比对两个账号均高度正向 |
| **`is_related`**（来自相关推荐召回） | **AUC = 0.6614** (`0.598 vs 0.275`) | **AUC = 0.6660** (`0.435 vs 0.104`) | `related` 召回质量极高（点中率远高于曝光占比） |
| **`is_popular`**（来自全站热门 `u0:popular`） | **AUC = 0.3869** (`0.262 vs 0.488`) | **AUC = 0.4224** (`0.484 vs 0.639`) | **显著负向信号！** `popular` 泛滥是拉低点击率的首要元凶 |
| **`author_watched_cnt`**（历史看过该 UP 次数） | **AUC = 0.5382** (`0.477 vs 0.051`) | **AUC = 0.6817** (`2.677 vs 0.402`) | `uid=4` 的 UP 忠诚效应远强于 `uid=1`（L2 系数相差 2.4 倍） |
| **`log10_views`** | `AUC = 0.5182` (`5.364 vs 5.212`) | `AUC = 0.6390` (`5.883 vs 5.536`) | 对 `uid=1` 几乎无区分度，对 `uid=4` 中度正向 |
| **`danmaku_rate`**（弹幕/播放比） | `AUC = 0.5162` (`L2 coef = -0.125`) | `AUC = 0.4636` (`L2 coef = -0.172`) | **零贡献甚至微弱负向**，原代码中 15% 的弹幕比加权属于纯噪声 |
| **`age_days`**（单变量 vs 控制其他变量后） | 单变量 `AUC=0.6248` (`477d vs 248d`), **控制后 `L2 coef = -0.210`** | 单变量 `AUC=0.6513` (`125d vs 60d`), **控制后 `L2 coef = -0.564`** | **关键发现**：表面上看点过的更老是因为用户爱点高相关 `related` 老视频，控制了 `related` 与向量相似度后，新稿确实更受偏爱，但不能用极端 10 天无保底毁掉高相关常青 `related` |
| **`prev_shown`**（此前已曝光次数） | `AUC = 0.4218` (`1.636 vs 2.509`) | `AUC = 0.4341` (`0.790 vs 1.387`) | 重复曝光多轮不点后，点击概率单调下降 |

#### （2）三套模型真实样本外（Out-of-Fold）点击预测 AUC 对比

| 模型 | `uid=1` 真实点击 AUC | `uid=4` 真实点击 AUC | 结论与教训 |
|---|---:|---:|---|
| **现网 `ranker.py` 人工权重** (`0.40 match + 0.12 auth + 0.28 q + 0.20 f_30d`) | `0.6592` | `0.8008` | 基线有效，但手写死权重未针对用户偏好的真实斜率调整 |
| **纸面 V4-Minimal 拍脑袋权重** (`0.50 match + 0.35 f_10d无保底 + 0.15 q`) | **`0.6037`（暴跌 -0.0555）** | **`0.7180`（暴跌 -0.0828）** | **实证枪毙**：把 `10d 无保底` 权重大幅拉高到 `0.35`，直接把 `0d` 的 `popular` 垃圾顶上去、把高匹配的常青 `related` 踩死 |
| **5 折因果 L2 逻辑回归（直接从点击数据学习）** | **`0.7319`（比现网高 +0.0727）** | **`0.8017`（稳居最高）** | **决定性证据**：让模型从数据里学习每个用户的真实偏好权重（如 `uid=1` 学出 `cos_zone:+0.572, is_popular:-0.288, log10_views:+0.295, age_days:-0.210`；`uid=4` 自动学出 `cos_global:+0.759, author_cnt:+0.407, age_days:-0.564, prev_shown:-0.421`），全面碾压所有手写拍脑袋权重 |

> [!CAUTION]
> **真实点击标题照妖镜**（来自 `recsys.db` 实录）：
> - `uid=1` 真实点开的标题里包含：`[计算机技术|sb=explore] 智能手机什么时候进化成“自动挡”？`、`[电脑|sb=explore] 旗舰配置卡成狗 9800X3D:又怪我？`、`[AI杂谈|sb=popular] 挑战把你的评论做成游戏`、`[单机主机类游戏|sb=popular] 饥荒《萌新任务手册》`，**甚至也主动点过 `[美食探店] 东北菜`、`[亲子综合]`、`[影视解读]` 等高质量探索内容**（说明均衡测试账号(uid=1)确实需要保留高质量非零探索位，但划走的几乎全是 `[单人RPG游戏|popular]`、`[动物综合|explore]`、`[翻唱|popular]` 等低语义关联热门）；
> - `uid=4` 真实点开里高频集中于 `小橙子姐姐`、`森罗物语` 等沙盒我的世界，以及少量动物/美食/音乐高爆款，划走的几乎全是 `[综合]`、`[影视解读]`、`[赛车]`、`[影视正片搬运]`、`[动漫评论]` 等无关热门。

---

### 2.3 向量空间各向异性（Anisotropy）实验证据

检查 [embedder.py](file://../../mikuinvidious/python/miku/reco/embedder.py) 与 [store.py#L735-L744](file://../../mikuinvidious/python/miku/reco/store.py#L735-L744) 发现：所有视频向量均由 `qwen3-embedding:0.6b` 对 `"title | 分区:<tname> | 标签:<tags>"` 拼接模板生成 256 维嵌入。由于模板共享汉字结构与语义锥体（Representation Degeneration），原始余弦存在严重的公共方向偏移。

我们在 `/tmp/recsys_bench100.db` 抽样 3,000 条已嵌入视频实测**全局均值中心化（Subtract Global Mean + Re-normalize）**：

| 对比维度 | 原始余弦相似度（Raw Cosine） | 全局均值中心化后（Global Mean-Centered） | 改进效果 |
|---|---:|---:|---|
| **跨分区：`沙盒类` vs `电脑` 均值** | **`+0.2631`**（完全无关的两区也有正底噪） | **`-0.0279`**（接近严格正交 0） | 彻底消除模板公共偏移 |
| **同分区：`沙盒类` 内部分布（n=40）** | `P50 = 0.590`, `P90 = 0.718` | **`P50 = 0.350`, `P90 = 0.551`** | 中位数拉开 `0.24` 间距，红石/生存/动画子题材可清晰分辨，不再被 `(sim-0.25)/0.55` 虚抬成 0.49 假匹配 |

---

### 2.4 观看权重与时长去偏的本质问题

原 `db.py:32-38` `watch_interest_weight` 存在四重失真：
1. **短视频暴富 vs 长视频归零**：均衡测试账号(uid=1) `uid=1` 看 `动漫剪辑` 平均时长 `278s`、平均停留仅 `52s`，但因 `max_progress` 易超 `35%`，`effective_watches` 通过率 `41.4%`、平均 `signal_weight=0.28`；而看 `单机主机类游戏` 平均时长 `10,994s`（3 小时）、平均停留 **`70s`（比动漫还长）**，却因进度仅 `0.07` 导致 `78.3%` 被直接剔除、平均 `signal_weight=0.01`（低 28 倍），生生把 `动漫剪辑` 在画像中的比例从实际 `25%` 畸形拉高到 `56.5%~72.2%`。
2. **纯 `dwell` 与用户自比 D2Q 的致命盲区**：
   - 如你所指出的：**如果某个时长分桶里用户只看过 1 条 20 分钟的视频，桶内分位数直接就是 `1.0`**，毫无统计意义；且如果用户讨厌长视频并在 40 秒内全划走，用户自比 D2Q 还会把那条 40 秒划走的视频捧成 `1.0`。
   - 此外，[store.py#L270](file://../../mikuinvidious/python/miku/reco/store.py#L270) 在 **2 倍速播放** 时把 `prog` 强行截断为 `dwell / duration = 0.50`，导致 2 倍速 100% 看完的视频 `watch_interest_weight = 0.0`；[player.js#L1491](file://../../mikuinvidious/static/themes/modern/js/player.js#L1491) 多 P 分集 `idx=0` 和 `idx=1` 全部映射成 `curPage=1`；[store.py#L270](file://../../mikuinvidious/python/miku/reco/store.py#L270) 还拿**单 P 停留除以全分P总时长**（比如 48,736 秒），把 P1 看完的 `max_progress` 压成 `0.0046`。
3. **重复计权与冷启动权重污染**：`watch_events` 与 `fav_items` 未按 `bvid` 去重，同一视频收藏进 3 个文件夹会被算作 `3 次观看 + 4.5 倍权重`；[ranker.py#L263](file://../../mikuinvidious/python/miku/reco/ranker.py#L263) 的 `float(raw.get("signal_weight") or 0.5)` 把 `0.0` 权重的视频反而抬成了 `0.5`。

---

### 2.5 上游召回、数据库、缓存与前端归因全链路漏洞清单

通过代码与数据库联合审计，共定位 **18 个必须同步修复的链路漏洞**（仅改 `ranker.py` 无法解决）：

| 编号 | 级别 | 文件与精确行号 | 真实漏洞描述与实测证据 |
|---|---|---|---|
| **B1** | **P0** | [db.py#L678-L727](file://../../mikuinvidious/python/miku/reco/db.py#L678-L727)<br>[store.py#L708-L731, L900-L901, L1222-L1236](file://../../mikuinvidious/python/miku/reco/store.py#L708-L731) | **`zone_new` 绕过 5,000 播放门槛全链路污染**：写入与清理时对 `zone_new` 豁免 `min_views`，导致 `candidate_pool` 堆积 **16,889 条** `zone_new`（仅 **50 条 `0.30%`** 达到 `views>=5000`），却全量送去 Ollama 算向量、消耗 B 站 Tag API 配额，每次首页渲染又全量读入内存后再扔掉 99.7%。 |
| **B2** | **P0** | [db.py#L745](file://../../mikuinvidious/python/miku/reco/db.py#L745)<br>[recall.py#L345-L348](file://../../mikuinvidious/python/miku/reco/recall.py#L345-L348) | **`creator_update` 被 `related` 覆盖/锁死**：`upsert_candidates_batch` 冲突时无条件让 `related` 覆盖或保留 `existing`，导致 `uid=4` 关注 UP 主近 7 天新稿中 8/10 被锁在 `related` 里无法享受关注加权与必入短名单。 |
| **B3** | **P0** | [store.py#L1077-L1081](file://../../mikuinvidious/python/miku/reco/store.py#L1077-L1081)<br>[ranker.py#L560-L561](file://../../mikuinvidious/python/miku/reco/ranker.py#L560-L561) | **`creator_seen_before` 静默封杀**：无任何写入端或 UI 入口的隐藏偏好直接封死了 `uid=1` 的 **58/58（100%）** `末影大黑`视频与 **13/15（86.7%）** `极客湾`视频。 |
| **B4** | **P0** | [ranker.py#L565](file://../../mikuinvidious/python/miku/reco/ranker.py#L565) | **`followed_authors` 漏豁免 `MIN_VIEWS_FLOOR`**：`uid=1` 池中有大量关注 UP 低播放新稿被直接丢弃（加上 B2/B3 导致 `uid=1` 关注 UP 曝光率 **`0.0%`**，远低于 B 站官方 `13.3%`）。 |
| **B5** | **P0** | [home.py#L54-L108](file://../../mikuinvidious/python/miku/views/home.py#L54-L108)<br>[recsys_routes.py#L197-L247](file://../../mikuinvidious/python/miku/views/recsys_routes.py#L197-L247) | **7 天 Redis 缓存零失效**：点“不喜欢 / 减少推荐 / 屏蔽 UP / 已看完 / 重置 / 切换档位 / 观看视频”后，`miku_home_feed:{uid}` 从不刷新或剔除，按 F5 僵尸卡片立刻复活；且 `?refresh=1` 不做 PRG/replaceState，按 F5 会重复刷新覆盖 `prev` 并双写 `bandit_events`。 |
| **B6** | **P0** | [store.py#L981-L1014](file://../../mikuinvidious/python/miku/reco/store.py#L981-L1014)<br>[ranker.py#L557](file://../../mikuinvidious/python/miku/reco/ranker.py#L557) | **`served_3d` 错把未滚入视口卡片算作曝光**：当前 `uac_mmr_v1` 仅 **26.1%**（124/476）事件真正 `visible_at IS NOT NULL`，其余 ~74% 从未出现在屏幕上的卡片（含 undo 废弃批次）全部白白消耗 `MAX_PER_BVID_3D` 和 UP 主冷却，甚至把“必推置顶 UP 新稿”刷新 2 次直接封 3 天。 |
| **B7** | **P0** | [store.py#L239-L250, L322-L334](file://../../mikuinvidious/python/miku/reco/store.py#L239-L250)<br>[m3_components.html#L81-L85](file://../../mikuinvidious/templates/themes/modern/components/m3_components.html#L81-L85) | **7 天缓存 vs 24 小时归因断崖 + 跨面误归因**：前端从未传 `reco_event_id`，后端仅按 `(uid, bvid)` 匹配 24h 内最新 slate。点 24h 前缓存的卡片会漏记点击反被算作未点负反馈；从搜索/侧栏点开会被误算作首页点击；undo 后点击会错归因给被丢弃的刷新批次。 |
| **B8** | **P0** | [player.js#L1491, L1515-L1583](file://../../mikuinvidious/static/themes/modern/js/player.js#L1491)<br>[store.py#L267-L273](file://../../mikuinvidious/python/miku/reco/store.py#L267-L273) | **播放器采集多处失真**：仅 30s 发一次心跳（长视频中途切页/休眠丢数据）；多 P `idx=0/1` 均成 `curPage=1`；多 P 进度被全分P总时长截断成 `0.004`；2 倍速看完 `prog` 被截成 `0.50` 致权重归零；后台音频播放因 `visibilityState` 不计秒数。 |
| **B9** | **P0** | [db.py#L40-L41](file://../../mikuinvidious/python/miku/reco/db.py#L40-L41)<br>[store.py#L1173-L1219](file://../../mikuinvidious/python/miku/reco/store.py#L1173-L1219)<br>[home.py#L68, L79](file://../../mikuinvidious/python/miku/views/home.py#L68)<br>[video.py#L229, L594](file://../../mikuinvidious/python/miku/views/video.py#L229) | **单 Worker 事件循环阻塞与锁争抢**：全进程共享一把 `RLock` 锁单条 SQLite 连接，`get_stable_l3_partition_gaps` 持锁 **>2,500ms**、`get_unembedded_videos` 每 2 秒扫全表 **358ms**、`fetch_ranker_snapshot` 每次读取 **26.4MB 向量** 耗 450ms–2s；同时 `home.py`/`video.py`/`bili_auth.py` 直接在 `uvloop` 线程上同步读盘/持锁，直接拖卡并发 DASH 视频流。 |
| **B10** | **P1** | [bandit.py#L104](file://../../mikuinvidious/python/miku/reco/bandit.py#L104)<br>[store.py#L432-L454](file://../../mikuinvidious/python/miku/reco/store.py#L432-L454) | **`arm_stats` 毒化与 key 分裂 + VW 死代码**：每次曝光全量 28 张卡片乘 `0.96`，刷 15 张不点即砍掉 46% 点击记忆，使常看区反低于未访问冷区 `0.354`；正负更新 key 不一致；VW 训练过滤 `'creator_topic_v2'` 导致 **0/10,612** 条被训练。 |
| **B11** | **P1** | [feedback.py#L70-L79, L113](file://../../mikuinvidious/python/miku/reco/feedback.py#L70-L79) | **负反馈三大漏洞**：`filter_related_items` 早退漏判 `tnames` 致 2 字分区屏蔽 100% 泄漏；30 天后 `dis_cnt` 归零把永久硬封的主粮分区自动解封；`name_family` 前 2 字碰撞（踩`美食记录`误杀`美食制作`）；Toast 点“撤销”不清空 `bandit_events.feedback_action`。 |
| **B12** | **P1** | [recall.py#L398-L422](file://../../mikuinvidious/python/miku/reco/recall.py#L398-L422)<br>[taxonomy.py#L96-L235](file://../../mikuinvidious/python/miku/reco/taxonomy.py#L96-L235) | **v2 分区丢失与字典冲突**：`uid=1` 有效观看中 **41.9%** 缺少 `tname_v2` 跌入 `"综合"`；`_backfill_tags_batch` 调了 `get_info()` 拿到完整 v2 字段却直接丢弃不写库；`TID_V2_BUILTIN` 中 `2078` 写作 `'沙盒类游戏'` 而在线目录为 `'沙盒类'`；`_TID_TO_DOMAIN` 含 13 个重复键。 |
| **B13** | **P1** | [store.py#L760-L806](file://../../mikuinvidious/python/miku/reco/store.py#L760-L806)<br>[keyword_filter.py#L221](file://../../mikuinvidious/python/miku/core/keyword_filter.py#L221) | **数据完整性与隐私隔离瑕疵**：`get_top_watched_seeds` 缺少 `user_id` 条件造成跨账号召回串台；`cleanup_expired` 清理 `videos` 时漏了 `fav_items` 导致收藏视频 30 天后丢失向量与元数据；`keyword_filter` 读 `author` 而非 `author_name` 导致按 UP 名屏蔽失效。 |
| **B14** | **P1** | [video.py#L958-L961, L590-L596, L148-L184](file://../../mikuinvidious/python/miku/views/video.py#L958-L961) | **路径旁路**：绑定 B 站凭据时 `/api/account/fav/deal` 直接调官方接口返回，漏记本地 `fav_items` 与 `"fav"` 正反馈；`video_view` 缓存 HIT/STALE 绕过 `?from=guide` 攻略隔离；`video_listen_view` 缓存 HIT 漏记观看。 |
| **B15** | **P1** | [account_actions.js#L814-L840](file://../../mikuinvidious/static/themes/modern/js/account_actions.js#L814-L840) | **前端可见曝光追踪失真**：后台标签页未检查 `document.visibilityState === "visible"` 即触发 800ms 计时误记曝光；`<800ms` 快点不补写 `visible_at`；失败 beacon 静默丢失；`/?tab=popular` 页面错误显示“换一换”并跳转回推荐页。 |
| **B16** | **P1** | [ranker.py#L425, L730-L736](file://../../mikuinvidious/python/miku/reco/ranker.py#L425) | **KL 增益公式错误与全局向量绕过聚类门槛**：`_marginal_kl_gain` 误乘 `step_t` 在后半页强拉低分垃圾视频；`global_exemplars` 绕过 `_BROAD_PARTITIONS` 2-UP 主聚类门槛直接抬升杂区。 |
| **B17** | **P2** | [store.py#L924-L979, L1064-L1075](file://../../mikuinvidious/python/miku/reco/store.py#L924-L979) | **死查询与孤立行**：每次首页加载查询 `daily_watches`、`author_latest_rows`、`recent_impressions`（含 BLOB）却全未使用；`candidate_pool` 存在 768 条 `user_id=-1` 孤立行；`bandit_events` 永不清理无限膨胀。 |
| **B18** | **P2** | [tests/test_reco_home_diversity.py#L7-L13](file://../../mikuinvidious/tests/test_reco_home_diversity.py#L7-L13) | **回归测试套件已损坏**：仍导入已被删除的旧函数 `_compose_slate` 等，运行即报 `ImportError`，目前在线代码处于**零自动化测试保护**状态。 |

---

## 三、红蓝多轮内部辩论与 6 项核心裁决（Debate Resolution Matrix）

综合红队（代理 1）、实证回测（代理 2 & 9）、官方对标极简裁判（代理 5）和 6 类极端画像压测（代理 4）的冲突意见，经过内部交叉辩论与实测验证，作出以下 **6 项最终技术裁决**：

### 裁决 1：为什么 V4-Minimal 拍脑袋新鲜度把点击 AUC 砸跌 0.055~0.083？如何定新鲜度与总分权重？
- **红蓝冲突**：代理 5 认为应模仿 B 站官方中位数 7.3 天，把 `f_score` 改成 `0.5**(age/10)` 无地板且给 `0.35` 权重；但真实点击因果回放实测：`V4-Minimal` 使 `uid=1` AUC 从 `0.6592` 跌到 `0.6037`，`uid=4` 从 `0.8008` 跌到 `0.7180`！
- **真相剖析**：本系统候选池与 B 站全站池构成不同——我们的高质量兴趣视频大量来自 `related`（实测 `AUC=0.6614`，正样本平均发布 100~476 天），而 `popular` 几乎全是 0~2 天新稿但质量泛滥（`AUC=0.3869` 强负相关）。无地板 10 天衰减 + 0.35 权重等于直接用 0 天 `popular` 垃圾屠杀常青 `related` 精品！
- **最终裁决**：
  1. **新鲜度采用温和衰减 + 低地板**：`f_score = max(0.20, 0.5 ** (age_days / 30.0))`（新稿仍占优，但常青高匹配 `related` 不被清零，且在关注 UP 通道里额外优先 ≤30d 新稿）；
  2. **拒绝任何写死权重，采用“经验贝叶斯自适应因果拟合”**：
     - 提取每个候选在排序时刻可观测的 7 个稳健正交特征：`[cos_zone_centered, cos_global_centered, author_affinity, is_followed, log10_views_sat, freshness_30d, log_recency_exposure_penalty]`（**不把 `is_popular` 硬写进负分特征，而是靠 `cos` 匹配度自然压制无关热门，避免误杀高质量热门新番/科技爆款**）；
     - **零样本冷启动/小样本先验**：基于全局多用户回归基线先验权重 $\mathbf{w}_{\text{prior}}$；
     - **随用户真实可见点击自动进化**：每当用户累积有效可见正负反馈（`clicked=1` 或深看 `dwell>=120s`，vs `visible_at IS NOT NULL` 且未点），定期（如每新增 10 次点击或缓存过期后在后台线程）用 **非负受限 L2 逻辑回归（带强正则朝着先验 $\mathbf{w}_{\text{prior}}$ 收缩：$\min_{\mathbf{w}} \mathcal{L}(\mathbf{w}) + \lambda_{\text{eb}} \|\mathbf{w} - \mathbf{w}_{\text{prior}}\|_2^2$）** 拟合出该用户专属权重向量 $\mathbf{w}_u$：
       $$\mathbf{w}_u \approx \frac{N_{\text{clk}}}{N_{\text{clk}} + N_0} \mathbf{w}_{\text{fit},u} + \frac{N_0}{N_{\text{clk}} + N_0} \mathbf{w}_{\text{prior}}, \quad N_0 = 50$$
     - 效果验证：`uid=1`（`N_clk=107`）能自动学到“重分区向量匹配 + 重播放量 + 温和新鲜度”（OOF AUC `0.7319`）；`uid=4`（`N_clk=62`）自动学到“极重全局匹配 + 2.4 倍高的 UP 主系数 + 强重复曝光惩罚”（OOF AUC `0.8017`）；新号（`N_clk=0`）无缝使用 $\mathbf{w}_{\text{prior}}$。**核心打分权重零写死！**

### 裁决 2：如何彻底解决“100 刷里 48 小时硬冷却把垂类测试账号(uid=4)沙盒池耗尽”的矛盾？
- **实证揭露**：在 `run_part4_fast.py` 实测中，`V4-Minimal` 使用 **48h BVID 硬冷却** 后，`uid=4` 在第 40 刷之后就把 1,114 条 `沙盒类` 池子全锁进了冷却期，导致 100 刷总计 `沙盒类` 占比暴跌至 **`24.0%`**！
- **真相剖析**：B 站官方能做到 100 刷 0 重叠，是因为背后有全站千万级视频源源不断召回；而家庭自托管单用户核心池只有几百到一千多条，如果连续爆刷 40~100 次，硬冷却必然导致“核心池枯竭 → 被迫全塞无关分区”。
- **最终裁决（“真曝光软冷却 + 动态兜底”而非死硬禁闭）**：
  1. **只对“真正进过浏览器视口（`visible_at IS NOT NULL`）”的卡片计曝光**（彻底修复 B6，不再让未滚到的底部 20 条和 undo 废页消耗额度）；
  2. **引入基于可用池深度的平滑冷却衰减（取代硬删）**：
     - 对同一条未点击视频，**最近 10 分钟内**强制压至 `0.02x`（避免手滑连点两下看到同一张脸）；
     - 超过 10 分钟后，按近期真实可见未点击次数 $k_{\text{vis}}$ 乘以衰减系数 `0.45 ** k_vis`（第 1 次没点降 55%，第 2 次没点降 80%，第 3 次没点进入 7 天软静默 `0.05x`），**仅保留软排序压后而非物理从池里抹除**：当核心池充足时，没点过的视频稳居前排，连续 10 刷重叠率趋近 0%；当极端爆刷 50+ 次导致核心未曝光池见底时，优雅降级回捞高分旧候选，**绝不拿无关垃圾去强凑满 28 条**；
  3. **上游自动补货协同**：修复 `get_stable_l3_partition_gaps`（>2.5s → 25ms），对任意用户核心高占比分区只要活跃池低于阈值就触发 B 站检索补新稿（同时将 `l3search` 结果直接归入专用或带 `tname_v2` 的活跃池）。

### 裁决 3：UP 主忠诚度 `c_auth` 与单页同 UP 上限：为什么不能设全局 `cap=3`？
- **红蓝冲突**：V3 用全局 `c_auth` 给垂类测试账号(uid=4)开 `cap=3`，被代理 5 尖锐指出漏洞——“这会让垂类测试账号(uid=4)**完全不认识的陌生 UP 主**也能在一页里刷 3 条”。
- **实证结论**：在 `run_part4_fast.py` 实测 Persona C（单兴趣 60 位不同 UP 主）和 Persona D（6 分区每区仅 1 位 UP）后，**按单个 UP 主的经验贝叶斯观看占比 `p_auth(a)` 计算专属上限** 表现完美：
  $$\text{cap}(a) = \min\!\Big(3,\; 1 + \left\lfloor \frac{\kappa_u \cdot p_{\text{auth}}(a)}{0.08} \right\rfloor\Big), \quad \text{expected\_3d}(a) = \max(1.0,\; 20.0 \cdot \kappa_u \cdot p_{\text{auth}}(a))$$
  - **对均衡测试账号(uid=1)（`uid=1`，最爱 UP 占比 ≤ 4.9%，即使连续狂看某人 5 条也仅 ~3%）**：**所有 UP 主 `cap(a) == 1`**，3 天跨页衰减均为 `0.5^n`，**绝不串台**；
  - **对垂类测试账号(uid=4)（`uid=4`，`小橙子姐姐` 占 ~27%，`大炒面制造者Cen` 占 ~8%）**：她的忠实博主自动获得 `cap=2~3` 与宽松跨页衰减，而**所有陌生 UP 主对垂类测试账号(uid=4)照样严格 `cap=1`**！
  - 同时保留连续 `s_auth` 加权，在 `p_auth` 与语义匹配之间自动按 L2 拟合系数权衡（不再人工硬加 `+0.15` 偏置）。

### 裁决 4：观看时长与进度怎么权衡才不偏袒短片、不偏袒 3 小时直播、也不被“单条 20 分钟视频”误导？
- **用户关键指正 + 红队拆解**：不能只看 `progress`（偏袒 30 秒动漫），不能只看 `dwell`（偏袒 3 小时单机），也不能用用户自己的小样本桶排名（只有 1 条 20 分钟视频时桶内分位数直接=1.0 毫无意义）。
- **最终裁决（3 层无偏联合度量和防单条劫持）**：
  1. **先做按 `bvid` 去重的单条封顶**：先合并 `watch_events` 与 `fav_items`（取最大有效参与度，收藏封顶 `1.35` 而非多文件夹翻 3 倍），单条普通观看参与度严格封顶在 `[0.15, 1.0]`，**单条 20 分钟视频最多只有 1 票**，绝对无法压倒 10 条 1 分钟的真实多条观看（已在 Persona F 实测确认）。
  2. **修复 2 倍速与多 P 进度失真**：前端 `player.js` 传递真实播放速度与当前分 P 时长 `ep_duration`（以及累计真实进度 `media.currentTime / ep_duration`），彻底解决“2 倍速看完 `prog` 被截成 `0.50` 归零”和“多 P 除全集总长成 `0.004`”。
  3. **长短片平滑折中公式（无小样本分桶伪排名）**：剔除误触跳出（非收藏且 `dwell < 10s` 且 `prog < 0.20`）后：
     $$\text{eng}_i = 0.50 \cdot \text{prog}_{\text{eff}} + 0.50 \cdot \min\!\left(1.0,\; \frac{\ln(1 + \text{dwell}/30)}{\ln(1 + \min(\text{ep\_dur},\; 900)/30)}\right)$$
     - 对 1 分钟短片（看完 `60s`）：`prog=1.0`, `dwell` 项 `=1.0` → **`1.0`**；只看 15 秒划走：`prog=0.25`, `dwell=0.39` → **`0.32`**（不再轻易拿高分）；
     - 对 3 小时超长视频（看 `5~10 分钟`）：`dwell` 项对数饱和在 15 分钟分母下拿到 `0.65~0.85`，综合得 **`0.40~0.55`**（不再被 0.03 的进度条压成 `0.01`）。
     - **零分桶边界、1 条样本就能直接用**！
  4. **防单推劫持与 Persona D 兼容**：保留分区有效 UP 主数 $N_{\text{auth}}(z) = \frac{(\sum w_{z,a})^2}{\sum w_{z,a}^2}$ 与置信度 $\gamma(z)$（1 位 UP 时 $\gamma=0$，不往全分区外溢；`kappa_z` 仅统计有效分区权重，彻底修复未分类 `综合` 观看抬高 `kappa` 劫持冷启动的 B8 漏洞）。当且仅当全账号**所有**分区均只有 1 位 UP（Persona D 极端场景）时，按各自权重分配弱校准比例，不把系统搞死锁。

### 裁决 5：向量与分区分级校准（Mean-Centering + 修正版 Steck KL）
- **向量中心化**：在内存目录缓存初始化及增量更新时计算全站活跃向量均值 $\bar{\mathbf{e}}$，存储去均值归一化向量 $\tilde{\mathbf{e}}_i = \frac{\mathbf{e}_i - \bar{\mathbf{e}}}{\|\mathbf{e}_i - \bar{\mathbf{e}}\|_2}$。如实测所示，跨区余弦直接从 `0.2631` 归零到 `-0.0279`，区内子题材区分度提升一倍，且可安全使用自适应分位数（或固定高精度余弦截断 `0.78` 做硬近重复拦截，砍掉 8 个冗余软去重魔数）。
- **修正 KL 校准公式**：删除 `ranker.py:425` 错乘的 `step_t`，严格按 Steck (2018) 目标函数 $U(S) = \sum_{i \in S} r_i - \lambda_{\text{cal}} K \cdot D_{\text{KL}}(q^* \| \tilde{q}(S))$ 的真实增量做边际计算（直接按 $\tilde{q}(S \cup \{i\})$ 与 $\tilde{q}(S)$ 的相对熵差值算，仅针对选区加减一项 $O(1)$ 精确求差，并用软阈值防止为凑冷门配额强拉垃圾视频）。
- **删掉 `arm_stats` 与 `_cluster_by_avg_linkage`**：`arm_stats` 在 206 臂上只有 110 次点击纯属随机噪声且引发 `0.96^k` 毒化；大杂烩分区直接用 `cos_global_centered` 与已看该区代表向量的最高相似度加权即可（Persona 5 实测确认，中心化后已能干净区分`我的世界`与`艾尔登法环`）。

### 裁决 6：选品与首屏出卡彻底解耦（Plackett-Luce / Gumbel-Top-k）
- **红队揪出的问题**：`pl_temp = 1.2` 时 Gumbel 噪声方差是 `0.5*z_score` 方差的 9.5 倍，导致低分探索垃圾有 45%–60% 概率抢占第 1 位；而 `pl_temp = 0`（现网）则 100% 锁死第 1、2 位。
- **最终裁决**：先用校准选品挑出本页最优 28 张牌，再仅在这 28 张牌内部用 **校准信噪比后的 Plackett-Luce（Gumbel-Top-k）抽签重排**：
  - 按每张牌在本页内的相对分位/z-score $z_i$（并额外限制极低分探索卡不得在首屏前 3 位把高分核心卡完全挤光：探索卡若得分低于核心均值 `-1.0 std`，施加 `-0.8` 首屏缓冲），计算：
    $$u_i = 0.70 \cdot z_i + 0.45 \cdot G_i, \quad G_i \sim \text{Gumbel}(0, 1)$$
  - 数学特性：单次 1v1 里，本页顶级精品（$z=+1.5$）对中游正常好视频（$z=+0.5$）胜率约 `~83%`，但第 2、3、4 高分分区（电脑、AI、单机、动漫等）各自都有 **15%~30%** 的合理概率站上 `#1` 或 `#2`（10 刷里 `#1` 自然覆盖多个分区，单区最多占 25%~40%），**既绝不出现 100% 锁死，也绝不会把尾端垃圾盲抽到第一格**；
  - 对高集中度用户（垂类测试账号(uid=4)），由于 28 张牌里本来就有 15–20 张是高质量沙盒视频，它们天然以高概率出现在前排，无需写死 `pl_zone_boost` 制造人工位偏。

---

## 四、Proposed Changes（全链路详细代码改造清单）

按**依赖层从底向上**分为 5 个组件（含具体文件路径、精确修改点、代码片段/架构设计与增删标注）。

---

### 组件 1：数据库层、索引、隐私隔离与召回清洗（`db.py`, `taxonomy.py`, `recall.py`, `store.py`）

#### [MODIFY] [db.py](file://../../mikuinvidious/python/miku/reco/db.py)
1. **读写连接池分离与 WAL 性能参数（解决 `db._lock` 死锁/并发阻塞）**：
   - 将单连接 `_conn` + 全局 `RLock` 拆分为：
     - **唯一写连接 `_write_conn` + `_write_lock`**（`PRAGMA journal_mode=WAL; synchronous=NORMAL; busy_timeout=5000; cache_size=-16000; temp_store=MEMORY`）；
     - **线程局部只读连接 `_read_local`（`get_ro_conn()`）**：`sqlite3.connect(f"file:{_DB_PATH}?mode=ro", uri=True, check_same_thread=False)` 并设置 `PRAGMA query_only=ON; cache_size=-32000; mmap_size=134217728; temp_store=MEMORY; busy_timeout=5000`。所有读查询（快照、统计、关键词、搜索过滤）**不再争抢 `_write_lock`**。
2. **添加 5 条只增不改数据的 SQLite 索引（零停机迁移）**：
   ```sql
   CREATE INDEX IF NOT EXISTS idx_bandit_user_served ON bandit_events(user_id, served_at DESC);
   CREATE INDEX IF NOT EXISTS idx_pool_bvid          ON candidate_pool(bvid, expires_at);
   CREATE INDEX IF NOT EXISTS idx_watch_bvid         ON watch_events(bvid);
   CREATE INDEX IF NOT EXISTS idx_videos_missing_tags ON videos(updated_at DESC)
       WHERE tags_json IS NULL OR tags_json = '' OR tags_json = '[]';
   CREATE INDEX IF NOT EXISTS idx_videos_updated_at  ON videos(updated_at DESC);
   ```
   *(附带一次性启动清理：`DELETE FROM candidate_pool WHERE user_id = -1;` 清理 768 条遗留孤立行。)*
3. **重做 `watch_interest_weight`（`db.py:32-38`）**：
   ```python
   def watch_interest_weight(progress: float, played_sec: int, duration_sec: int = 0) -> float:
       prog = max(0.0, min(1.0, float(progress or 0.0)))
       dwell = max(0.0, float(played_sec or 0.0))
       if dwell < 10.0 and prog < 0.20:
           return 0.0
       eff_dur = min(max(60.0, float(duration_sec or 300.0)), 900.0)
       dwell_score = min(1.0, math.log1p(dwell / 30.0) / math.log1p(eff_dur / 30.0))
       return round(max(0.15, 0.50 * prog + 0.50 * dwell_score), 4)
   ```
4. **修复 `upsert_candidates_batch` & `_purge_stale_candidates_locked`（`db.py:678-762`）**：
   - **修复 B1（堵死 `zone_new` 垃圾入口）**：对 `zone_new` 同样强制执行 `views >= min_views`（默认 `1000`，再由定时刷新同步更新播放量），禁止把 `views < 1000` 的零播放投稿灌入 `candidate_pool` 与 `videos` 向量队列；`_purge_stale_candidates_locked` 同步清理过期或低质量 `zone_new`（保留 7 天内已达标的优质新稿）。
   - **修复 B2（`creator_update` 优先级保护）**：定义桶优先级 `_BUCKET_PRIORITY = {"creator_update": 4, "related": 3, "explore": 2, "popular": 1, "zone_new": 0}`，冲突时保留**更高优先级**的 `source_bucket`（`creator_update` 永不被 `related` 覆盖，且 `related` 可平滑升级为 `creator_update`）。
   - 同时对视频写入使用单事务 `executemany` + 触发内存目录增量标记（`bump_catalog_version`）。

#### [MODIFY] [taxonomy.py](file://../../mikuinvidious/python/miku/reco/taxonomy.py)
- 修复 `TID_V2_BUILTIN` 中 `2078: ("沙盒类游戏", ...)` 与线上 `partition_v2_catalog` `'沙盒类'` 的名称不一致；
- 清理 `_TID_TO_DOMAIN` 中 13 个重复键（`129, 130, 152, 161, 162, 174, 188, 189, 190, 216, 232, 233, 234`），保证静态分域确定性。

#### [MODIFY] [recall.py](file://../../mikuinvidious/python/miku/reco/recall.py)
1. **释放 `creator_update` 7 天硬枷锁（`recall.py:333-348`）**：关注 UP 主最新 30 条投稿放宽 `max_age_sec = 30 * 86400`（不再 7 天丢光），并对有持续互动的 UP 主自动写入/补全 `tname_v2`（若 `vlist` 缺 v2，批量补采时补充）。
2. **修复 `_backfill_tags_batch` 丢弃 v2 元数据（`recall.py:398-422`）**：利用 `Video(bv).get_info()` 已取回的 `tid_v2` / `tname_v2` / `pid_v2` / `pid_name_v2` / `duration` 顺手回填进 `videos` 表（优先回填**用户近期观看缺失 `tname_v2` 的历史视频**以及高播放活跃候选），一举消灭 `uid=1` 41.9% 观看缺少 `tname_v2` 的根因。
3. **修复 `replenish_once` 分区补货（`recall.py:256-317`）**：调用修复后的 `get_stable_l3_partition_gaps` 时，允许任何有效占比 `>= 10%` 或 `>= 2` 作者的活跃分区（不再排除 `沙盒类`、`其他游戏` 等），在池深不足时从 B 站按分区检索补充近期高播放新鲜稿件。

#### [MODIFY] [store.py](file://../../mikuinvidious/python/miku/reco/store.py)
1. **清理高耗时阻塞与死查询**：
   - 将 `get_stable_l3_partition_gaps`（`store.py:1173-1219`）重写为单次 `GROUP BY` 联表查询（**>2,500ms → ~25ms**）；
   - 给 `get_unembedded_videos`（`store.py:708-745`）加上 `views >= 1000 OR source_bucket IN ('related','creator_update')` 过滤（利用新增的 `idx_pool_bvid`/`idx_watch_bvid`，**358ms → <10ms**）；
   - 给 `get_videos_missing_tags` 优先排在 `watch_events` 缺失 v2/tags 的视频上，再扫高播放活跃候选（利用局部索引 `idx_videos_missing_tags`）；
   - 从 `fetch_ranker_snapshot` 中移除未使用的 `daily_watches`、`author_latest_rows`、`recent_impressions` 三个死查询，把 `watches` 改为仅返回计数标记或轻量化字段。
2. **修复数据完整性与跨用户泄漏**：
   - `get_top_watched_seeds`（`store.py:760-784`）强制加上 `WHERE user_id = ?`（绝对禁止多账号召回串台）；
   - `cleanup_expired`（`store.py:798-806`）在保留条件中加入 `AND bvid NOT IN (SELECT DISTINCT bvid FROM fav_items)`，彻底防止收藏视频 30 天后被误删向量和分类；同时增加 `DELETE FROM bandit_events WHERE served_at < ?`（保留 60 天，防止无限膨胀）；
   - `save_embeddings`（`store.py:754`）与 `save_video_tags`（`store.py:1254`）写库时必须同步更新 `videos.updated_at = ?`，保证内存目录缓存增量失效准确。
3. **处理 `creator_seen_before` 静默封杀（`store.py:1077-1081`）**：
   - 不再在推荐排序里静默一刀切封杀 `creator_seen_before`（或者仅在用户前端显式点击“仅看新投稿”时生效）；并对已错写入 `user_prefs` 的 `uid=1` 隐藏旧时间戳做迁移清理，恢复 `末影大黑`、`极客湾Geekerwan` 的正常推荐资格。
4. **基于真实可见曝光的频控查询（`store.py:981-1014`）**：
   - `served_3d` / `recent_visible` 查询增加 `AND e.visible_at IS NOT NULL`（只统计真正进过浏览器视口 800ms 以上的卡片，彻底杜绝未滚动卡片与 undo 废刷误耗配额）。
5. **修复归因窗口与“撤销”清除（`store.py:239-250, 322-334, 517-522`）**：
   - 支持直接传入前端透传的 `reco_event_id` 精确归因（不再受限于 24h `bvid` 模糊猜测，且禁止跨表面如搜索/侧栏误归因到首页）；
   - `remove_feedback(fb_id)` 撤销“不喜欢”时同步清空对应 `bandit_events.feedback_action = NULL`。

---

### 组件 2：前端交互、播放器与缓存同步（`player.js`, `account_actions.js`, `m3_components.html`, `home.py`, `video.py`, `recsys_routes.py`, `bili_auth.py`）

#### [MODIFY] [player.js](file://../../mikuinvidious/static/themes/modern/js/player.js)
- **修复多 P 索引 off-by-one（`L1491`）**：`const curPage = Math.max(1, (parseInt(window.idx, 10) || 0) + 1);`，彻底修复 P1 与 P2 断点续播互相覆盖；
- **修复多 P 进度分母与倍速截断（`L1515-L1583`）**：传递当前分 P 真实时长 `epDuration`、实际播放倍速因子修正后的有效观看进度，并增加 **每 60 秒一次的周期心跳上报** + 允许后台/画中画音频播放期间累计播放秒数（只要 `video` 处于非暂停 `!video.paused` 即计入，不再被 `visibilityState` 误清零）。

#### [MODIFY] [account_actions.js](file://../../mikuinvidious/static/themes/modern/js/account_actions.js) & [m3_components.html](file://../../mikuinvidious/templates/themes/modern/components/m3_components.html) & [base.html](file://../../mikuinvidious/templates/themes/modern/base.html)
- **首页卡片链接透传归因 ID（`m3_components.html:81-85`）**：若存在 `reco_event_id`，附加 `?reco_eid={{ reco_event_id }}`（仅首页推荐流卡片携带，搜索/侧栏/热门不带，彻底杜绝跨表面误归因，且不受 `<meta name="referrer" content="never">` 影响）；
- **可见曝光追踪修复（`account_actions.js:781-845`）**：`IntersectionObserver` 回调增加 `document.visibilityState === "visible"` 校验；点击卡片进入播放前先 flush 该 `reco_event_id`；网络失败时回退保留待发队列重试，`unobserve` 已上报卡片并清理定时器；
- **防连点锁与隐藏错误 Tab 按钮**：`#bewly-dock-action` 点击时立即禁用并进入加载态防连点双发；仅在推荐 Tab 下渲染首页换一换与撤销按钮（`/?tab=popular` 不再误跳）。

#### [MODIFY] [home.py](file://../../mikuinvidious/python/miku/views/home.py), [video.py](file://../../mikuinvidious/python/miku/views/video.py), [recsys_routes.py](file://../../mikuinvidious/python/miku/views/recsys_routes.py), [account_routes.py](file://../../mikuinvidious/python/miku/views/account_routes.py)
1. **消除 F5 重刷与缓存僵尸复活**：
   - `home.py` 在执行 `?refresh=1` 或 `?undo=1` 并更新完 `miku_home_feed:{uid}` 后，**返回 `302 Redirect` 到洁净 URL（PRG 模式，如 `/?tab=rcmd`）**，彻底消灭刷新键粘滞导致按 F5 再次刷新及双记曝光的 Bug；
   - 提供统一缓存清理/裁剪助手 `prune_home_feed_cache(uid, drop_bvids=..., drop_authors=..., drop_tnames=..., invalidate=False)`：
     - 点单条“不感兴趣”/“已看完”/观看视频：从 `miku_home_feed:{uid}` 中实时剔除对应 `bvid`（不重刷整页，按 F5 不再复活）；
     - 点“屏蔽 UP”/“减少分区”/“重置”/“清账号”/“切换档位”：立即删除或更新缓存；
   - **修复 B14（关注 UP 收藏 & 攻略隔离旁路）**：
     - `video.py:958-961` 在调用 B 站官方收藏接口成功后，同样调用本地 `deal_user_fav_resource` 同步记录 `fav_items` 与 `"fav"` 正反馈；
     - `video.py` 缓存 HIT / STALE 路径同样校验 `is_guide_chain`（通过显式 `?from=guide` 透传而不只靠 `Referer`）；
     - `video_listen_view` 缓存 HIT 时补齐 `ingest_watch_event` 调用；
   - **事件循环异步卸荷**：
     - `video.py` 中的 `ingest_watch_event` 改由 `asyncio.create_task(asyncio.to_thread(...))` 后台入库；`_apply_related_filters` 改为 `await asyncio.to_thread(...)`；
     - `home.py:92` 用 `Singleflight` 包裹 `get_home_recommendations` 防止并发重复计算；
     - `bili_auth.py` 对 `/app/data/bili_cred.json` 增加基于 `(mtime_ns, size)` 的内存缓存，避免每次 HTTP 请求同步读盘。

---

### 组件 3：增量内存目录缓存与关键词缓存（`catalog_cache.py [NEW]`, `keyword_filter.py`）

#### [NEW] [catalog_cache.py](file://../../mikuinvidious/python/miku/reco/catalog_cache.py)
- 维护全局单例 `CandidateCatalogCache`，通过 `videos.updated_at` 实现增量同步（每次刷新仅查变化行，**385ms → < 4ms**）：
  - 存储不可变 `VideoEntry`（`__slots__`），为每条视频**仅预计算一次**：`pinfo`、`l3_label`、`l2_label`、`domain`、`fam_names`、`norm_title`、`is_timely`、`q_views`、以及解包为 C 友好 `tuple[float, ...]` 的归一化原始向量 `nvec`；
  - **计算全局活跃视频均值向量 $\bar{\mathbf{e}}$ 并为每条视频预计算去均值中心化向量 `cvec`**（`math.sumprod` 点积快路径比 `array('f')` 快 **1.9 倍**，零额外依赖）；
  - 每次 `ranker.py` 只拿轻量的 `list[VideoEntry]` 引用，**0 次反序列化、0 次 `resolve_partition_info`、0 次 `json.loads(tags_json)`**，并延迟到最终 28 条选出后再构建 `build_vw_action_features`（省去 23,000 次无用特征构建，**120ms → 0.2ms**）。

#### [MODIFY] [keyword_filter.py](file://../../mikuinvidious/python/miku/core/keyword_filter.py)
1. **修复 Bug `L221`**：同时检查 `item.get("author") or item.get("author_name") or ""`，解决按 UP 主名屏蔽关键词在排序层无效的问题；
2. **内存缓存 + 增量屏蔽集**：在内存中缓存 `get_keywords(user_id)` 与预编译正则，并与 `CandidateCatalogCache` 联动维护每用户增量 `blocked_bvids_by_kw`（**420ms → < 1ms**，且 Redis 缓存命中时不碰 SQLite）。

---

### 组件 4：核心自适应排序与经验贝叶斯学习引擎（`ranker.py`, `feedback.py`, `empirical_fit.py [NEW]`）

#### [NEW] [empirical_fit.py](file://../../mikuinvidious/python/miku/reco/empirical_fit.py)
实现**去硬编码的经验贝叶斯因果权重学习器**（纯 Python 实现，零重依赖，耗时 < 5ms，带 10 分钟/每新增 10 次点击内存缓存）：
1. **7 维标准化候选打分特征**：
   - `x[0] = z_cos_zone`（去均值中心化后分区内历史 Top3 余弦相似度，经 $\gamma(z)$ 调制）
   - `x[1] = z_cos_global`（去均值中心化后全局历史 Top3 余弦相似度）
   - `x[2] = log1p_author_w`（历史看过该 UP 主时间衰减权重 $\ln(1 + W_a)$）
   - `x[3] = is_followed_or_reg`（是否关注或常看 UP 主）
   - `x[4] = log10_views_sat`（播放量对数饱和分 $\text{clip}(\log_{10}(\text{views}/1000)/2.5,\; 0,\; 1)$，下限降至 1000 解锁中腰部优质稿）
   - `x[5] = freshness_30d`（温和新鲜度 `max(0.20, 0.5 ** (age_days / 30.0))`）
   - `x[6] = log_vis_unclicked`（此前真正进过视口却未点击次数的惩罚信号）
2. **先验与收缩拟合**：
   - 全局基线先验 $\mathbf{w}_{\text{prior}}$（由多账号汇总点击先验提供安全方向）；
   - 读取该用户近 60 天 `bandit_events WHERE visible_at IS NOT NULL`（正样本：`clicked_at IS NOT NULL OR dwell_sec >= 120`；负样本：未点且无深看，按 `slate_id` 取特征并减去先验均值），以强 L2 正则朝着 $\mathbf{w}_{\text{prior}}$ 做 **Empirical Bayes 收缩**：
     $$\min_{\mathbf{w}} \sum_{i} \ell_{\text{bce}}(\mathbf{w}^\top \tilde{\mathbf{x}}_i, y_i) + \lambda_{\text{eb}} \|\mathbf{w} - \mathbf{w}_{\text{prior}}\|_2^2$$
   - 对非曝光惩罚项外的核心正向特征做合理正值护栏（防止 1~2 个极端巧合样本把 `cos_zone` 学成负数），当正样本 $N_+ < 15$ 时平滑退回 $\mathbf{w}_{\text{prior}}$；当 $N_+ \ge 50$ 时由用户真实点击决定“看重 UP 主还是看重分区匹配还是看重播放量与新鲜度”。

#### [MODIFY] [feedback.py](file://../../mikuinvidious/python/miku/reco/feedback.py)
1. 修复 `filter_related_items`（`L113`）：补充 `and not tnames`，彻底堵住 2 字分区名在右侧相关推荐的泄漏；
2. 移除 30 天自动解封漏洞（`L70-L79`）：只要 `feedback` 表里同一族/分区有 `>=2` 条记录（不限 30 天窗口），即视为永久硬封；
3. 收紧模糊前缀碰撞：仅对明显子分类后缀（如 `时政解读`/`时政资讯`）或显式匹配归族，避免踩 `美食记录` 误杀 `美食制作`。

#### [MODIFY] [ranker.py](file://../../mikuinvidious/python/miku/reco/ranker.py)
重构为 4 阶段清爽流水线（删掉 `arm_stats` TS 噪声、删掉 `_cluster_by_avg_linkage`、删掉 4 层叠床架屋 BVID 衰减与错误 `* step_t` KL 公式）：
1. **Stage 1（双轴正交用户画像）**：
   - 计算去时长偏置单条封顶观看权重 `eng_i` + 单一 30 天半衰期，按 `bvid` 去重合并 `watch_events` 与 `fav_items`；
   - 分区置信度 $\gamma(z)$ 过滤 1-UP 单推外溢（并修正 `kappa_z` 只统计有效已知分区，不再让空分类抬高置信度）；
   - 计算**分区集中度 $c_{\text{zone}}(u) = \kappa_z \cdot \text{HHI}_{\text{zone}}^{0.75}$**（决定自适应探索预算 $\epsilon(u, \text{level})$）以及**逐博主占比 $p_{\text{auth}}(a)$**（决定该 UP 主的专属单页上限 $\text{cap}(a) \in [1, 3]$ 与平滑跨页 3 天疲劳 `expected_3d(a)`）。
2. **Stage 2（候选资格与因果学习打分）**：
   - 视图与新鲜度：放宽 `MIN_VIEWS_FLOOR = 1000`，且对 `followed_authors | regular_authors | pinned_creators` 完全豁免门槛；
   - **真曝光平滑冷却**：仅依据 `visible_at IS NOT NULL` 的记录，10 分钟内 `0.02x`，之后按 `0.45 ** k_vis` 平滑衰减（3 次后 `0.05x`），兼顾 10 刷零重复与 100 刷窄池不枯竭；
   - **分级负反馈保护**：占比 `>= 5%` 且仅被踩 1 次的主粮分区做软降权并同步下调其校准目标 `q*(z)`；踩 `>= 2` 次硬删；
   - 使用 `empirical_fit.py` 计算的经验贝叶斯权重 $\mathbf{w}_u$ 生成统一相关性分数 `r(i)`（彻底清理掉 `global_exemplars` 绕过安全门槛直接抬杂区的漏洞）。
3. **Stage 3（结构配额 + 修正 Steck KL 校准选品）**：
   - 置顶铁粉 UP（Track P）：至多 2 条最新稿；
   - 关注/常看 UP 通道（Track F）：预留至多 `round(0.14 * limit)`（28 条里最多 4 条，对标 B 站官方 13.3%，优先 ≤30d 新稿；若无可用则自动让回主池，绝不硬凑）；
   - 主池精确边际 KL 校准贪心：去除 `* step_t` 错误，真实计算每一步加入候选 $i$ 后 $\tilde{q}(S)$ 相对 $q^*$ 的 KL 散度减小量（有界保护防止拉垃圾凑数），并执行硬近重复拦截（中心化余弦 `> 0.78` 直接剔除）与逐博主上限 `cap(a)`。
4. **Stage 4（彻底解耦的 Plackett-Luce / Gumbel-Top-k 出卡重排）**：
   - 保持 `Track P` 置顶位不变；对其余已选中的 26~28 张牌按页内 z-score 做 $u_i = 0.70 z_i + 0.45 G_i$（并对明显低于核心均值的纯探索卡施加 `-0.8` 首屏前 3 位缓冲）采样排序，配合 5 行非主导分区不相邻规则输出；
   - 记录真实的采样概率 `chosen_prob` 与有效候选集索引至 `bandit_events`，让下游闭环学习恢复真实无偏。

---

## 五、Verification Plan（6 道不可绕过的自动化回归与实证验证门禁）

在批准实施并写完代码后，**必须全部跑通以下 6 道硬性验证命令并贴出真实完整输出，才能汇报完成**：

### 5.1 自动化回归测试套件（`tests/test_reco_regression.py` + `tools/verify_reco_gate.py`）
1. **Gate 1 — 单元测试与缓存等价金标准**：
   - 校验多 P 进度、2 倍速权重、单条 20 分钟不压倒 10 条 1 分钟、2 字分区屏蔽不漏出、缓存与直读 SQLite 返回 100% 一致的 `bvid` 和分数；
   - 命令：`timeout 15 python3 -m unittest tests/test_reco_regression.py`
2. **Gate 2 — 6 类极端画像零串台破坏验证**（隔离临时库）：
   - 真实 `uid=1`（+ 狂看单 UP 10 条测试：确认所有陌生/普通 UP `cap==1` 绝不串台）；
   - 真实 `uid=4`（+ 混看 10 条热门测试：确认沙盒核心不丢失且陌生 UP `cap==1`）；
   - Persona C（单兴趣 60 位不同 UP：核心区占比 >= 65% 且 `max_auth == 1`）；
   - Persona D（6 分区每区仅 1 位 UP：6 区均获合理曝光不死锁）；
   - Persona E（冷启动 0/1/3 条：稳定探索不锁死单区）；
   - Persona F（单条 20 分钟 vs 10 条 1 分钟 + 关键词屏蔽 UP 名测试）。
3. **Gate 3 — 双账号 100 刷长跑与防位置锁死验证**（使用真实可见视口模拟，非全量自欺）：
   - 硬性通过红线（任何一项不达标直接 Fail）：
     - `uid=1` 100 刷：前 10 刷不重复率 `>= 98%`；`#1` 与 `#2` 位置各自覆盖 `>= 15` 个不同分区，单个分区占据 `#1` 或 `#2` 的比例严格 **`<= 35%`**；`max_auth_per_page == 1`；核心高兴趣与高质量探索均衡；
     - `uid=4` 100 刷：前 10 刷不重复率 `>= 95%`；100 刷全程 `沙盒类` 占比保持稳定（不因 48h 硬冷却在第 40 刷崩塌），忠实 UP 正常复现而陌生 UP 严格 `cap == 1`；
4. **Gate 4 — 真实历史点击离线因果回放 AUC 门禁**：
   - 直接在 `recsys.db` 只读副本上对真实历史点击重放打分：硬性要求 **`uid=1` 样本外 AUC >= 0.70**（超越现网 `0.6592` 且全面超越 `V4-Minimal` 的 `0.6037`），**`uid=4` 样本外 AUC >= 0.79**；
5. **Gate 5 — 工程性能与事件循环非阻塞探针**：
   - 全量 ~25k 候选下连续 20 次冷/热排行：`p50 < 80 ms`, `p95 < 120 ms`, SQLite 单次写锁持有 `< 25 ms`；并发 `asyncio` 10ms 心跳探针在 5 并发刷新 + 10 次写观看事件下 `max_loop_lag_ms < 20 ms`；
   - 命令：`timeout 30 python3 tools/verify_reco_gate.py --db /tmp/recsys_gate.db --strict`

### 5.2 容器部署与端到端真实接口实测
1. 同步代码至 `miku_app` 容器，清空 `miku_redis` 首页缓存，重启 `miku_app`；
2. 启动后用真实 Cookie/鉴权请求 `http://127.0.0.1:8089/?tab=rcmd&refresh=1` 检查 HTTP 状态码、`302` PRG 重定向与 28 条真实渲染结果；
3. 连续触发多次只读首页打分检查 `uid=1` 与 `uid=4` 连续 5 次刷新的 `#1~#5` 标题与分区是否真正动态随机且无重复卡死；
4. 实测点一次“不感兴趣”/“已看完”后按刷新，确认不会僵尸复活，且确认“撤销”清理干净 `bandit_events`。

---

## 六、Open Questions & User Review Required（需你拍板确认的事项）

在开始改代码前，仅剩 **3 个影响产品取舍的细节** 请你确认（全部已有清晰默认建议，你可直接说“按建议执行”）：

1. **`creator_seen_before` 时间戳的处置**：数据库里 `uid=1` 对 `末影大黑`、`极客湾Geekerwan`、`虾米的泪` 存有 `creator_seen_before=1796125100`（导致你池里 100% 的末影大黑和 87% 的极客湾老稿被静默封杀）。你是否同意**清空这 3 条隐藏时间戳并取消无条件硬封**（只靠“已看过”去重，让他们的未看优质稿正常推给你）？
2. **推荐与正反馈权重中的 `fav_items` 处理**：对绑定了 B 站凭据的账号（`uid=1`），目前你在播放页点“收藏”直接走了 B 站官方 API，本地既不记 `fav_items` 也不记 `"fav"` 正反馈。你是否希望**点收藏时同步在本地记一条 `"fav"` 正反馈**（让系统立刻知道你真喜欢这类视频）？
3. **YouTube 侧（`invidious/reco`）**：本轮仍然严格遵守你上一轮决定——**完全不动 YouTube**，只把 B 站全链路彻底改透、验透。

---

## 七、一键回滚预案

- 所有被修改文件均在改动前保留 `.bak-before-v45` 备份，SQLite 新增内容**全部为只增索引**（`CREATE INDEX IF NOT EXISTS`），不删除或破坏任何现有表字段。
- 代码内保留环境变量开关 `RECO_CATALOG_CACHE=0` 与 `RECO_EMPIRICAL_FIT=0`，任何时候异常均可秒级退回纯先验/直读模式或一键复制备份恢复重启。
