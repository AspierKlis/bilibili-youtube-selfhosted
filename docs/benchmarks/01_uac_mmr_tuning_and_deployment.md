# Walkthrough: B 站镜像 UAC-MMR 自适应推荐重构与参数调优

## 1. 已完成改动

- **数据清理（已归档）**：将 `uid=1` 对 `AI杂谈` 的 `reduce` 负反馈归档进 `feedback_del_log_20261206` 并从 `feedback` 表删除（`deleted rows: 1`）。
- **[ranker.py](file://../../mikuinvidious/python/miku/reco/ranker.py)**：
  - 重构为 **UAC-MMR（自适应校准排序）** 统一流水线，移除相互冲突的固定 `Track A/B/C` 硬配额、`l3_cap`、`_ensure_main_food`、固定 `DEDUP_SIM = 0.50`、`MAX_PER_AUTHOR_3D = 2` 硬封锁以及随机 `_spread_tail`。
  - 新增双时间尺度权重（14d + 60d）、连续有效 UP 主数 $N_{\text{auth}}(z)$（区分单推博主 vs 领域兴趣）、抗长尾逆 HHI 集中度 $c(u)$、Steck (2018) 单步 $O(1)$ 边际 KL 校准增益、自适应软去重 $\theta_{\text{soft}}(u, z)$ 与平滑创作者衰减。
  - 优化 Stage 1 过滤顺序与 Stage 3 增量 `max_sim` 缓存。
- **[feedback.py](file://../../mikuinvidious/python/miku/reco/feedback.py)**：新增 `family_counts` / `tname_counts` 统计并统一短分区名边界，与 `ranker.py` 共用“主粮单次踩软降权、两次及以上硬封”规则。
- **[store.py](file://../../mikuinvidious/python/miku/reco/store.py)**：修复 `recent_served_vec_rows` 缺少 `tname_v2` 时未回退 `tname` 的问题；放宽 `get_stable_l3_partition_gaps` 对单兴趣高频分区的补货门槛。
- **YouTube 侧**：按要求**未同步**至 `invidious/reco`。

---

## 2. 参数调优对比与最终固化数值

在隔离数据库副本 `/tmp/recsys_host_sim.db` 上对 `uid=1`（`balanced`）与 `uid=4`（`focused` / `balanced`）跑了连续 3 刷（84 条）仿真对比：

| 参数组 | `uid=1` (`balanced`) | `uid=4` (`focused`) | 结论 |
|---|---|---|---|
| `A_baseline` (`n0=2.0, beta=0.85, cal=0.35, div=0.45`) | `c=0.289`, `adj=0`, `zCnt=10`, `uniq=98.8%`, `maxAuth=1`, 动漫 26 / AI 15 / 数码 8 / 单机 7 | `c=0.568`, `sandbox=47.6% (40/84)`, `uniq=100%`, `maxAuth=1` | 均衡测试账号(uid=1)最均衡，垂类测试账号(uid=4)沙盒略偏保守 |
| `B_cal_mid` (`n0=2.2, beta=0.85, cal=0.45, div=0.35`) | `c=0.328`, `adj=0`, `zCnt=10`, `uniq=98.8%`, `maxAuth=1`, 动漫 31 / AI 12 / 单机 7 / 数码 7 | `c=0.610`, `sandbox=48.8% (41/84)`, `uniq=100%`, `maxAuth=1` | 两者均稳定 |
| `E_opt` (`n0=2.6, beta=1.05, cal=0.50, div=0.35`) | `c=0.399`, `adj=1`, `zCnt=9`, `uniq=98.8%`, `maxAuth=1`, 动漫 39 / AI 9 | `c=0.676`, `sandbox=56.0% (47/84)`, `uniq=100%`, `maxAuth=1` | 垂类测试账号(uid=4)沙盒最高，均衡测试账号(uid=1)动漫略偏高 |
| **最终固化值** (`n0=2.3, beta=0.98, cal=0.48, div=0.35, eps_c_damp=0.85, auth_page_c_gain=0.45, auth_3d_c_gain=0.38`) | 取 `B_cal_mid` 与 `E_opt` 折中 | 取 `B_cal_mid` 与 `E_opt` 折中 | 兼顾双端 |

### 边界场景验证（离线仿真）
- **冷启动（仅 2 条观看记录）**：`c=0.0921`, `eps=0.5861`, `uniq3=100.0%`, `zCnt=12`, `tracks={'B': 33, 'C': 50, 'A': 1}` —— 自动退回高探索模式。
- **均衡测试账号(uid=1)单次误触 MC 视频**：`c=0.2794`, `sandbox=0.0% (0/84)` —— 1 条误触完全不污染首页。

---

## 3. 容器部署与实测结果

已同步代码至 `miku_app`、清理 `miku_redis` 缓存并重启 `miku_app`，实测结果：
- `http://127.0.0.1:8089/` 返回 `302`（服务正常）。
- **`uid=1`（`balanced`）**：输出满 28 条（`c_user=0.346`, `n2_eff=3.868`, `epsilon=0.2229`, `theta_soft_base=0.5823`），`track_counts={'P': 0, 'A': 0, 'B': 21, 'C': 7}`，`max_author=1`、`adj_same=0`、前 3 位为 `['动漫剪辑', '综合', 'AI杂谈']`，核心区分布为 `动漫剪辑(10), 综合(5), AI杂谈(3), 单机主机类游戏(2), 科技数码综合(2), 其他游戏(1)`。
- **`uid=4`（`focused`）**：输出满 28 条（`c_user=0.6283`, `n2_eff=2.602`, `epsilon=0.064`, `theta_soft_base=0.6331`），`track_counts={'P': 0, 'A': 2, 'B': 26, 'C': 0}`（**100% 核心兴趣，0 条无关热门**），`max_author=1`、前 3 位为 `['沙盒类', '同人动画', '非二次元绘画']`，`沙盒类` **15 条（53.6%）**（原为 1.04%）。

---

## 4. 一键回滚命令

```bash
cd ../../mikuinvidious
cp python/miku/reco/ranker.py.bak-before-uacmmr   python/miku/reco/ranker.py
cp python/miku/reco/feedback.py.bak-before-uacmmr python/miku/reco/feedback.py
cp python/miku/reco/store.py.bak-before-uacmmr    python/miku/reco/store.py
docker cp python/miku/reco/ranker.py   miku_app:/app/python/miku/reco/ranker.py
docker cp python/miku/reco/feedback.py miku_app:/app/python/miku/reco/feedback.py
docker cp python/miku/reco/store.py    miku_app:/app/python/miku/reco/store.py
docker exec miku_redis redis-cli del miku_home_feed:1 miku_home_feed:4 miku_home_prev:1 miku_home_prev:4
docker restart -t 3 miku_app
```
