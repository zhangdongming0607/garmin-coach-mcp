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

## 三、新会话接手后的推进路线图（Next Steps）

### Phase 1：国区真机 Personal API Key 实测与字段对齐（首要）
1. 打开国区佳明网页后台 <https://connect.garmin.cn/app/settings/personalApiToken> 生成 `Personal API Key`（确认国区个人账号后台入口与权限范围）；
2. 运行 `uv run garmin-coach set-key` 后，依次实跑真机数据（Forerunner 970）：
   - `uv run garmin-coach status`
   - `uv run garmin-coach runs --days 30`
   - `uv run garmin-coach analyze`（重点核对含长停顿那趟 10km 跑步的 `.fit` 移动配速、停顿剔除与心率漂移）
   - `uv run garmin-coach readiness` & `profile`
3. 根据国区 Personal API 返回的真实 JSON 字段，微调 `domain/readiness.py` 与 `domain/fit_analysis.py` 的字段兼容（如 Forerunner 970 新增的跑步功率、步速损失等字段），并将脱敏后的真实返回结构固化为回归测试 fixture。

### Phase 2：补齐“写课表推手表”的可选双引擎（按需）
- 官方 `Personal API` 目前为纯只读；如果需要“AI 排好间歇/有氧课表自动写进佳明手表日历”，评估两条最干净的可选扩展（不污染默认只读零配置体验）：
  - **方案 A**：可选读取本地已缓存的 `~/.garminconnect/garmin_tokens.json`（仅暴露 `schedule_running_workout` 1–2 个写课表工具，且写前必须经用户确认）；
  - **方案 B**：生成标准佳明 Workout JSON / `.fit` 或对接 `Intervals.icu`。

### Phase 3：替换接入 Hermes 与开源打磨
1. 在 `~/.hermes/config.yaml` 中将 `garmin` 切换（或并列对照验证）为我们自己的 `garmin-coach-mcp`，联动 `~/.hermes/skills/health/garmin-coach/SKILL.md` 实测微信问答响应速度与上下文开销；
2. 打磨英文/中文双语 README 与 PyPI `uvx garmin-coach-mcp` 发布配置，可作为一个干净的 AI Engineering / MCP 开源作品。
