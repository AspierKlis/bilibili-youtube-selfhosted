# Privacy-First Self-Hosted Bilibili & YouTube Frontends with Unified Local AI Recommendations (UAC-MMR)

English | [简体中文](README.md)

This repository provides **two completely independent, self-hosted Docker Compose stacks for Bilibili and YouTube**, designed for home NAS and private server deployments. Each stack has its own backend, reverse proxy, data volumes, and ports with zero runtime coupling—you can deploy **either stack standalone** or run **both side by side** on the same host. Both frontends share the same **fully local, algorithmically unified personalized recommendation engine (UAC-MMR)** with strict per-account `SQLite (WAL)` isolation.

---

## 1. Upstream Projects & Secondary Development

### 1. Bilibili Frontend (`mikuinvidious/`)
- **Base Project**: Deeply extended from **[MikuInvidious](https://github.com/apicalshark/mikuinvidious)** (AGPL-3.0, originally forked from `0xacab.org/johnxina/mikuinvidious`), built with `Python`, `Quart (ASGI)`, `Granian`, `Redis`, `Caddy`, and `Tailwind CSS`.
- **UI & UX Inspiration (BewlyBewly)**:
  - The modern theme UI and interaction design draw heavily from the open-source browser extension **[BewlyBewly](https://github.com/BewlyBewly/BewlyBewly)** (which itself blends YouTube, Vision OS, and iOS aesthetics)—bringing a frosted-glass floating dock, clean card feeds, sidebar related-video filtering, and inline feedback menus into a **zero-extension, server-rendered web app**.
- **Backend Extensions**:
  - Multi-account isolation (`SQLite WAL`) and password gate;
  - Multi-page & playback-speed-aware watch progress/resume, local favorites, persistent keyword & regex (`re:`) filtering;
  - Asynchronous multi-source recall (popular, WBI ranking, weekly series, active partition replenishment, regular creator polling), local semantic embeddings, and the **UAC-MMR** ranking pipeline.

### 2. YouTube Frontend (`invidious/`)
- **Base Projects**: Built by integrating **[Invidious](https://github.com/iv-org/invidious)**, **Invidious Companion**, and **[Materialious](https://github.com/wardpearce/materialious)** (Material Design 3 UI).
- **Custom Extensions**:
  - **Non-intrusive Nginx Injection Layer**: Injects custom frontend scripts (`yt-enhance.js`, `yt-boot.js`, `yt-cloud-storage.js`, `zh_CN.js`) via `default.conf` to add cloud-synced account state, Chinese localization, keyword/channel blocking, recommendation feedback, and viewport impression tracking without forking upstream Materialious binaries.
  - **Concurrent Range Stream Cache (`stream-cache/`)**: A Python HTTP range-prefetching proxy for smoother seeking and playback over high-latency links.
  - **Unified Recommendation Sidecar (`reco/`)**: Ported and unified to the exact same **UAC-MMR** architecture as Bilibili, sharing the same ranking math, graded negative feedback, head-slot rotation, and atomic home-feed state machine.

---

## 2. Core Features: Unified UAC-MMR Recommendation Engine

The recommendation engine evolved through three empirically validated generations:
1. **Gen 1**: Online Contextual Bandit via **Vowpal Wabbit (`--cb_explore_adf --squarecb`)** with 4-tier freshness gating;
2. **Gen 2**: **Two-track quota + cross-creator Average-Linkage vector clustering** powered by `qwen3-embedding:0.6b`;
3. **Gen 3 (Current: UAC-MMR — Unified Adaptive Calibrated MMR)**: Eliminates conflicting fixed quotas and hardcoded heuristics in favor of a unified, adaptive calibrated ranking framework:

- **Dual-Timescale Profiling & Inverse-HHI Concentration**:
  - Blends **14-day fast decay (60%)** and **60-day slow decay (40%)** watch weights.
  - Computes creator-consensus confidence $\gamma$ (preventing single-creator binges from hijacking entire categories), inverse-HHI focus concentration $c(u)$, and cold-start confidence $\kappa$ to **adaptively compute exploration budget $\varepsilon$**.
- **Unified 14-Domain Taxonomy (`taxonomy.py`)**:
  - Maps Bilibili's 3-level partitions (`L1 domain -> L2 pid_v2 -> L3 tid_v2`) and YouTube's `genre` / title signals into a shared 14-domain taxonomy, bridging missing `genre` metadata on YouTube popular/related feeds.
- **Single-Pass Greedy Calibrated MMR**:
  - Combines semantic similarity (zone + global exemplars), creator affinity, quality, gentle 30-day freshness, and Thompson Sampling into a unified relevance score;
  - Jointly optimizes **relevance $\times$ in-page author decay + Steck (2018) $O(1)$ marginal KL calibration gain - adaptive cosine-similarity deduplication penalty**.
- **Graded Negative Feedback & Core-Interest Protection (`feedback.py`)**:
  - Disliking 1 video applies a 30-day `0.35x` soft penalty to that creator; $\ge 2$ dislikes trigger a hard block;
  - Disliking a core interest ($\ge 5\%$ share) applies soft down-weighting on the first strike rather than wiping out the user's primary interest.
- **Head-Slot Rotation & Atomic Home Feed State Machine (`head_order.py` + `home_feed.py`)**:
  - Rotates the top 2 homepage slots across the last 6 pages so leading positions never lock onto a single category;
  - Persists per-account `initialize / refresh / restore` state in `SQLite (WAL)`, guaranteeing non-recycling refreshes and instant feedback/undo synchronization.

---

## 3. Open-Source & Algorithmic Inspirations

| Area | Upstream / Paper / Tool | Role in This Project |
| :--- | :--- | :--- |
| **UI & UX Inspiration** | **[BewlyBewly](https://github.com/BewlyBewly/BewlyBewly)**, [Materialious](https://github.com/wardpearce/materialious), [PipePipe](https://github.com/InfinityLoop1308/PipePipe) | Frosted-glass dock & card feed design, YouTube MD3 frontend, account-free privacy-first browsing |
| **Media Backend** | **[MikuInvidious](https://github.com/apicalshark/mikuinvidious)**, [Invidious](https://github.com/iv-org/invidious) | Proxied Bilibili/YouTube playback, DASH/HLS streaming, danmaku & comments |
| **Bilibili Protocol** | [bilibili-API-collect](https://github.com/SocialSisterYi/bilibili-API-collect), [BilibiliApis](https://github.com/cv-cat/BilibiliApis), [bilibili-api-python](https://github.com/nemo2011/bilibili-api) | WBI signing, v2 partition taxonomy, anonymous public recall |
| **Local Embeddings** | **[Ollama](https://ollama.com/)** (`qwen3-embedding:0.6b`) | MRL-truncated 256-dim L2-normalized `float32` vectors for semantic matching & dedup |
| **Calibration** | **Calibrated Recommendations** (Steck, RecSys 2018) | $O(1)$ marginal KL-divergence gain aligning slate proportions with user interests |
| **Diversity** | **Maximal Marginal Relevance (MMR)** | Balances relevance against max cosine similarity to already-selected cards |
| **Online Bandits** | **[Vowpal Wabbit](https://vowpalwabbit.org/)** (`--cb_explore_adf --squarecb`) + Thompson Sampling | Two-phase settled-feedback learning from real `IntersectionObserver` impressions |
| **Clustering** | **Average-Linkage Agglomerative Clustering** | Enforces multi-creator consensus in broad catch-all categories |

---

## 4. Empirical Benchmarks & Audit Reports

Sanitized offline simulations, causal click-replay audits, parameter ablations, and end-to-end test scripts are bundled under [`docs/benchmarks/`](docs/benchmarks/):

- [01_uac_mmr_tuning_and_deployment.md](docs/benchmarks/01_uac_mmr_tuning_and_deployment.md): UAC-MMR ablation across 3-refresh (84-card) simulations, cold-start/single-misclick boundary checks, and multi-account production verification (core topic share on a focused account improved from `1.04%` to `53.6%` with `0%` overlap).
- [02_empirical_audit_and_causal_replay.md](docs/benchmarks/02_empirical_audit_and_causal_replay.md): 10-dimension empirical audit including 10-refresh (120-card) structural benchmarking against Bilibili's official feed, 5-fold GroupKFold causal click AUC evaluation (`N=5,652` and `N=1,115`, `cos_zone_top3` AUC `0.7386`), 3,000-video embedding mean-centering anisotropy experiment (cross-zone baseline cosine reduced from `+0.2631` to `-0.0279`), and 18 end-to-end engineering findings.
- [03_vw_squarecb_10k_benchmark.md](docs/benchmarks/03_vw_squarecb_10k_benchmark.md): 10,000-step Vowpal Wabbit SquareCB convergence simulation (average cost converging from `-0.0015` to `-0.2432`) and Playwright headless browser E2E verification.
- Reproducible scripts: [`docs/benchmarks/scripts/empirical_deep_audit.py`](docs/benchmarks/scripts/empirical_deep_audit.py), [`docs/benchmarks/scripts/test_uac_mmr_youtube.py`](docs/benchmarks/scripts/test_uac_mmr_youtube.py), and [`mikuinvidious/tools/bench_vw_bandit.py`](mikuinvidious/tools/bench_vw_bandit.py).

---

## 5. Repository Structure

```text
.
├── docs/
│   └── benchmarks/              # Offline simulations, empirical audits, and test scripts
├── invidious/                   # YouTube self-hosted stack (Invidious + Materialious + UAC-MMR)
│   ├── config/                  # Nginx reverse proxy & non-intrusive JS enhancement layer
│   ├── reco/                    # Unified local AI recommendation sidecar (UAC-MMR)
│   ├── stream-cache/            # Concurrent HTTP range stream caching proxy
│   └── docker-compose.yml       # YouTube stack compose file
├── mikuinvidious/               # Bilibili self-hosted stack (MikuInvidious + UAC-MMR)
│   ├── python/                  # Quart ASGI backend, multi-account isolation & ranker
│   ├── vw_service/              # Vowpal Wabbit online bandit service
│   ├── Caddyfile                # Caddy reverse proxy configuration
│   ├── compose.yml              # Bilibili stack compose file
│   └── LICENSE                  # Upstream MikuInvidious AGPL-3.0 license
├── LICENSE                      # The Unlicense for original components in this repository
├── README.md
└── README_EN.md
```

---

## 6. Quick Start & Sanitization Notice

This release is **fully sanitized for public GitHub hosting**: all live databases, watch histories, Bilibili `SESSDATA` cookies, private domains, personal IP ranges, and secret keys have been removed or replaced with `changeme_*` / `example.com` placeholders.

### 1. Configure Placeholders
Before starting the containers, edit `mikuinvidious/compose.yml` and `invidious/docker-compose.yml`:
- Replace all `changeme_*` placeholders with strong random secrets and access passwords;
- Replace `bilibili.example.com` and `youtube.example.com` with your own domain names;
- If an outbound proxy is required, set `HTTP_PROXY` / `HTTPS_PROXY` and `PROXY_HOST` / `PROXY_PORT` (defaults to direct connection when unset);
- To enable semantic embeddings, point `OLLAMA_URL` / `OLLAMA_EMBED_URL` to an active Ollama instance with `qwen3-embedding:0.6b` pulled.

### 2. Launch Either Stack Independently (or Both Side by Side)

> This repository contains **two separate, complete Docker Compose stacks**, not a single monolithic container or compose file.

#### Stack A: Bilibili (`mikuinvidious/` — 4 containers: `app`, `vw`, `caddy`, `redis`)
- Default exposed port: `8089` (Caddy)
- Persistent data: `./mikuinvidious/data` and named volumes `img_cache`, `caddy_data`

```bash
cd mikuinvidious
docker compose up -d --build
```

#### Stack B: YouTube (`invidious/` — 8 containers: `invidious-db`, `companion`, `invidious`, `materialious`, `stream-cache`, `vw`, `reco`, `nginx`)
- Default exposed ports: `3000` (Nginx main entry), `8092`
- Persistent data: `./invidious/data` and `./invidious/reco_data`
- Note: The `vw` service in `invidious/docker-compose.yml` builds from `../mikuinvidious/vw_service`, so cloning the repository allows running the YouTube stack completely independently without starting the Bilibili containers.

```bash
cd invidious
docker compose up -d --build
```

---

## 7. License

- All original components in this repository (including `invidious/reco/`, `invidious/stream-cache/`, `invidious/config/` enhancement scripts, `docs/`, and root configuration files) are dedicated to the public domain under **[The Unlicense](LICENSE)** with zero restrictions.
- The `mikuinvidious/` directory is a derivative of [MikuInvidious](https://github.com/apicalshark/mikuinvidious) and remains governed by its upstream **AGPL-3.0** license ([`mikuinvidious/LICENSE`](mikuinvidious/LICENSE)).
