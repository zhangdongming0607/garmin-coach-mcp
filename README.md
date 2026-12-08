# garmin-coach-mcp

让 AI 读懂你的佳明数据：基于佳明官方 **Garmin Personal API**，原生支持**中国区 `garmin.cn`** 与**国际区 `garmin.com`** 的跑步教练 MCP Server + CLI。

- **官方接口、不要密码**：只用你在佳明网页生成的 Personal API Key，不走账密/短信验证码登录，不会触发风控。
- **国区直连**：默认连 `personal.connectapi.garmin.cn`，自动绕开本机海外代理。
- **AI 一个数都不用算**：停顿剔除、心率漂移、分段配速、训练负荷、跑力等全部由 Python 确定性算好，返回精简 JSON。
- **只读**：Personal API 本身不能改你的账号，本工具也不能。

> 佳明 Personal API 没有开放手表上的“训练准备度 / 训练状态 / 恢复时间 / 比赛预测”。本工具用公开运动科学公式**推算**同类指标。每个数都标明来源：
>
> - `garmin`：佳明原样数据；
> - `computed`：对佳明原始数据的精确计算，比如 `.fit` 停顿剔除、心率漂移；
> - `derived`：推算值，会和手表不同。
>
> **每个推算指标用了什么公式、哪些输入、全部参数默认值和参考文献，见 [指标说明 docs/METRICS.md](docs/METRICS.md)。**

---

## 快速开始（约 2 分钟）

需要先装好 [uv](https://docs.astral.sh/uv/)（`curl -LsSf https://astral.sh/uv/install.sh | sh`）。

### 1. 下载代码

```bash
git clone https://github.com/zhangdongming0607/garmin-coach-mcp.git
cd garmin-coach-mcp
```

### 2. 生成并保存 Personal API Key（只需一次，最长 1 年有效）

1. 浏览器登录佳明网页，打开 Key 页面，点 **创建**，有效期建议选 1 年，复制 Key：
   - 中国区：<https://connect.garmin.cn/app/settings/personalApiToken>
   - 国际区：<https://connect.garmin.com/app/settings/personalApiToken>
   > 电脑网页如果提示 429（请求过多），换手机浏览器/手机网络打开即可。
2. 保存并验证：

```bash
uv run garmin-coach set-key      # 粘贴 Key 回车，保存到 ~/.config/garmin/connect-personal-api-key（仅本人可读）
uv run garmin-coach status       # 看到 "token_valid": true 即成功
```

国际区账号：命令加 `--region com`，并在下一步把 `GARMIN_REGION` 改成 `com`。

### 3. 接入你的 AI 客户端

下面的 `/path/to/garmin-coach-mcp` 换成你第 1 步下载的目录（在目录里运行 `pwd` 可以看到）。

**Hermes**

```bash
hermes mcp add garmin_coach --env GARMIN_REGION=cn -- uv run --directory /path/to/garmin-coach-mcp garmin-coach-mcp
hermes mcp test garmin_coach     # 显示 “Tools discovered: 8” 即成功
hermes gateway restart
```

**Claude Code**

```bash
claude mcp add garmin-coach -e GARMIN_REGION=cn -- uv run --directory /path/to/garmin-coach-mcp garmin-coach-mcp
```

**Claude Desktop / Cursor / Workbuddy / 其他支持本地（stdio）MCP 的客户端**，在 MCP 配置里加：

```json
{
  "mcpServers": {
    "garmin-coach": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/garmin-coach-mcp", "garmin-coach-mcp"],
      "env": { "GARMIN_REGION": "cn" }
    }
  }
}
```

### 4. 开始使用

对 AI 说：

- “看看我最近 7 天的跑步记录”
- “分析我最近一次跑步，最后 2 公里掉速了吗？”
- “我今天适合跑步吗？多久能完全恢复？”
- “我最近训练负荷怎么样，有没有过度训练？”
- “按我现在的跑力，半马能跑多少？轻松跑配速该多少？”

### 让你的 AI 帮你装（可选）

如果你的 AI 助手能执行终端命令（Hermes、Claude Code、Cursor 等），可以直接把下面这段发给它：

> 请按照 `/path/to/garmin-coach-mcp/README.md` 的“快速开始”帮我安装 garmin-coach-mcp：先确认已安装 uv；需要 API Key 时，告诉我打开哪个链接创建，等我把 Key 发给你后用 `uv run garmin-coach set-key` 保存，再用 `uv run garmin-coach status` 验证；最后把 MCP 接入到你自己（当前客户端）并测试能否列出 8 个工具。

> Key 只保存在你电脑本地。用完或不放心时，在佳明 Key 页面删除它即可立即失效，再生成一个新的。

---

## 8 个 MCP 工具

| 工具 | 能回答什么 |
|---|---|
| `garmin_auth_status` | Key 是否配置、区服、能否连通 |
| `list_recent_runs` | 近期活动列表，可按运动类型、距离、时长、配速区间、名称筛选（最多回溯 365 天） |
| `analyze_run` | 单次跑步深度复盘：移动/停顿时长、心率漂移（有氧解耦率）、每公里分段、手表分圈、心率区间、跑姿；支持“第 5–8 km”“最后 2 km”“最后 20 分钟”等自定义区间 |
| `check_running_readiness` | 今天能不能练：睡眠、HRV 与基线、静息心率、身体电量、训练负荷 → 红/黄/绿灯 + 预计完全恢复时间（推算） |
| `get_recovery_trends` | 3–90 天睡眠、HRV、静息心率、压力、身体电量、跑量对照表（记录了生理周期则附带周期阶段） |
| `get_training_load` | 训练负荷（推算）：体能 CTL / 疲劳 ATL / 状态 TSB、急慢性负荷比 ACWR、每周跑量、强度分布 |
| `get_running_fitness` | 跑力 VDOT、5K–全马成绩预测、训练配速（推算）+ 佳明官方 VO2max、心率区间 |
| `analyze_fit_file` | 离线分析本地 `.fit` / `.zip`（不需要 Key） |

## CLI 速查

```bash
uv run garmin-coach status                          # 鉴权与连通
uv run garmin-coach runs --days 90 --min-km 10 --faster-than 5:30
uv run garmin-coach analyze --last-km 2             # 最近一次跑步 + 最后 2 公里
uv run garmin-coach readiness                       # 今天适不适合跑 + 恢复时间
uv run garmin-coach load                            # 训练负荷
uv run garmin-coach fitness                         # 跑力与成绩预测
uv run garmin-coach trends --days 28                # 恢复趋势
uv run garmin-coach fit ./activity.zip              # 离线分析
```

## 环境变量

| 变量 | 说明 |
|---|---|
| `GARMIN_REGION` | `cn`（默认）或 `com` |
| `GARMIN_PERSONAL_API_KEY` | 直接用环境变量提供 Key（不想存文件时） |
| `GARMIN_TIMEZONE` | 运动员所在时区（IANA 名，如 `Asia/Shanghai`），决定“今天”是哪天；国区默认 `Asia/Shanghai` |
| `GARMIN_USE_ENV_PROXY` | 设为 `1` 时使用系统代理（国区默认直连） |

## 开发

```bash
uv run pytest -q
```

所有算法参数都是 `domain/` 下的具名常量。`tests/test_metrics_doc.py` 会逐行比对 [docs/METRICS.md](docs/METRICS.md) 的参数表与代码常量：改了参数却没改文档，或者新增参数没写进文档，测试都会失败。
