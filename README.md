# garmin-coach-mcp

**让 AI 读懂你的佳明跑步数据，并且每个数都说得清来源。**

基于佳明官方 **Garmin Personal API** 的跑步教练 MCP，原生支持中国区 `garmin.cn` 与国际区 `garmin.com`。接入 Hermes、Codex、Cursor、豆包工作、WorkBuddy 等 AI 助手后，可以直接问：

- “分析我最近一次跑步，最后 2 公里掉速了吗？心率漂移多少？”
- “我今天适合跑步吗？多久能完全恢复？”
- “最近训练负荷怎么样，有没有练过量？”
- “按我现在的跑力，半马能跑多少？轻松跑配速该多少？”

🌐 项目主页：<https://zhangdongming0607.github.io/garmin-coach-mcp/>

---

## 愿景：开源、透明、可校准的跑步数据

佳明手表上的训练准备度、训练状态、恢复时间、比赛预测，用的是不公开的算法，官方 API 也不开放这些数。我们想做两件事：

1. **把数据对齐**：佳明 API 不给、但跑者需要的指标，用公开的运动科学方法补齐，并尽量和手表对齐；高驰等其他平台有、佳明没有的有用指标，也会逐步补上。
2. **完全透明**：每个数都标明是佳明原样给的，还是我们算的；算的话，公式、参数、文献全部公开，谁都能复算。

