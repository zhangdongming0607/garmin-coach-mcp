# 指标说明：哪些是佳明给的，哪些是我们算的

garmin-coach-mcp 返回的每一个数，都属于下面三类之一，并在返回 JSON 的 `provenance.source` 里标明：

| 标注 | 含义 | 和手表上的数一样吗 |
|---|---|---|
| `garmin` | 佳明官方 Personal API **原样返回**的值，我们只做单位换算和格式化 | 一样 |
| `computed` | 对佳明原始数据（活动摘要、`.fit` 逐秒记录）做的**精确计算**，换谁按同样规则算都是这个数，不是估算 | 手表上多数没有这个指标；有的话口径可能不同（见各节说明） |
| `derived` | 佳明 Personal API **没有开放**的高阶指标，我们用公开运动科学公式**推算**（训练负荷、跑力、成绩预测、准备度、恢复时间） | **不一样**。佳明用的是 Firstbeat 私有算法，我们只能用公开模型逼近 |

每个工具的返回还带一份 `data_sources`，按字段路径列出每个字段属于哪一类（路径越具体越优先），并附一句给 AI 的规则：引用 `derived` 字段时必须注明“推算”，不能说成佳明手表的数。测试 `tests/test_data_sources.py` 保证每个工具返回的每个字段都有标注。

几条原则：

