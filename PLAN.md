# garmin-coach-mcp · 项目规划与交接文档（PLAN）

> 创建日期：2026-12-08
> 目标：打造一个**基于佳明官方 Personal API、原生适配中国区（`garmin.cn`）、所有运动指标由 Python 纯函数确定性计算**的轻量跑步教练 MCP Server 与 CLI，解决现有社区佳明 MCP 臃肿且登录脆弱的问题。

---

## 一、为什么要自己做一个？（现有社区方案的痛点）

在接入佳明数据到 Hermes / AI 助手时，实测发现社区现有两类方案各有硬伤：

1. **老牌逆向方案（如 `Taxuspt/garmin_mcp`）**：
   - **逆向登录极易踩坑**：依赖 `python-garminconnect` 模拟账密 + 两步验证（MFA）登录，中国区手机号 MFA 在原库中存在通道写死 `email`、跨进程恢复丢 Cookie、海外代理触发国内机房断连等一连串坑；
   - **工具严重膨胀**：默认暴露 155 个工具（高尔夫、徽章、女性健康、力量器械全混在一起），返回冗长原始 JSON，挤占上下文窗口。
2. **薄封装官方 API 方案（如 `Mason-Levyy/garmin-personal-mcp`）**：
   - 仅把佳明 2026 年开放的官方 `Garmin Personal API` 原样透传，不做 `.fit` 逐秒数据确定性计算；
   - 比如跑步中途等红灯/停顿休息导致总时长失真（例如跑 10km 实际移动 55 分钟、总经过时长近 2 小时）、前后半程心率漂移（有氧解耦率 `Pa:Hr %`）、每公里精确分段掉速等，直接把原始点丢给 LLM 心算必出错。

---

## 二、当前已完成状态（V0.1 骨架已落盘并全绿通过 13 条单测）

项目已创建在 `/Users/damon/code/garmin-coach-mcp` 并注册进 T3 Code 侧边栏，代码与离线单测（`uv run pytest -q` 13 passed）均已就绪：

- **官方网关与国区直连（`src/garmin_coach_mcp/config.py`, `gateway.py`）**：
  - 基于佳明官方 `garmin-connect-personal-api-python`（`>=1.1.0`）；
  - 默认 `GARMIN_REGION=cn` 路由至 `https://personal.connectapi.garmin.cn`（已实测国区官方 Token 端点在线），且**国区默认 `session.trust_env = False` 自动绕过本机海外环境变量代理**；支持 `GARMIN_REGION=com` 切国际区；
  - 按区服隔离 Bearer Token 缓存文件，内置 `HTTP 401` 自动强刷重试与跨 28 天日期窗口自动分块。
- **确定性指标纯函数层（`src/garmin_coach_mcp/domain/`）**：
  - `formatting.py`：配速（`m/s -> mm'ss"/km`）、距离、时长格式化；
  - `fit_analysis.py`：内存解压原始 `.fit` ZIP，逐秒分离**有效移动时长 vs 停顿/等红灯时长**，计算**前后半程心率漂移（有氧解耦率 `Pa:Hr %`）**、跨公里边界线性插值的 1km 分段配速与变异系数（`CV%`）、Z1–Z5 心率区间滞留时长、步频（自动兼容佳明单腿 rpm × 2）/ 步幅 / 垂直振幅 / 触地时间；
  - `readiness.py`：聚合睡眠、夜间 HRV vs 个人基线、静息心率较 14 天基线偏移、身体电量与近 7 天跑量负荷，输出红/黄/绿灯及逐条可溯源风险提示。
- **7 个高信噪比 MCP 工具与 CLI（`server.py`, `cli.py`, `service.py`）**：
  - MCP 工具（`mcp 2.x` `MCPServer`）：`garmin_auth_status`、`list_recent_runs`、`analyze_run`、`check_running_readiness`、`get_recovery_trends`、`get_runner_profile`、`analyze_fit_file`；
  - CLI：`uv run garmin-coach set-key | status | runs | analyze | readiness | trends | profile | fit`。

---

## 二点五、V0.2 进展（2026-12-08）：读能力对标高驰