**欢迎反馈与校准**：如果你发现某个推算值和手表差得多，请[提交校准反馈](https://github.com/zhangdongming0607/garmin-coach-mcp/issues/new?template=calibration.yml)，写上手表的值和我们的值。数据越多，参数调得越准。

---

<a id="install"></a>
## 安装：交给你的 AI 助手

不用自己敲命令。把下面这段话原样发给你的 AI 助手（需要它能执行终端命令，比如 Hermes、Codex、Cursor、Claude Code、WorkBuddy、豆包工作的“本地电脑”模式）：

```text
请帮我安装 garmin-coach-mcp（读取佳明跑步数据的 MCP 服务）。
完整安装说明在 https://github.com/zhangdongming0607/garmin-coach-mcp/blob/main/docs/INSTALL.md
请先读完“给 AI 助手的执行清单”，再一步步执行：下载代码、装好依赖、把它接入你自己（当前这个客户端）。
遇到需要我亲自操作的步骤（比如生成佳明 API Key、在界面上点“信任”），请停下来告诉我具体怎么做。
最后调用 garmin_auth_status 确认连通，并告诉我可以问哪些问题。
```

想自己动手，或 AI 卡住了，看 [详细安装步骤](docs/INSTALL.md)。

### 需要你亲自做的事

AI 能做大部分步骤，下面这几件只能你自己来：

| 什么时候 | 做什么 | 大约耗时 |
|---|---|---|
| 安装时 | 登录佳明网页，**生成 Personal API Key**（[中国区](https://connect.garmin.cn/app/settings/personalApiToken) / [国际区](https://connect.garmin.com/app/settings/personalApiToken)）。电脑网页报 429 就用手机打开 | 1 分钟 |
| 安装时 | **保存 Key**：推荐在终端自己运行 AI 给你的 `set-key` 命令并粘贴，Key 不经过 AI；也可以直接发给 AI 代存 | 30 秒 |
| 安装时（部分客户端） | 在界面上操作一下：豆包工作需手动填“新建自定义连接器”表单，WorkBuddy 需完全重启（如提示则点“信任”），Claude 桌面版需重启 | 1 分钟 |
| 每年一次 | Key 最长 1 年有效，到期后重新生成并保存 | 1 分钟 |

Key 只保存在你自己电脑上（`~/.config/garmin/`，仅本人可读）。不用了就在佳明网页删掉 Key，立即失效。本工具**只读**，不能修改你的佳明账号。

<a id="clients"></a>
## 支持的 AI 客户端

任何支持**本地（stdio）MCP** 的客户端都能用。下面是实测情况（2026-12-08，Mac）：

| 客户端 | 状态 | 说明 |
|---|---|---|
| Hermes（含微信） | ✅ 已实测 | 真实问答正常；`hermes mcp test` 识别 8 个工具 |
| Codex CLI 0.172 | ✅ 已实测 | 真实问答正常，正确区分“推算跑力”和“佳明 VO2max” |
| Cursor（cursor-agent 2026.12.04） | ✅ 已实测 | 同上；Cursor 编辑器与命令行共用同一份 MCP 配置 |
| WorkBuddy 5.12.3 | ✅ 已实测 | AI 能全程自行安装并写入 `~/.workbuddy/mcp.json`，完全重启后识别 8 个工具，真实问答正确区分来源 |
| 豆包工作（豆包电脑版 2.38.20） | ✅ 已实测 | AI 能准备环境并给出配置，但客户端不支持导入 JSON，需在“新建自定义连接器”界面手动填表；本地电脑模式下真实问答正确区分来源 |
| Claude Code | ⚠️ 未完成 | 配置命令已给出；本机 Claude Code 账号余额不足，未能跑通问答 |
| Gemini CLI | ⚠️ 未完成 | 本机 Gemini CLI 已停止支持个人账号，无法实测 |
| Claude 桌面版、Trae 等 | 未测 | 支持本地 MCP，按通用 JSON 配置即可 |

你用某个客户端跑通了（或没跑通），欢迎[告诉我们](https://github.com/zhangdongming0607/garmin-coach-mcp/issues/new?template=client.yml)，我们会更新这张表。

---

## 数据是怎么来的

每个工具的返回都带 `data_sources`，标明**每个字段**属于哪一类，并明确要求 AI 引用推算值时注明“推算”、不能说成手表数据：

| 标注 | 含义 | 例子 |
|---|---|---|
| `garmin` 佳明原样 | 官方 API 原样返回，只做单位换算 | 睡眠、HRV、静息心率、身体电量、佳明 VO2max、训练效果 TE |
| `computed` 精确计算 | 对佳明原始数据（含 `.fit` 逐秒记录）的确定性计算，可复核，不是估算 | 剔除等红灯后的移动配速、有氧解耦率、每公里分段、HRV 基线 |
| `derived` 推算 | 佳明 API 没开放的指标，用公开方法推算，**和手表数值会不同** | 训练负荷、跑力、成绩预测、准备度、恢复时间 |

主要算法一览（完整公式、全部参数默认值和文献见 **[指标说明](docs/METRICS.md)**）：

| 指标 | 标注 | 怎么算 | 依据 |
|---|---|---|---|
| 移动配速 / 停顿时长 | computed | `.fit` 逐秒数据中速度 < 0.8 m/s 或采样中断 > 15 秒记为停顿 | — |
| 有氧解耦率（心率漂移） | computed | 前后半程“速度 ÷ 心率”的下降比例，< 5% 为有氧达标 | Friel / TrainingPeaks |
| 训练负荷 CTL / ATL / TSB | derived | 每次活动按心率算 TRIMP，再做 42 天 / 7 天指数平均 | Banister 1991；Coggan PMC |
| 急慢性负荷比 ACWR | derived | 近 7 天负荷 ÷ 近 28 天周均负荷，> 1.5 为高风险 | Gabbett 2016 |
| 跑力 VDOT | derived | 按配速和心率估算耗氧，用比赛强度的跑步做个人校准 | Daniels–Gilbert；Swain 1994 |
| 成绩预测 / 训练配速 | derived | 由跑力反解 Daniels 方程 | Daniels |
| 今日准备度（红黄绿灯） | derived | 睡眠、HRV、静息心率、身体电量、负荷逐项加减分，阈值全部公开 | 教练经验阈值 |
| 预计恢复时间 | derived | 取“最近训练 TE 分档”“负荷回落”“红灯兜底”三者最大值 | 教练经验 + PMC 模型 |

所有计算由 Python 纯函数完成并有单元测试，**大模型一个数都不算**。

## 8 个工具

| 工具 | 能回答什么 |
|---|---|
| `garmin_auth_status` | Key 是否配置、区服、能否连通 |
| `list_recent_runs` | 近期活动列表，可按运动类型、距离、时长、配速、名称筛选（最多回溯 365 天） |
| `analyze_run` | 单次跑步复盘：移动/停顿时长、心率漂移、每公里分段、手表分圈、心率区间、跑姿，支持“最后 2 km”等自定义区间 |
| `check_running_readiness` | 今天能不能练：红/黄/绿灯 + 预计完全恢复时间 |
| `get_recovery_trends` | 多日睡眠、HRV、静息心率、压力、身体电量、跑量对照（含生理周期阶段） |
| `get_training_load` | 训练负荷、ACWR、每周跑量、强度分布 |
| `get_running_fitness` | 跑力、5K–全马成绩预测、训练配速，以及佳明官方 VO2max |
| `analyze_fit_file` | 离线分析本地 `.fit` / `.zip`（不需要 Key） |

## 更多

- [详细安装步骤](docs/INSTALL.md)：各客户端的具体配置、验证方法、常见问题
- [指标说明](docs/METRICS.md)：每个指标的公式、参数、文献、和手表的已知差异、路线图
- 环境变量：`GARMIN_REGION`（`cn` / `com`）、`GARMIN_PERSONAL_API_KEY`、`GARMIN_TIMEZONE`、`GARMIN_USE_ENV_PROXY`

## 开发

```bash
uv run pytest -q
```

- 算法参数都是 `domain/` 下的具名常量。`tests/test_metrics_doc.py` 逐行比对 [指标说明](docs/METRICS.md) 的参数表与代码，文档和代码对不上测试就会失败。
- `tests/test_data_sources.py` 检查每个工具返回的每个字段都有来源标注。
- `tests/test_install.py` 用 `garmin-coach mcp-config` 生成的配置实际启动服务，确认 8 个工具都在。
- 项目主页源码在 `site/`（Vite + React + shadcn/ui）。文案和客户端实测表在 `site/src/content.ts`，安装提示词在 `site/src/install-prompt.txt`（测试保证和本 README 一字不差）。本地预览：`cd site && pnpm install && pnpm dev`；推送到 main 后由 GitHub Actions 自动发布。

本项目与佳明（Garmin）公司无关联，仅调用佳明公开的 Personal API。[MIT License](LICENSE)。
