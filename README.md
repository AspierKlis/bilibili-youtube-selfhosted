# Bilibili & YouTube 隐私优先自托管前端 + 统一本地 AI 推荐引擎（UAC-MMR）

[English](README_EN.md) | 简体中文

这是一个面向家庭 NAS / 私有服务器场景的 **Bilibili 与 YouTube 双平台自托管网页端合集（包含两套完全独立的 Docker Compose 服务栈）**。两套服务各自拥有独立的后端、反代网关、数据卷与端口，互不强依赖——你可以按需**只部署 Bilibili 端**或**只部署 YouTube 端**，也可以在同一台宿主机上同时运行两套。两套前端均在开源项目基础上进行了深度二次开发，并共享同一套**完全基于本地算力的统一智能推荐引擎（UAC-MMR）**。

---

## 一、基于哪些开源项目进行二次开发

### 1. Bilibili 端（`mikuinvidious/`）
- **基础底座**：基于开源项目 **[MikuInvidious](https://github.com/apicalshark/mikuinvidious)**（AGPL-3.0，原 fork 自 `0xacab.org/johnxina/mikuinvidious`）进行深度二次开发，底层采用 `Python` + `Quart (ASGI)` + `Granian` + `Redis` + `Caddy` + `Tailwind CSS`。
- **前端设计借鉴（BewlyBewly）**：
  - 现代主题 UI 与交互体验大量借鉴了开源 B 站浏览器插件 **[BewlyBewly](https://github.com/BewlyBewly/BewlyBewly)**（其本身融合了 YouTube、Vision OS 与 iOS 的视觉语言），引入了毛玻璃浮动 Dock 栏、简洁高密度视频卡片流、侧栏相关推荐过滤与优雅的反馈交互，将其从浏览器扩展形态落地为**跨端免插件、零追踪的服务端网页体验**。
- **服务端核心扩展**：
  - 本地多账号体系（`SQLite WAL` 隔离）与密码门禁；
  - 精确到分 P 与倍速的观看进度/断点续播、本地收藏夹、持久化关键词/正则（`re:`）屏蔽；
  - 独立于 B 站原生推荐的**后台多路召回（热门、WBI 排行、每周必看、稳定分区主动补货、常看 UP 主新稿轮询）+ 本地语义向量化 + UAC-MMR 排序引擎**。

### 2. YouTube 端（`invidious/`）
- **基础底座**：整合了开源项目 **[Invidious](https://github.com/iv-org/invidious)**（后端解析）、**Invidious Companion**（YouTubei 伴随服务）以及 **[Materialious](https://github.com/wardpearce/materialious)**（Material Design 3 现代前端）。
- **核心二次开发**：
  - **无侵入 Nginx 注入增强层**：通过 `default.conf` 注入自研脚本（`yt-enhance.js`、`yt-boot.js`、`yt-cloud-storage.js`、`zh_CN.js` 等），在不魔改上游前端镜像源码的前提下实现账号云端同步、中文界面优化、关键词/频道屏蔽、推荐反馈与可见曝光追踪。
  - **高并发流媒体缓存代理（`stream-cache/`）**：自研 Python 分块预取代理，支持并发 Range 请求与本地磁盘缓存，显著改善弱网/跨区播放首帧与拖动体验。
  - **统一推荐旁路（`reco/`）**：已全面升级并统一为与 B 站端完全一致的 **UAC-MMR** 架构，使双平台拥有统一的推荐逻辑、分级负反馈与状态机体验。

---

## 二、核心技术特点：UAC-MMR 统一自适应推荐引擎

推荐算法历经了三代实证演进：
1. **第一代**：基于 **Vowpal Wabbit (`--cb_explore_adf --squarecb`)** 的在线上下文多臂老虎机（Contextual Bandit）+ 4 级硬时效过滤；
2. **第二代**：**双轨制 + 跨频道 Average-Linkage 向量聚类**（结合 `qwen3-embedding:0.6b` 识别稳定垂类兴趣）；
3. **第三代（当前版本：UAC-MMR，Unified Adaptive Calibrated MMR）**：通过多轮离线仿真与真实点击因果回放，废除了相互冲突的固定硬配额与人工拍脑袋阈值，形成统一的自适应校准排序框架：

- **双时间尺度画像 & 逆 HHI 集中度自适应**：
  - 融合 **14 天快衰减（60%）** 与 **60 天慢衰减（40%）**，兼顾近期热点切换与长期核心爱好。
  - 计算有效创作者置信度 $\gamma$（防止单 UP/单频道偶然刷屏误导全局画像）与逆 HHI 集中度 $c(u)$，并结合冷启动程度 $\kappa$ **连续自适应计算探索预算 $\varepsilon$**：兴趣极度集中的用户自动获得高纯度垂类推送，兴趣广泛或冷启动用户自动获得高探索比例。
- **跨平台统一 14 域类目体系（`taxonomy.py`）**：
  - 将 B 站官方三级分区（L1 领域 -> L2 `pid_v2` -> L3 `tid_v2`）与 YouTube 官方 `genre` / 标题规则统一映射到同一套 14 域中文语义体系，解决了 YouTube 热门/相关接口缺失 `genre` 导致的冷启动断层问题。
- **单轮贪心 Calibrated MMR 选卡**：
  - 融合语义匹配度（分区向量 + 全局 Exemplar）、创作者亲和度、内容质量分、30 天温和新鲜度与 Thompson Sampling 抽样分作为统一相关性得分；
  - 在一轮贪心选卡中同时优化：**相关性 $\times$ 页内作者衰减 + Steck (2018) $O(1)$ 边际 KL 分区校准增益 - 自适应向量余弦去重惩罚**（软去重阈值 $\theta_{\text{soft}}(u, z)$ 随用户集中度与目标分区占比动态放宽）。
- **分级负反馈与“主粮保护”机制（`feedback.py`）**：
  - 踩 1 条视频仅对该作者施加 30 天 `0.35x` 软降权，踩 $\ge 2$ 条才硬封；
  - 踩核心高占比分区（$\ge 5\%$）时，第 1 次触发软降权保护而非直接清空用户主粮，连续多次点踩才执行硬屏蔽。
- **首屏防锁死轮换 & 数据库级原子状态机（`head_order.py` + `home_feed.py`）**：
  - 前 2 个黄金槽位跨近 6 页自动轮换不同大类与主题，避免首屏长期锁死在同一分区；
  - 首页批次由 `SQLite (WAL)` 原子状态机管理，支持 **跨刷新永久去重（`home_feed_delivered`）**、**换一批**、**回溯（`restore`）** 以及反馈后的**即时隐藏与 `undo` 精确还原**。

---

## 三、结合的开源项目与算法灵感

| 维度 | 借鉴项目 / 论文 / 工具 | 在本项目中的应用 |
| :--- | :--- | :--- |
| **UI 与交互灵感** | **[BewlyBewly](https://github.com/BewlyBewly/BewlyBewly)**、[Materialious](https://github.com/wardpearce/materialious)、[PipePipe](https://github.com/InfinityLoop1308/PipePipe) | B 站现代毛玻璃 Dock 与卡片流交互、YouTube MD3 界面、无账号隐私浏览理念 |
| **媒体服务底座** | **[MikuInvidious](https://github.com/apicalshark/mikuinvidious)**、[Invidious](https://github.com/iv-org/invidious) | B 站与 YouTube 代理、流媒体解析与弹幕/评论支持 |
| **B 站协议生态** | [bilibili-API-collect](https://github.com/SocialSisterYi/bilibili-API-collect)、[BilibiliApis](https://github.com/cv-cat/BilibiliApis)、[bilibili-api-python](https://github.com/nemo2011/bilibili-api) | WBI 签名、v2 分区映射、无登录态匿名召回 |
| **本地语义嵌入** | **[Ollama](https://ollama.com/)**（`qwen3-embedding:0.6b`） | MRL 截断 256 维 L2 归一化 `float32` 向量，用于语义匹配与去重 |
| **校准推荐** | **Calibrated Recommendations**（Steck, RecSys 2018） | 边际 KL 散度校准，使首页分区比例贴合用户真实兴趣分布 |
| **多样性选卡** | **Maximal Marginal Relevance (MMR)** | 平衡相关性与已选集合的最大余弦相似度，防止同质内容扎堆 |
| **在线 Bandit** | **[Vowpal Wabbit](https://vowpalwabbit.org/)**（`--cb_explore_adf --squarecb`）+ Thompson Sampling | 真实可见曝光（`IntersectionObserver`）驱动的两阶段延迟反馈在线学习 |
| **层次聚类** | **Average-Linkage Agglomerative Clustering** | 在泛杂类大分区中要求多创作者共识子簇，抑制偶然噪音 |

---

## 四、实测数据与实验报告归档

所有脱敏后的离线仿真、因果回放审计、参数消融与端到端压测报告及脚本均已打包在 [`docs/benchmarks/`](docs/benchmarks/) 目录中：

- [01_uac_mmr_tuning_and_deployment.md](docs/benchmarks/01_uac_mmr_tuning_and_deployment.md)：UAC-MMR 参数消融对比（3 刷 84 条仿真）、冷启动/单次误触边界验证与双账号线上实测结果（垂类集中账号核心兴趣占比从 `1.04%` 提升至 `53.6%`，重复率 `0%`）。
- [02_empirical_audit_and_causal_replay.md](docs/benchmarks/02_empirical_audit_and_causal_replay.md)：十维度实证审计报告——包含 B 站官方首页连续 10 刷（120 条）结构对标、真实点击 5 折交叉验证 AUC 对比（5,652 / 1,115 条真实可见曝光记录，`cos_zone_top3` AUC `0.7386`）、3,000 条向量全局均值中心化去各向异性实验（跨区底噪从 `+0.2631` 降至 `-0.0279`），以及 18 项全链路工程问题剖析。
- [03_vw_squarecb_10k_benchmark.md](docs/benchmarks/03_vw_squarecb_10k_benchmark.md)：Vowpal Wabbit SquareCB 10,000 步工业仿真收敛实验（平均 cost 从 `-0.0015` 收敛至 `-0.2432`）与 Playwright 真实浏览器端到端验收记录。
- 可复现测试脚本：[`docs/benchmarks/scripts/empirical_deep_audit.py`](docs/benchmarks/scripts/empirical_deep_audit.py)、[`docs/benchmarks/scripts/test_uac_mmr_youtube.py`](docs/benchmarks/scripts/test_uac_mmr_youtube.py) 以及 [`mikuinvidious/tools/bench_vw_bandit.py`](mikuinvidious/tools/bench_vw_bandit.py)。

---

## 五、目录结构

```text
.
├── docs/
│   └── benchmarks/              # 离线仿真、实证审计报告与可复现测试脚本
├── invidious/                   # YouTube 自托管端（Invidious + Materialious + UAC-MMR）
│   ├── config/                  # Nginx 反代配置与无侵入前端增强脚本
│   ├── reco/                    # 统一本地 AI 推荐旁路服务（UAC-MMR）
│   ├── stream-cache/            # 高并发 Range 分块流媒体缓存代理
│   └── docker-compose.yml       # YouTube 端编排文件
├── mikuinvidious/               # Bilibili 自托管端（基于 MikuInvidious + UAC-MMR）
│   ├── python/                  # Quart ASGI 后端、多账号隔离与推荐引擎
│   ├── vw_service/              # Vowpal Wabbit 在线 Bandit 服务
│   ├── Caddyfile                # Caddy 反代配置
│   ├── compose.yml              # Bilibili 端编排文件
│   └── LICENSE                  # 上游 MikuInvidious 的 AGPL-3.0 协议
├── LICENSE                      # 本仓库原创部分的 Unlicense 公有领域声明
├── README.md
└── README_EN.md
```

---

## 六、快速部署说明

本仓库为**脱敏后的开源发布版本**：已移除全部真实数据库、浏览历史、B 站 Cookie（`SESSDATA`）、私有域名、个人 IP 段与密钥。

### 1. 修改占位配置
部署前请分别编辑 `mikuinvidious/compose.yml` 与 `invidious/docker-compose.yml`：
- 将所有 `changeme_*` 占位符替换为强随机密钥与访问密码；
- 将 `bilibili.example.com` / `youtube.example.com` 替换为实际访问域名（仅局域网测试可保持默认或按需调整）；
- 如需通过代理访问外网，在环境中配置 `HTTP_PROXY` / `HTTPS_PROXY` 以及 `PROXY_HOST` / `PROXY_PORT`（默认直连，无需代理可留空）；
- 如需启用语义向量检索，请确保 `OLLAMA_URL` / `OLLAMA_EMBED_URL` 指向运行中的 Ollama 实例并已拉取 `qwen3-embedding:0.6b`。

### 2. 分别部署两套独立 Docker 栈（可按需单选其一，或同时运行）

> 本仓库不是单个合并容器，而是 **两套完全独立的 Docker Compose 服务栈**（端口、网络与持久化数据彼此隔离）。

#### 方案 A：仅部署 Bilibili 端（`mikuinvidious/`，4 个容器：`app`、`vw`、`caddy`、`redis`）
- 默认对外端口：`8089`（Caddy 反代）
- 数据持久化：`./mikuinvidious/data` 与命名卷 `img_cache` / `caddy_data`

```bash
cd mikuinvidious
docker compose up -d --build
```

#### 方案 B：仅部署 YouTube 端（`invidious/`，8 个容器：`invidious-db`、`companion`、`invidious`、`materialious`、`stream-cache`、`vw`、`reco`、`nginx`）
- 默认对外端口：`3000`（主站 Nginx 入口）、`8092`
- 数据持久化：`./invidious/data` 与 `./invidious/reco_data`
- 注：`invidious/docker-compose.yml` 中的 `vw` 服务直接复用 `../mikuinvidious/vw_service` 作为构建上下文，克隆完整仓库后即可直接独立启动 YouTube 端，无需启动 Bilibili 端容器。

```bash
cd invidious
docker compose up -d --build
```

---

## 七、开源协议

- 本仓库原创内容（包括 `invidious/reco/`、`invidious/stream-cache/`、`invidious/config/` 增强脚本、`docs/` 文档与根目录配置文件）采用 **[The Unlicense](LICENSE)** 发布至公有领域，完全无任何使用、修改、商用或署名限制。
- `mikuinvidious/` 目录基于上游开源项目 [MikuInvidious](https://github.com/apicalshark/mikuinvidious) 二次开发，该子目录代码依循上游 **AGPL-3.0** 协议（见 [`mikuinvidious/LICENSE`](mikuinvidious/LICENSE)）。