### 竞品与接口调研结论
- **高驰官方 MCP**：远程 URL + OAuth，读（活动/睡眠/HRV/训练负荷/体能/比赛预测）+ 写（4–16 周计划、课表同步日历）。
- **佳明 Personal API**：仅约 26 个只读 GET 接口（已核对官方 SDK `client.py`），**没有** Training Readiness / Training Status / 急慢性负荷 / 比赛预测 / 写课表；认证只能是用户自己在网页生成 API Key（个人无 OAuth）。
- **Taxuspt/garmin_mcp（1.6k star）**：靠 `python-garminconnect` 模拟 App SSO 登录（5 种登录策略 + TLS 指纹轮换）调用 `connectapi.garmin.com` 内部 `/metrics-service/...` 接口，所以能读到佳明原生准备度/训练状态/比赛预测等 300+ 数据，并支持写课表；代价是登录脆弱、国区 MFA 坑、429 限流。
- **它会不会接官方 API**：PR #481（Personal API 后端）已于 2026-11-14 关闭未合并；`python-garminconnect` issue #476 维护者明确拒绝（“只有 35 个数据点，对本库没用”）。→ 我们的价值在“国区直连 + 确定性推算 + 接入体验”，不在“能调官方 API”本身。

### 产品决策
- **写课表本期不做**，先把读做好。
- 高阶指标走 **A 方案：纯官方 + 自己推算**，所有推算值带 `provenance`（`source: garmin | derived` + 方法说明 + 免责声明）。
- B 方案（检测到本机 `~/.garminconnect` token 时，只读补充佳明原生指标做对照）留作后续可选增强。

### 已完成（31 条单测全绿）
- `domain/training_load.py`：Banister TRIMP → ATL(7d)/CTL(42d)/TSB（PMC），ACWR（7d ÷ 28d 周均），Foster 单调性/压力，CTL 周爬升率，周汇总，Z1–2/Z3/Z4–5 强度分布（优先佳明 `hrTimeInZone_*`，否则按均心率归区）。
- `domain/fitness.py`：跑力 VDOT（Daniels-Gilbert 耗氧 ÷ Swain %HRmax→%VO2max，30 天按时长加权；若 60 天内有比赛强度跑步则用其计算个人校准系数），5K/10K/半马/全马预测，E/M/T/I/R 配速；已对照 Daniels 表校验（VDOT 50 → 10K 41:21、T 4'15"、I 3'55"）。
- `domain/physiology.py`：最大心率/静息心率/性别取值及回退来源。
- `domain/readiness.py`：新增 ACWR/TSB 负荷闸门、`recovery_level`、`provenance`。
- MCP 工具 8 个：`get_runner_profile` → `get_running_fitness`，新增 `get_training_load`；CLI 新增 `load`、`fitness`（`profile` 为别名）。

### 真机实测（2026-12-08，国区 Key 已配置，Forerunner 970）
- 电脑端登录 `connect.garmin.cn` 被 429，用手机网络创建 Key 成功 → 限流针对电脑这边的网络出口。
- `status / runs / load / fitness / readiness / trends` 全部跑通，单次 4–7 秒。
- **原生指标试探结论（已定案）**：用官方 SDK `client.get()` + 官方 Token 请求 `/metrics-service/metrics/trainingreadiness`、`trainingstatus/aggregated`、`racepredictions/latest`、`endurancescore`、`hillscore`、`maxmet/latest`，国区**全部 404**。→ 高阶指标只能自己推算（A 方案）。
- 已确认可用字段：活动摘要含 `hrTimeInZone_1..5`、`activityTrainingLoad`、`vO2MaxValue`、`aerobicTrainingEffect`；`maxmet/daily` 返回佳明 VO2max（实测 51.7）。
- **修复**：Personal API v2 `dailysummaries` 是嵌套结构（`heartRate.restingValue`、`stress.avgLevel`、`bodyBattery.maxValue`…），原解析按扁平字段导致静息心率/压力/身体电量为空；已兼容两种格式并加回归测试（32 passed）。
- 待观察：推算跑力 VDOT 45.2（未校准）vs 佳明 VO2max 51.7，差距来自算法不同 + 缺少比赛强度跑步校准 + 最大心率取自设置值 201；后续考虑用 `.fit` 逐秒数据找最佳 10–30 分钟强度段做校准。