- **大模型一个数都不算**：所有数字都由 `src/garmin_coach_mcp/domain/` 下的纯函数确定性算出，并有单元测试。
- **推算值一定说清楚怎么来的**：下面每个推算指标都列出公式、输入、全部参数的默认值和出处文献。返回 JSON 里的 `provenance.method` 是简要说明，`provenance.doc` 指向本文对应章节。
- **参数全部是具名常量**：本文参数表与代码常量由测试 `tests/test_metrics_doc.py` 自动比对，改了代码没改文档（或反过来）测试会失败。
- **暂不开放调参**：参数目前写在代码里，后续会开放给用户调整，见[参数调整（规划中）](#tuning)。

目录：

1. [佳明原样数据（garmin）](#garmin-data)
2. [确定性计算（computed）](#computed)
   - [单次跑步 .fit 逐秒分析](#fit-analysis)
   - [其他计算](#other-computed)
3. [推算指标（derived）](#derived)
   - [生理锚点：最大心率、静息心率、性别](#physiology)
   - [训练负荷：TRIMP、CTL/ATL/TSB、ACWR](#training-load)
   - [强度分布（80/20）](#intensity-distribution)
   - [跑力 VDOT、成绩预测、训练配速](#running-fitness)
   - [今日准备度（红/黄/绿灯）](#readiness)
   - [预计完全恢复时间](#recovery-time)
4. [参数调整（规划中）](#tuning)
5. [尚未覆盖的指标与路线图](#roadmap)
6. [参考文献](#references)

---

<a id="garmin-data"></a>
## 1. 佳明原样数据（`garmin`）

以下字段直接来自佳明官方 Personal API。中国区连 `personal.connectapi.garmin.cn`，国际区连 `personal.connectapi.garmin.com`，两边字段一致。

| 数据 | 字段 | 接口 | 出现在哪个工具 |
|---|---|---|---|
| 活动摘要 | 名称、运动类型、开始时间（当地/GMT）、距离、移动时长 `movingDuration`、计时时长 `duration`、总经过时长 `elapsedDuration`、平均/最大心率、累计爬升 | 活动搜索 / 活动详情 | `list_recent_runs`、`analyze_run` |
| 训练效果 | 有氧 TE、无氧 TE、训练效果标签 | 同上 | `list_recent_runs`、`analyze_run` |
| 单次训练负荷 | `activityTrainingLoad`（佳明 EPOC 负荷） | 同上 | `get_training_load` 的 `garmin_activity_training_load` |
| 活动 VO2max | `vO2MaxValue` | 同上 | `list_recent_runs` |
| 心率区间时长 | `hrTimeInZone_1..5`（秒） | 同上 | `get_training_load` 的强度分布 |
| 平均步频 | `averageRunningCadenceInStepsPerMinute`（若为单腿值 < 130 则 ×2 换成双脚步频） | 同上 | `list_recent_runs` |
| 每日 VO2max | `vo2MaxPreciseValue` | `maxmet` 每日 | `get_running_fitness` 的 `garmin_vo2max` |
| 睡眠 | 睡眠时长、睡眠分及评级、深睡/REM/浅睡时长、清醒时长 | 每日睡眠 | `check_running_readiness`、`get_recovery_trends` |
| 夜间 HRV | 昨晚平均、5 分钟最高、7 天均值、个人基线平衡区间上下沿、HRV 状态 | 每日 HRV | 同上 |
| 每日汇总 | 静息心率、最低/最高心率、平均压力、步数、身体电量最高/最低/最新、血氧、呼吸 | `dailysummaries` | 同上 |
| 身体电量 | 当日充电/耗电、曲线峰值/低值/最新值 | 身体电量 | `check_running_readiness` |
| 心率区间设置 | 各区间下沿、`maxHeartRateUsed`、`restingHeartRateUsed`、`lactateThresholdHeartRateUsed`、分区方法 | `heartRateZones/v2` | `get_running_fitness`、`analyze_run` |
| 手表分圈 | `.fit` 里的 lap 消息：距离、计时、配速、心率、步频、爬升、触发方式 | 原始 `.fit` 下载 | `analyze_run` 的 `laps` |
| 生理周期 | 周期阶段、周期第几天、周期长度、预测日期（用户记录了才有） | 生理周期汇总 | `get_recovery_trends` |
| 用户资料 | 性别（用于 TRIMP 系数） | 用户设置 | 内部使用 |

> 睡眠阶段占比（如深睡 %）是“阶段时长 ÷ 总睡眠时长”，属于简单换算，仍按佳明数据看待。

---

<a id="computed"></a>
## 2. 确定性计算（`computed`）

这些指标基于佳明原始数据做精确计算。规则固定、结果可复核，**不是估算**。但规则里有阈值（比如多慢算“停下”），阈值都列在参数表里。

<a id="fit-analysis"></a>
### 2.1 单次跑步 `.fit` 逐秒分析

工具：`analyze_run`、`analyze_fit_file`。代码：`domain/fit_analysis.py`。

**移动 / 停顿判定**
- 每两个相邻采样点之间算一段。这段的速度取 `.fit` 的 `enhanced_speed`，没有就取 `speed`，再没有就用距离差 ÷ 时间差。
- 速度 ≥ `MOVING_SPEED_THRESHOLD_MPS`，且两点间隔 ≤ `MAX_SAMPLE_DT_SECONDS`，这段计为**移动**。
- 间隔超过上限视为手表暂停，不计入移动时间。单段计入的时长最多取上限值。
- 总经过时长取“首末采样时间差”和 `.fit` session `total_elapsed_time` 两者的较大值；**停顿时长 = 总经过时长 − 移动时长**。
- 距离取采样累计距离和 session `total_distance` 两者的较大值。
- **移动配速 = 距离 ÷ 移动时长**，**经过配速 = 距离 ÷ 总经过时长**。

**有氧解耦率（Pa:Hr，心率漂移）**
- 移动时长不足 `DECOUPLING_MIN_MOVING_SECONDS` 不计算。
- 移动时长 ≥ `MIN_DURATION_FOR_WARMUP_SKIP_SECONDS` 时，剔除前 `WARMUP_SKIP_SECONDS` 秒热身。
- 只用心率 > 40 bpm 的移动采样，总长不足 `DECOUPLING_MIN_HR_SECONDS` 不计算。
- 按**移动时间**对半分成前后两半，分别求时间加权平均速度和平均心率。
- 效率因子 EF = 速度 ÷ 心率。**解耦率 = (EF前 − EF后) ÷ EF前 × 100%**。
- 分档：< `DECOUPLING_EXCELLENT_PCT` 为极稳；≤ `DECOUPLING_GOOD_PCT` 为达标；≤ `DECOUPLING_MODERATE_PCT` 为轻中度漂移；更高为明显漂移。5% 分界来自 Friel / TrainingPeaks 的有氧耐力经验阈值。

**每公里分段与配速稳定性**
- 采样点跨过整公里时，按距离比例线性插值，把这段的时间、心率、步频拆到两个公里里。
- 最后不足 1 km 的部分，≥ `MIN_PARTIAL_SPLIT_M` 米才单独列出。
- **配速变异系数 CV = 整公里配速总体标准差 ÷ 均值 × 100%**。
- **后半程 − 前半程**：整公里配速按公里数对半分，两半的均值之差（秒/公里，正数 = 后程变慢）。
- 配速策略：差值 < `NEGATIVE_SPLIT_SEC_PER_KM` 为负分段（后程更快）；绝对值 ≤ `EVEN_SPLIT_SEC_PER_KM` 为匀速；否则为后程掉速。

**心率区间时长**
- 用佳明心率区间设置（`heartRateZones/v2` 跑步区间），按移动时间加权累计每个区间的秒数和占比。
- 低于 Z1 下沿计入 Z1，高于 Z5 计入 Z5。
- 拿不到佳明区间时（例如离线分析 `.fit` 并只给了最大心率），按最大心率百分比 `DEFAULT_ZONE_FLOORS_PCT_MAX_HR` 划区间。

**跑姿**
- 步频、步幅、垂直振幅、触地时间都是移动时间加权平均。
- 跑步类运动的步频若 < `SINGLE_LEG_CADENCE_MAX`，判定为单腿值并 ×2。
- 传感器明显异常的值会被丢弃：步幅只保留 0.2–3.0 m，垂直振幅只保留 1–30 cm，触地时间只保留 80–1000 ms。

**自定义区间**（`last_km` / `last_minutes` / `segment_start_km`–`segment_end_km`）
- 在移动数据上截取区间，算区间配速、心率、步频，并给出与全程的差值（配速差为正表示比全程慢，心率差为正表示比全程高）。
- `last_minutes` 按移动时间截取，停顿不计入。

| 参数 | 默认值 | 含义 |
|---|---|---|
| `fit_analysis.MOVING_SPEED_THRESHOLD_MPS` | `0.8` | 低于此速度（约 20'50"/km）视为停下 |
| `fit_analysis.MAX_SAMPLE_DT_SECONDS` | `15.0` | 采样间隔超过此值视为手表暂停 |
| `fit_analysis.WARMUP_SKIP_SECONDS` | `180.0` | 心率漂移计算剔除的热身秒数 |
| `fit_analysis.MIN_DURATION_FOR_WARMUP_SKIP_SECONDS` | `960.0` | 移动时长达到此值才剔除热身 |
| `fit_analysis.DECOUPLING_MIN_MOVING_SECONDS` | `300.0` | 计算心率漂移的最短移动时长 |
| `fit_analysis.DECOUPLING_MIN_HR_SECONDS` | `240.0` | 计算心率漂移所需最少有效心率时长 |
| `fit_analysis.DECOUPLING_EXCELLENT_PCT` | `3.5` | 解耦率“极稳”上限 |
| `fit_analysis.DECOUPLING_GOOD_PCT` | `5.0` | 解耦率“达标”上限 |
| `fit_analysis.DECOUPLING_MODERATE_PCT` | `8.0` | 解耦率“轻中度漂移”上限 |
| `fit_analysis.MIN_PARTIAL_SPLIT_M` | `199.5` | 末段不足 1 km 时单独列出的最短距离 |
| `fit_analysis.NEGATIVE_SPLIT_SEC_PER_KM` | `-3.0` | 后程比前程快超过 3 秒/公里判负分段 |
| `fit_analysis.EVEN_SPLIT_SEC_PER_KM` | `5.0` | 前后程差在 ±5 秒/公里内判匀速 |
| `fit_analysis.SINGLE_LEG_CADENCE_MAX` | `130.0` | 跑步步频低于此值视为单腿值并 ×2 |
| `fit_analysis.DEFAULT_ZONE_FLOORS_PCT_MAX_HR` | `(0.5, 0.6, 0.7, 0.8, 0.9)` | 无佳明区间时 Z1–Z5 下沿占最大心率的比例 |

<a id="other-computed"></a>
### 2.2 其他计算

| 指标 | 计算方式 | 工具 |
|---|---|---|
| 活动列表的移动配速 | 佳明 `averageMovingSpeed`；没有则 距离 ÷ 移动时长 | `list_recent_runs` |
| 活动列表的经过配速、停顿时长 | 距离 ÷ 总经过时长；停顿 = 总经过时长 − 移动时长 | `list_recent_runs` |
| 筛选结果合计 | 匹配活动的距离、移动时长求和 | `list_recent_runs` |
| HRV 近期均值 | 准备度窗口内（默认 14 天，可传 7–28）**今天以前**各晚 HRV 的算术平均，至少 `readiness.MIN_BASELINE_SAMPLES` 晚 | `check_running_readiness` |
| 静息心率基线与偏移 | 窗口内今天以前每日静息心率的算术平均；偏移 = 今天 − 基线 | `check_running_readiness` |
| 近 7 天跑量 | 近 7 天跑步距离、移动时长求和 | `check_running_readiness` |
| 每周汇总 | 按周一到周日分组，对跑量、次数、移动分钟、TRIMP、佳明负荷求和 | `get_training_load` |
| 每日趋势表 | 每日汇总、HRV、睡眠、跑量按日期合并 | `get_recovery_trends` |

---

<a id="derived"></a>
## 3. 推算指标（`derived`）

以下指标佳明 Personal API **没有提供**（中国区实测 `trainingreadiness`、`trainingstatus`、`racepredictions` 等接口全部 404）。我们用公开公式推算，数值**会和手表不同**。每个结果都带 `provenance.source = "derived"` 和免责说明。

<a id="physiology"></a>
### 3.1 生理锚点：最大心率、静息心率、性别

训练负荷和跑力都依赖这三个值。取值有回退顺序，返回 JSON 里的 `max_hr_source` / `resting_hr_source` 会写明实际用的是哪一个。代码：`domain/physiology.py`。

| 值 | 取值顺序 |
|---|---|
| 最大心率 | ① 佳明心率区间设置的 `maxHeartRateUsed`（≥ `physiology.MIN_PLAUSIBLE_MAX_HR` 才采用）→ ② 历史窗口内活动的最高心率 → ③ 默认 `physiology.DEFAULT_MAX_HR` |
| 静息心率 | ① 最近 `physiology.REST_HR_WINDOW_DAYS` 天每日静息心率的**中位数**（至少 `physiology.MIN_REST_HR_SAMPLES` 天，且 > `physiology.MIN_PLAUSIBLE_REST_HR`）→ ② 佳明区间设置的 `restingHeartRateUsed` → ③ 默认 `physiology.DEFAULT_REST_HR` |
| 性别 | 佳明用户资料 `gender`，拿不到默认按男性 |

> 最大心率直接影响 TRIMP 和跑力。如果佳明设置里的最大心率偏高或偏低，推算值会系统性偏差。目前最直接的修正办法是在佳明 Connect 里改心率区间设置，我们下次读取就会用新值。

| 参数 | 默认值 | 含义 |
|---|---|---|
| `physiology.DEFAULT_MAX_HR` | `190` | 无任何数据时的默认最大心率 |
| `physiology.DEFAULT_REST_HR` | `55` | 无任何数据时的默认静息心率 |
| `physiology.MIN_PLAUSIBLE_MAX_HR` | `120` | 低于此值的最大心率设置视为无效 |
| `physiology.MIN_PLAUSIBLE_REST_HR` | `25` | 低于此值的每日静息心率视为无效 |
| `physiology.REST_HR_WINDOW_DAYS` | `14` | 静息心率取中位数的天数 |
| `physiology.MIN_REST_HR_SAMPLES` | `3` | 至少有几天数据才用中位数 |

<a id="training-load"></a>
### 3.2 训练负荷：TRIMP、CTL / ATL / TSB、ACWR

工具：`get_training_load`，`check_running_readiness` 也会用到。代码：`domain/training_load.py`。对应手表上的“训练状态 / 急性负荷”，但算法完全不同。

**① 单次负荷：Banister TRIMP**（所有运动类型都计入）

$$
\text{TRIMP} = t_{\text{移动分钟}} \times HR_r \times k_1 \times e^{k_2 \times HR_r},\qquad HR_r = \frac{HR_{\text{平均}} - HR_{\text{静息}}}{HR_{\text{最大}} - HR_{\text{静息}}}
$$

- $HR_r$ 截断到 [0, 1]。
- 男性 $k_1, k_2$ = 0.64, 1.92；女性 = 0.86, 1.67（Banister 1991）。
- 心率储备（最大 − 静息）≤ `training_load.MIN_HR_RESERVE_BPM`，或活动缺心率时，这次活动不计负荷。
- 每天的负荷 = 当天所有活动 TRIMP 之和。

**② 体能 CTL / 疲劳 ATL / 状态 TSB（PMC 模型）**

$$
\text{ATL}_t = \text{ATL}_{t-1} + \frac{L_t - \text{ATL}_{t-1}}{7},\qquad \text{CTL}_t = \text{CTL}_{t-1} + \frac{L_t - \text{CTL}_{t-1}}{42}
$$

- 拉取的历史 = 报告天数 + `service.LOAD_HISTORY_EXTRA_DAYS` 天。
- 为减少冷启动偏差，CTL/ATL 初值取历史最前 `training_load.SEED_DAYS` 天的日均负荷。
- **TSB = 昨天的 CTL − 昨天的 ATL**，表示今天开练前的状态。
- **CTL 周爬升 = 今天 CTL − 7 天前 CTL**。

**③ 急慢性负荷比 ACWR**

$$
\text{ACWR} = \frac{\text{近 7 天负荷之和}}{\text{近 28 天负荷之和} \div 4}
$$

历史不足 28 天不计算。分档依据 Gabbett 2016：< 0.8 偏低，0.8–1.3 安全，1.3–1.5 偏快，> 1.5 高风险。

**④ 单调性与训练压力（Foster 1998）**
- 单调性 = 近 7 天日负荷均值 ÷ 总体标准差。
- 压力 = 近 7 天负荷之和 × 单调性。
- 单调性 > `training_load.MONOTONY_WARNING` 时给出提醒（训练太单一）。

**⑤ 置信度**：历史 ≥ `training_load.CONFIDENCE_HIGH_DAYS` 天为 high，≥ `training_load.CONFIDENCE_MEDIUM_DAYS` 天为 medium，否则为 low。

**⑥ TSB 分档**

| TSB | 状态 |
|---|---|
| > +15 | fresh：很新鲜，适合比赛；长期如此说明刺激不足 |
| −10 ~ +15 | neutral：维持期 |
| −30 ~ −10 | productive：有效训练区 |
| < −30 | overreaching：疲劳过深 |

> 佳明单次活动自带的 `activityTrainingLoad` 会原样加总一份给你参考（`source = garmin`），但 PMC 模型统一用 TRIMP，保证所有运动口径一致。

| 参数 | 默认值 | 含义 |
|---|---|---|
| `training_load.ATL_DAYS` | `7` | 疲劳 ATL 时间常数（天） |
| `training_load.CTL_DAYS` | `42` | 体能 CTL 时间常数（天） |
| `training_load.SEED_DAYS` | `28` | 初值取前多少天的日均负荷 |
| `training_load.TRIMP_COEFFICIENTS["male"]` | `(0.64, 1.92)` | 男性 TRIMP 系数 k1, k2 |
| `training_load.TRIMP_COEFFICIENTS["female"]` | `(0.86, 1.67)` | 女性 TRIMP 系数 k1, k2 |
| `training_load.MIN_HR_RESERVE_BPM` | `20` | 心率储备不超过此值时不计 TRIMP |
| `training_load.ACWR_LOW` | `0.8` | ACWR 偏低分界 |
| `training_load.ACWR_CAUTION` | `1.3` | ACWR 安全区上限 |
| `training_load.ACWR_HIGH` | `1.5` | ACWR 高风险分界 |
| `training_load.TSB_FRESH` | `15.0` | TSB 高于此值为 fresh |
| `training_load.TSB_NEUTRAL_FLOOR` | `-10.0` | TSB neutral 下限 |
| `training_load.TSB_OVERREACHING` | `-30.0` | TSB 低于此值为疲劳过深 |
| `training_load.MONOTONY_WARNING` | `2.0` | 单调性提醒阈值 |
| `training_load.CONFIDENCE_HIGH_DAYS` | `90` | 高置信度所需历史天数 |
| `training_load.CONFIDENCE_MEDIUM_DAYS` | `42` | 中置信度所需历史天数 |
| `service.LOAD_HISTORY_EXTRA_DAYS` | `90` | 在报告窗口之外额外拉取的历史天数 |

<a id="intensity-distribution"></a>
### 3.3 强度分布（80/20）

工具：`get_training_load` 的 `intensity_distribution`。

- 活动带佳明 `hrTimeInZone_1..5` 时，直接用佳明给的各区间秒数（`source = garmin`）。
- 没有时，把整次活动的移动时长归入其**平均心率**所在区间（`source = derived`，比较粗略）。两种都有则标为 mixed。
- 低强度 = Z1+Z2，中强度 = Z3，高强度 = Z4+Z5，各取占比。
- 分布类型（参考 Seiler 2010 的强度分布研究）：
  - 低 ≥ 75% 且中 ≤ 10%：两极化。
  - 低 ≥ 70%：金字塔。
  - 中 ≥ 25%：灰区偏多。
  - 其余：高强度偏多。

| 参数 | 默认值 | 含义 |
|---|---|---|
| `training_load.POLARIZED_MIN_LOW_PCT` | `75.0` | 两极化：低强度占比下限 |
| `training_load.POLARIZED_MAX_MODERATE_PCT` | `10.0` | 两极化：中强度占比上限 |
| `training_load.PYRAMIDAL_MIN_LOW_PCT` | `70.0` | 金字塔：低强度占比下限 |
| `training_load.THRESHOLD_HEAVY_MIN_MODERATE_PCT` | `25.0` | 灰区偏多：中强度占比下限 |

<a id="running-fitness"></a>
### 3.4 跑力 VDOT、成绩预测、训练配速

工具：`get_running_fitness`。代码：`domain/fitness.py`。对应手表上的 VO2max 和比赛预测，但算法不同。佳明自己的 VO2max 会在 `garmin_vo2max` 里**并排给出**（`source = garmin`），方便对照。

**① 哪些跑步参与估算**
- 必须是跑步，且不属于 `fitness.EXCLUDED_SPORTS`（越野、超马、跑步机、室内、虚拟跑）。
- 距离 ≥ `fitness.MIN_RUN_DISTANCE_M` 米，移动时长 ≥ `fitness.MIN_RUN_SECONDS` 秒，带平均心率。
- 每公里爬升 ≤ `fitness.MAX_GAIN_M_PER_KM` 米（爬坡会让心率相对配速偏高）。
- 平均心率 / 最大心率 ≥ `fitness.MIN_HR_FRACTION`（心率太低时心率→耗氧映射噪声太大）。

**② 单次估算（心率模型，Runalyze 思路）**

$$
\text{VO}_2(v) = -4.60 + 0.182258\,v + 0.000104\,v^2 \quad (v\ \text{单位 m/min，Daniels–Gilbert 跑步耗氧方程})
$$

$$
\%\text{VO}_2\text{max} = \frac{\%HR_{\max} - 0.37}{0.64}\ \ (\text{Swain 1994}),\qquad \text{估算 VO}_2\text{max} = \frac{\text{VO}_2(v)}{\%\text{VO}_2\text{max}}
$$

- $v$ = 距离 ÷ 移动时长。
- $\%\text{VO}_2\text{max}$ ≤ `fitness.MIN_VO2_FRACTION` 时丢弃，> 1 时按 1 算。

**③ 当前跑力**
- 近 `fitness.FITNESS_WINDOW_DAYS` 天各次估算值，**按移动时长加权平均**。
- 再往前一个同长窗口的加权平均用来算趋势：差值 ≥ `fitness.TREND_STABLE_BAND` 为上升，≤ 负值为下降，其余为持平。

**④ 比赛强度校准**
- 近 `fitness.RACE_EFFORT_LOOKBACK_DAYS` 天内，如果有平均心率 ≥ `fitness.RACE_EFFORT_HR_FRACTION` × 最大心率的跑步，视为比赛强度。
- 用它的纯配速算 VDOT（Daniels–Gilbert）：

$$
\text{VDOT} = \frac{\text{VO}_2(v)}{0.8 + 0.1894393\,e^{-0.012778\,t} + 0.2989558\,e^{-0.1932605\,t}}\quad (t\ \text{为分钟})
$$

- 取 VDOT 最高的一次，**校准系数 = 该次纯配速 VDOT ÷ 该次心率模型估算值**，限制在 [`fitness.CALIBRATION_FACTOR_MIN`, `fitness.CALIBRATION_FACTOR_MAX`]。
- 当前跑力 = 心率模型加权值 × 校准系数。
- 没有比赛强度跑步时不校准，置信度最高只给 medium；只有比赛强度跑步、没有心率模型估算时，直接用比赛 VDOT。

**⑤ 置信度**：窗口内参与估算的跑步 ≥ `fitness.CONFIDENCE_HIGH_RUNS` 次为 high，≥ `fitness.CONFIDENCE_MEDIUM_RUNS` 次为 medium，否则为 low。

**⑥ 成绩预测**：对 5K / 10K / 半马 / 全马，用二分法反解上面的 VDOT 方程，求出“VDOT 等于当前跑力”的完赛时间。已对照 Daniels 表校验：VDOT 50 → 10K 41:21。

**⑦ 训练配速**：求耗氧 = 当前跑力 × 比例时对应的配速，比例取 Daniels 各强度区间的代表值。马拉松配速 = 全马预测时间 ÷ 42.195。已校验：VDOT 50 → T 4'15"、I 3'55"。

| 参数 | 默认值 | 含义 |
|---|---|---|
| `fitness.MIN_RUN_DISTANCE_M` | `3000.0` | 参与估算的最短距离（米） |
| `fitness.MIN_RUN_SECONDS` | `900` | 参与估算的最短移动时长（秒） |
| `fitness.MIN_HR_FRACTION` | `0.65` | 平均心率占最大心率的下限 |
| `fitness.MAX_GAIN_M_PER_KM` | `15.0` | 每公里爬升上限（米） |
| `fitness.EXCLUDED_SPORTS` | `{"trail_running", "ultra_run", "treadmill_running", "indoor_running", "virtual_run"}` | 不参与估算的运动类型 |
| `fitness.SWAIN_HR_INTERCEPT` | `0.37` | Swain 公式截距 |
| `fitness.SWAIN_HR_SLOPE` | `0.64` | Swain 公式斜率 |
| `fitness.MIN_VO2_FRACTION` | `0.3` | %VO2max 低于此值丢弃 |
| `fitness.FITNESS_WINDOW_DAYS` | `30` | 跑力加权窗口（天） |
| `fitness.TREND_STABLE_BAND` | `0.5` | 趋势判为持平的变化幅度 |
| `fitness.RACE_EFFORT_LOOKBACK_DAYS` | `60` | 找比赛强度跑步的回溯天数 |
| `fitness.RACE_EFFORT_HR_FRACTION` | `0.88` | 平均心率达到最大心率的此比例视为比赛强度 |
| `fitness.CALIBRATION_FACTOR_MIN` | `0.8` | 校准系数下限 |
| `fitness.CALIBRATION_FACTOR_MAX` | `1.1` | 校准系数上限 |
| `fitness.CONFIDENCE_HIGH_RUNS` | `6` | 高置信度所需跑步次数 |
| `fitness.CONFIDENCE_MEDIUM_RUNS` | `3` | 中置信度所需跑步次数 |
| `fitness.TRAINING_PACE_VDOT_FRACTIONS["easy_slow"]` | `0.62` | 轻松跑慢端（占 VDOT 耗氧比例） |
| `fitness.TRAINING_PACE_VDOT_FRACTIONS["easy_fast"]` | `0.72` | 轻松跑快端 |
| `fitness.TRAINING_PACE_VDOT_FRACTIONS["threshold"]` | `0.88` | 乳酸阈值跑 T |
| `fitness.TRAINING_PACE_VDOT_FRACTIONS["interval"]` | `0.975` | 间歇跑 I |
| `fitness.TRAINING_PACE_VDOT_FRACTIONS["repetition"]` | `1.05` | 重复跑 R |
| `fitness.RACE_DISTANCES_M["5k"]` | `5000.0` | 5K 距离（米） |
| `fitness.RACE_DISTANCES_M["10k"]` | `10000.0` | 10K 距离 |
| `fitness.RACE_DISTANCES_M["half_marathon"]` | `21097.5` | 半马距离 |
| `fitness.RACE_DISTANCES_M["marathon"]` | `42195.0` | 全马距离 |

**已知差异**：真机实测推算跑力 45.2（未校准），佳明 VO2max 51.7。差距来自三方面：两边算法不同；最近没有比赛强度跑步可以校准；最大心率取自佳明设置值 201，如果偏高，算出的 %HRmax 偏低，跑力也会偏低。

<a id="readiness"></a>
### 3.5 今日准备度（红/黄/绿灯）

工具：`check_running_readiness`。代码：`domain/readiness.py`。对应手表上的“训练准备度”，但这里是**透明的规则打分**，每一条加减分都写进返回的 `risk_flags` / `positive_signals`。

**打分**：从 `readiness.BASE_SCORE` 分起，逐项加减，最后截断到 0–100。

| 检查项 | 红灯条件 | 黄灯条件 | 加分条件 |
|---|---|---|---|
| 睡眠（佳明） | 睡眠 < 5.5 h 或睡眠分 < 50 | 睡眠 < 6.5 h 或睡眠分 < 68 | 睡眠 ≥ 7.5 h 且睡眠分 ≥ 80（或无分） |
| 夜间 HRV（佳明） | 佳明 HRV 状态为 LOW/POOR，或低于佳明基线下沿超过 4 ms | 状态为 UNBALANCED，或低于基线下沿；或比近期均值低 14% 以上 | 其余情况 |
| 静息心率 | 比基线高 ≥ 6 bpm | 比基线高 ≥ 3.5 bpm | — |
| 身体电量峰值（佳明） | < 45 | < 65 | ≥ 65 |
| 当前身体电量（佳明） | — | < 25 | — |
| 近期大负荷 | — | 最近 2 次跑步中有 ≥ 10 km 或有氧 TE ≥ 3.8 | — |
| ACWR（推算） | — | > 1.3（> 1.5 扣分更多） | — |
| TSB（推算） | — | < −30 | > +5 仅记为积极信号，不加分 |

**判灯**
- 睡眠、HRV、静息心率、身体电量峰值**全部缺失** → unknown，提示先同步手表。
- 有 1 个红灯项且总分 < `readiness.RED_SCORE_CUTOFF`，或有 2 个及以上红灯项 → **红灯**：建议休息、拉伸或散步。
- 否则，有任一黄灯项或总分 < `readiness.YELLOW_SCORE_CUTOFF` → **黄灯**：只做轻松有氧（Z2）。
- 其余 → **绿灯**：可以按计划上质量课。
- 恢复等级：红灯 = not_recovered，黄灯 = partially_recovered，绿灯 = recovered。

| 参数 | 默认值 | 含义 |
|---|---|---|
| `readiness.BASE_SCORE` | `80.0` | 起始分 |
| `readiness.RED_SCORE_CUTOFF` | `58` | 单个红灯项时，总分低于此值判红灯 |
| `readiness.YELLOW_SCORE_CUTOFF` | `74` | 总分低于此值判黄灯 |
| `readiness.MIN_BASELINE_SAMPLES` | `3` | HRV / 静息心率基线至少需要几天 |
| `readiness.SLEEP_RED_HOURS` | `5.5` | 睡眠红灯时长（小时） |
| `readiness.SLEEP_RED_SCORE` | `50` | 睡眠红灯分数 |
| `readiness.SLEEP_YELLOW_HOURS` | `6.5` | 睡眠黄灯时长 |
| `readiness.SLEEP_YELLOW_SCORE` | `68` | 睡眠黄灯分数 |
| `readiness.SLEEP_BONUS_HOURS` | `7.5` | 睡眠加分时长 |
| `readiness.SLEEP_BONUS_SCORE` | `80` | 睡眠加分分数 |
| `readiness.HRV_RED_MARGIN_BELOW_BASELINE_MS` | `4.0` | 低于佳明基线下沿超过此值判红灯 |
| `readiness.HRV_DROP_VS_MEAN_RATIO` | `0.86` | 低于近期均值的此比例判黄灯（即下跌超 14%） |
| `readiness.RHR_RED_DELTA_BPM` | `6.0` | 静息心率升高红灯阈值 |
| `readiness.RHR_YELLOW_DELTA_BPM` | `3.5` | 静息心率升高黄灯阈值 |
| `readiness.BODY_BATTERY_RED_PEAK` | `45` | 身体电量峰值红灯阈值 |
| `readiness.BODY_BATTERY_YELLOW_PEAK` | `65` | 身体电量峰值黄灯阈值 |
| `readiness.BODY_BATTERY_LOW_LATEST` | `25` | 当前身体电量偏低阈值 |
| `readiness.HARD_RUN_MIN_KM` | `10.0` | 大负荷跑步的距离门槛 |
| `readiness.HARD_RUN_MIN_AEROBIC_TE` | `3.8` | 大负荷跑步的有氧 TE 门槛 |
| `readiness.HARD_RUN_RECENT_COUNT` | `2` | 检查最近几次跑步 |
| `readiness.TSB_FRESH_POSITIVE` | `5.0` | TSB 高于此值记为积极信号 |
| `readiness.SCORE_ADJUSTMENTS["sleep_red"]` | `-25.0` | 睡眠红灯扣分 |
| `readiness.SCORE_ADJUSTMENTS["sleep_yellow"]` | `-12.0` | 睡眠黄灯扣分 |
| `readiness.SCORE_ADJUSTMENTS["sleep_good"]` | `6.0` | 睡眠充足加分 |
| `readiness.SCORE_ADJUSTMENTS["hrv_red"]` | `-24.0` | HRV 红灯扣分 |
| `readiness.SCORE_ADJUSTMENTS["hrv_yellow"]` | `-13.0` | HRV 低于平衡区间扣分 |
| `readiness.SCORE_ADJUSTMENTS["hrv_drop_vs_mean"]` | `-12.0` | HRV 较近期均值大跌扣分 |
| `readiness.SCORE_ADJUSTMENTS["hrv_good"]` | `5.0` | HRV 良好加分 |
| `readiness.SCORE_ADJUSTMENTS["rhr_red"]` | `-20.0` | 静息心率红灯扣分 |
| `readiness.SCORE_ADJUSTMENTS["rhr_yellow"]` | `-10.0` | 静息心率黄灯扣分 |
| `readiness.SCORE_ADJUSTMENTS["body_battery_red"]` | `-18.0` | 身体电量红灯扣分 |
| `readiness.SCORE_ADJUSTMENTS["body_battery_yellow"]` | `-8.0` | 身体电量黄灯扣分 |
| `readiness.SCORE_ADJUSTMENTS["body_battery_good"]` | `4.0` | 身体电量充足加分 |
| `readiness.SCORE_ADJUSTMENTS["body_battery_low_latest"]` | `-10.0` | 当前身体电量偏低扣分 |
| `readiness.SCORE_ADJUSTMENTS["recent_hard_run"]` | `-8.0` | 近期大负荷扣分 |
| `readiness.SCORE_ADJUSTMENTS["acwr_high"]` | `-12.0` | ACWR > 1.5 扣分 |
| `readiness.SCORE_ADJUSTMENTS["acwr_caution"]` | `-6.0` | ACWR 1.3–1.5 扣分 |
| `readiness.SCORE_ADJUSTMENTS["tsb_overreaching"]` | `-10.0` | TSB < −30 扣分 |

> 这些阈值是教练经验值，不来自单一文献，所以最值得按个人情况调整。比如静息心率天生波动大的人，3.5 bpm 的黄灯阈值可能太敏感。

<a id="recovery-time"></a>
### 3.6 预计完全恢复时间

工具：`check_running_readiness` 的 `recovery_time`（只在查询“今天”时给出）。代码：`domain/recovery_time.py`。对应手表上的“恢复时间”，但算法不同。

取下面三项的**最大值**，`drivers` 字段会说明是哪一项决定的：

1. **最近一次训练**：在最近 `recovery_time.LOOKBACK_HOURS` 小时内结束的活动中，按佳明 TE（有氧/无氧取较大者）查表得到建议恢复时长，减去训练结束后已经过去的时间，取剩余最多的那次。分档见下表 `recovery_time.TE_RECOVERY_TIERS`（TE 2.0–2.9 → 12 h，3.0–3.9 → 24 h，4.0–4.9 → 48 h，≥ 5.0 → 72 h），这是常见教练经验，不是佳明的算法。
2. **累计负荷**：假设接下来完全休息，按 PMC 模型连续衰减，$\text{TSB}(t) = \text{CTL}\,e^{-t/42} - \text{ATL}\,e^{-t/7}$，求 TSB 回到 ≥ `recovery_time.TSB_RECOVERED_THRESHOLD` 所需的时间。最多投影 `recovery_time.MAX_PROJECTION_DAYS` 天。
3. **生理兜底**：当天准备度为红灯时，至少 `recovery_time.RED_FLOOR_HOURS` 小时。

时间计算用活动的 `startTimeGMT`，与本机时区无关；“完全恢复时刻”按运动当地时间输出。

| 参数 | 默认值 | 含义 |
|---|---|---|
| `recovery_time.LOOKBACK_HOURS` | `96` | 往回看多少小时内的训练 |
| `recovery_time.TE_RECOVERY_TIERS` | `((5.0, 72.0), (4.0, 48.0), (3.0, 24.0), (2.0, 12.0))` | (TE 下限, 建议恢复小时) |
| `recovery_time.TSB_RECOVERED_THRESHOLD` | `-10.0` | TSB 回到此值视为负荷层面已恢复 |
| `recovery_time.MAX_PROJECTION_DAYS` | `60` | 负荷投影最长天数 |
| `recovery_time.RED_FLOOR_HOURS` | `24.0` | 红灯时的最少恢复小时 |

---

<a id="tuning"></a>
## 4. 参数调整（规划中）

**现在**：上面所有参数都是代码里的具名常量，暂不开放给用户修改。已经可以间接调整的有：

| 想调的 | 现在的办法 |
|---|---|
| 最大心率、静息心率、心率区间、乳酸阈值心率 | 在佳明 Connect 里修改心率区间设置，本工具每次读取最新设置 |
| 准备度的基线天数 | `check_running_readiness` 的 `baseline_days` 参数（7–28 天） |
| 训练负荷报告窗口 | `get_training_load` 的 `days` 参数（7–120 天） |
| “今天”按哪个时区算 | 环境变量 `GARMIN_TIMEZONE` |

**后续**：计划通过本地配置文件开放调参。原则如下：

- 只开放有个体差异的参数，优先开放这些：
  - 最大心率、静息心率覆盖值（不想改佳明设置时用）；
  - TRIMP 性别系数；
  - CTL/ATL 时间常数；
  - 准备度各项红黄灯阈值和加减分；
  - TE 恢复时长分档。
- 跑力的校准系数希望逐步自动化：用 `.fit` 逐秒数据找出最佳的 10–30 分钟强度段，自动校准，减少手动调参。
- 改过的参数会写进返回 JSON 的 `provenance`，让大模型和用户都知道“这次用的不是默认值”。

**欢迎帮忙校准**：发现推算值和手表、实际比赛成绩差得多，请[提交校准反馈](https://github.com/zhangdongming0607/garmin-coach-mcp/issues/new?template=calibration.yml)，写明两边的数和手表型号。默认参数会根据这些反馈调整，调整记录同样公开。

---

<a id="roadmap"></a>
## 5. 尚未覆盖的指标与路线图

| 指标 | 佳明手表 | 佳明 Personal API | 高驰 | 本工具 |
|---|---|---|---|---|
| 训练准备度 | 有 | 无 | 有类似 | 已推算（[3.5](#readiness)） |
| 训练状态 / 急性负荷 | 有 | 无 | 有类似（基础体能 / 负荷影响 / 疲劳度） | 已推算 CTL/ATL/TSB/ACWR（[3.2](#training-load)） |
| 恢复时间 | 有 | 无 | 有 | 已推算（[3.6](#recovery-time)） |
| 比赛预测 | 有 | 无 | 有 | 已推算（[3.4](#running-fitness)） |
| VO2max | 有 | 有 | 有 | 原样提供，并与推算跑力并排对照 |
| 强度分布 | 有（负荷焦点） | 部分（区间时长） | 有 | 已提供（[3.3](#intensity-distribution)） |
| 阈值心率 / 阈值配速自动识别 | 有（需测试） | 只有设置值 | 有 | **计划中**：从 `.fit` 找持续 20–60 分钟的稳定高强度段 |
| 马拉松能力评级 | 无 | 无 | 有 | **计划中**：基于跑力与近期长距离、周跑量，用我们自己的命名 |
| 负荷焦点（低有氧 / 高有氧 / 无氧） | 有 | 无 | 部分 | **计划中**：按佳明 TE 与心率区间推算 |
| 耐力分数 / 爬坡分数 | 有 | 无 | 无 | 暂不做 |
| 训练计划写入手表 | 有 | **无（只读）** | 有 | 官方 API 不支持，暂不做 |

新增推算指标沿用本文格式：公式、输入、参数表（与代码常量自动比对）、参考文献、单元测试缺一不可。

---

<a id="references"></a>
## 6. 参考文献

- Banister EW (1991). Modeling elite athletic performance. In: *Physiological Testing of Elite Athletes*. Human Kinetics. — TRIMP 与冲量-响应模型。
- Coggan A / TrainingPeaks. Performance Manager Chart（CTL 42 天 / ATL 7 天 / TSB）。
- Foster C (1998). Monitoring training in athletes with reference to overtraining syndrome. *Med Sci Sports Exerc* 30(7):1164–1168. — 单调性与训练压力。
- Gabbett TJ (2016). The training—injury prevention paradox: should athletes be training smarter and harder? *Br J Sports Med* 50:273–280. — ACWR 分区。
- Daniels J, Gilbert J (1979). *Oxygen Power: Performance Tables for Distance Runners*；Daniels J. *Daniels' Running Formula*. — 跑步耗氧方程、可持续 %VO2max、VDOT 与训练配速。
- Swain DP et al. (1994). Target heart rates for the development of cardiorespiratory fitness. *Med Sci Sports Exerc* 26(1):112–116. — %HRmax 与 %VO2max 的线性关系。
- Runalyze. Effective VO2max 与个人校准系数的思路。
- Friel J. *The Triathlete's Training Bible*；TrainingPeaks. Aerobic decoupling (Pa:Hr)。
- Seiler S (2010). What is best practice for training intensity and duration distribution in endurance athletes? *Int J Sports Physiol Perform* 5(3):276–291. — 强度分布。