### 高驰官方 MCP 对标（核对 coroslab/COROS-MCP `docs/zh/tools.md`）
- 共 **34 个工具：26 读 + 8 写**（运动记录 6、健康恢复 10、体能/负荷 2、计划课程读 6 + 写 7、路线上传 1、资料设备 2）。限制：HRV/日内压力单次 ≤ 7 天、恢复状态无历史、FIT 24h ≤ 50 个、返回为文本摘要。
- 火的原因：上架 ChatGPT/Claude/豆包/Workbuddy 官方目录一键 OAuth（30 天令牌 + 180 天刷新）、读写闭环（AI 排课直达手表）、官方“数据归你”叙事、中文平台覆盖。GitHub 仅 ~94 star，火在用户侧而非开发者侧 → **接入体验与可落地结论比工具数量重要**。
- 只读补齐（已完成，43 passed）：
  - `list_recent_runs` 多条件筛选：sport（running/all/typeKey）、距离、移动时长、配速区间、名称关键字，回溯最多 365 天（`domain/activity_filters.py`）。
  - `analyze_run` / `analyze_fit_file`：新增手表分圈表（`.fit` lap 消息）与自定义区间（`segment_start_km/segment_end_km`、`last_km`、`last_minutes`），返回区间配速/心率及与全程差值（`domain/fit_analysis.py`）。
  - `check_running_readiness` 新增推算“预计完全恢复时间”：max(最近训练 TE 分档时长 − 已过时间, PMC 投影 TSB 回到 −10, 红灯至少 24h)（`domain/recovery_time.py`）。
  - `get_recovery_trends` 在用户记录生理周期时附带周期阶段（`domain/cycle.py`，佳明官方数据）。
- 仍无法对标：训练计划/日历读写（佳明 Personal API 不提供）。
- 真机验证（Forerunner 970）：筛选 `--min-km 9 --faster-than 5:20` 命中 9 次；最新一跑分圈 11 圈、最后 2 km 配速 5'12"（比全程快 6 秒/km、心率高 12 bpm）、有氧解耦 4.98%；预计恢复 43 小时（TE 4.2）。
- **时区修复**：活动时间是运动当地时间而本机可能在别的时区——恢复时间改用 `startTimeGMT` 计算、按运动当地时间输出；“今天”默认按运动员时区（`GARMIN_TIMEZONE` 优先，国区默认 Asia/Shanghai）。

### 指标透明化（2026-12-08，184 passed）
- 产品定位：**补齐佳明官方 API 不提供的高阶指标，每个数标明来源与算法、可复算**；不说“模拟佳明”（私有算法复刻不了，数值必然不同）。
- `provenance` 三级：`garmin`（原样）/ `computed`（对原始数据精确计算，如 `.fit` 分析）/ `derived`（模型推算）；推算结果带 `doc` 字段指向 `docs/METRICS.md` 对应章节。
- 所有阈值、系数从函数体提为模块级具名常量（行为不变），`docs/METRICS.md` 列出每个指标的公式、输入、参数默认值、文献与已知差异。
- `tests/test_metrics_doc.py`：文档参数表 ↔ 代码常量逐行比对、代码新增常量必须进文档、文档锚点必须存在；`tests/test_metric_rules.py` 补齐各分档边界、准备度打分可加总、校准系数截断等单测。
- 调参暂不开放（规划见 `docs/METRICS.md#tuning`）；路线图：阈值心率/配速自动识别 → 马拉松能力评级 → 负荷焦点。

### 逐字段来源标注 + 面向人的安装与主页（2026-12-08，201 passed）
- 每个工具返回都带 `data_sources`（`domain/provenance.data_sources`）：按字段路径分 `garmin` / `computed` / `derived`，最具体路径优先，附给 AI 的规则（推算值必须注明“推算”）；server instructions 与 7 个数据工具描述同步提示。`tests/test_data_sources.py` 用假客户端跑遍全部用例，断言每个字段都有标注、声明的路径都存在。
- `garmin-coach mcp-config`：输出 uv / 项目目录绝对路径、通用 JSON、Hermes / Claude Code / Codex 添加命令、豆包工作表单字段；`tests/test_install.py` 用生成的配置真实拉起 stdio 服务并列出 8 个工具，另校验 README / 主页安装提示词一致、文档链接与锚点有效。
- README 重写为面向人：愿景、“交给 AI 安装”提示词、需要人亲手做的事、客户端实测矩阵、算法摘要；详细步骤在 `docs/INSTALL.md`（含给 AI 的执行清单），主页源码在 `site/`（Vite + React + Tailwind v4 + shadcn/ui radix-vega，内容数据集中在 `site/src/content.ts`，安装提示词在 `site/src/install-prompt.txt`），`.github/workflows/pages.yml` 构建后发布到 GitHub Pages，校准 / 客户端反馈 issue 模板，MIT License。
- 客户端实测（2026-12-08，Mac）：Hermes（用户实测）、Codex CLI 0.172、cursor-agent 2026.12.04、**WorkBuddy 5.12.3**、**豆包工作（豆包电脑版 2.38.20）** ✅；Claude Code（账号余额不足）、Gemini CLI（个人账号停用）未完成。
  - **WorkBuddy 5.12.3 实测结论**：直接发送 README 安装提示词，AI 自行完成 clone 到 `~/garmin-coach-mcp`、装依赖、写入 `~/.workbuddy/mcp.json`；完全重启后 `~/.workbuddy/mcp-tool-list.json` 识别全部 8 个工具，真实问答正确输出近 7 天 1 次 / 10.01 km，明确区分推算跑力 VDOT 45.2（`derived`）与佳明官方 VO2max 51.7（`garmin`）。
  - **豆包工作（豆包电脑版 2.38.20）实测结论**：本地电脑模式下 AI 能读 `INSTALL.md`、准备环境并给出表单字段，但不支持纯文本配置或 JSON 导入，必须在“新建自定义连接器”界面手动逐条填表（且命令和 `--directory` 路径必须填绝对路径）；保存后真实问答全部通过，准确区分 `佳明原样`（VO2max 51.7、心率参数）/ `精确计算`（VO2max 近 90 天 +0.5、静息心率 66.5）/ `推算`（VDOT 45.2、成绩预测与训练配速）。
- 主页与 README 补充“数据是怎么来的”（数据链路 → 现有数据三类清单 → 未来扩展计划，含暂不做项及原因）、GitHub Star 入口；客户端表与安装文档按实测把 WorkBuddy、豆包工作排在最前。

---

## 三、新会话接手后的推进路线图（Next Steps）

### Phase 1：国区真机 Personal API Key 实测与字段对齐（首要）
1. 打开国区佳明网页后台 <https://connect.garmin.cn/app/settings/personalApiToken> 生成 `Personal API Key`（确认国区个人账号后台入口与权限范围）；
2. 运行 `uv run garmin-coach set-key` 后，依次实跑真机数据（Forerunner 970）：
   - `uv run garmin-coach status`
   - `uv run garmin-coach runs --days 30`
   - `uv run garmin-coach analyze`（重点核对含长停顿那趟 10km 跑步的 `.fit` 移动配速、停顿剔除与心率漂移）
   - `uv run garmin-coach readiness` & `profile`
3. 根据国区 Personal API 返回的真实 JSON 字段，微调 `domain/readiness.py` 与 `domain/fit_analysis.py` 的字段兼容（如 Forerunner 970 新增的跑步功率、步速损失等字段），并将脱敏后的真实返回结构固化为回归测试 fixture。

### Phase 1.5：接入体验（`setup` 向导）
- `uvx garmin-coach-mcp setup`：选区服 → 自动打开 Key 页 → 隐藏输入粘贴 → 当场换 Token 校验并显示到期日 → 存钥匙串 → 自动写入 Hermes / Claude / Cursor 配置 → 冒烟测试。
- Key 临期（< 14 天）在工具返回中提醒；本地 SQLite 增量缓存活动与 `.fit`。

### Phase 2：补齐“写课表推手表”的可选双引擎（暂缓，本期不做）
- 官方 `Personal API` 目前为纯只读；如果需要“AI 排好间歇/有氧课表自动写进佳明手表日历”，评估两条最干净的可选扩展（不污染默认只读零配置体验）：
  - **方案 A**：可选读取本地已缓存的 `~/.garminconnect/garmin_tokens.json`（仅暴露 `schedule_running_workout` 1–2 个写课表工具，且写前必须经用户确认）；
  - **方案 B**：生成标准佳明 Workout JSON / `.fit` 或对接 `Intervals.icu`。

### Phase 3：替换接入 Hermes 与开源打磨
1. 在 `~/.hermes/config.yaml` 中将 `garmin` 切换（或并列对照验证）为我们自己的 `garmin-coach-mcp`，联动 `~/.hermes/skills/health/garmin-coach/SKILL.md` 实测微信问答响应速度与上下文开销；
2. 打磨英文/中文双语 README 与 PyPI `uvx garmin-coach-mcp` 发布配置，可作为一个干净的 AI Engineering / MCP 开源作品。
