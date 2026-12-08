# garmin-coach-mcp

基于佳明官方 **Garmin Personal API**（原生支持**中国区 `garmin.cn`** 与**国际区 `garmin.com`**）的轻量、确定性跑步教练 MCP Server 与 CLI。

## 为什么重新写一个？

1. **走佳明官方 Personal API，零账密、零短信验证码折腾**：只需在佳明网页端生成一个 `Personal API Key`，不用暴露账号密码、不走脆弱的逆向 SSO 登录。
2. **原生适配中国区（`garmin.cn`）并默认绕过海外代理**：默认指向 `https://personal.connectapi.garmin.cn` 且忽略环境变量里的海外 `HTTP_PROXY`，避免本机代理导致国内机房断连；按区服隔离 Bearer Token 缓存，并内置 `HTTP 401` 自动刷新重试。
3. **LLM 一个数都不算（确定性指标引擎）**：所有配速换算、原始 `.fit` 逐秒**停顿/等红灯时间剥离**、**前后半程心率漂移（有氧解耦率 `Pa:Hr %`）**、每公里分段掉速、7/14 天 HRV 与静息心率基线偏离，全部由 Python 纯函数算完再输出紧凑 JSON。
4. **7 个高信噪比工具（拒绝 150+ 工具塞爆上下文）**：只暴露跑步复盘与恢复排课真正需要的 7 个工具。

---

## 1 分钟快速接入

### 第一步：生成佳明官方 Personal API Key

浏览器登录你的佳明账号打开官方密钥页点击创建：
- **中国区（默认）**：<https://connect.garmin.cn/app/settings/personalApiToken>
- **国际区**：<https://connect.garmin.com/app/settings/personalApiToken>

### 第二步：保存到本地（`0600` 权限，与官方 `gc-personal` 共享默认路径）

```bash
cd /Users/damon/code/garmin-coach-mcp
uv run garmin-coach set-key
# 粘贴 Key 后回车，自动保存在 ~/.config/garmin/connect-personal-api-key

# 验证连通性
uv run garmin-coach status
```

> 若使用国际区账号，加 `--region com` 或设置环境变量 `GARMIN_REGION=com`。

### 第三步：挂载到 Hermes / Claude / Cursor

#### Hermes（`~/.hermes/config.yaml`）

```yaml
mcp_servers:
  garmin-coach:
    command: uv
    args:
      - run
      - --directory
      - /Users/damon/code/garmin-coach-mcp
      - garmin-coach-mcp
    env:
      GARMIN_REGION: cn
    lazy: true
```

#### Claude Desktop / Cursor（`mcp.json`）

```json
{
  "mcpServers": {
    "garmin-coach": {
      "command": "uv",
      "args": [
        "run",
        "--directory",
        "/Users/damon/code/garmin-coach-mcp",
        "garmin-coach-mcp"
      ],
      "env": {
        "GARMIN_REGION": "cn"
      }
    }
  }
}
```

---

## 暴露的 7 个 MCP 工具

| 工具名 | 用途 |
|---|---|
| `garmin_auth_status` | 检查官方 API Key 配置、区服（`cn`/`com`）及连通状态 |
| `list_recent_runs` | 近期跑步列表（预先算好有效移动配速 vs 总经过配速、中途停顿时长、心率、步频、TE 负荷） |
| `analyze_run` | **单次跑步深度复盘**：自动拉取原始 `.fit` ZIP 内存解析，剔除停顿并计算**前后半程心率漂移（`Pa:Hr %`）**、1km 分段掉速、心率区间滞留分布、步频/步幅/触地时间 |
| `check_running_readiness` | **“今天适不适合跑？”恢复闸门**：聚合昨晚睡眠、夜间 HRV 基线、静息心率偏移、身体电量与近 7 天跑量，给出红/黄/绿灯及可溯源原因 |
| `get_recovery_trends` | 过去 3–90 天（自动跨 28 天分块）的睡眠、HRV、静息心率、身体电量与日跑量对照表 |
| `get_runner_profile` | 获取跑者官方 Z1–Z5 心率区间阈值、最大心率、乳酸阈值心率与最新跑步 VO2Max |
| `analyze_fit_file` | 离线分析本地 `.fit` / `.zip` 文件（无需 API Key 也能跑完整逐秒诊断） |

---

## 终端 CLI 速查

```bash
uv run garmin-coach status                  # 检查鉴权与区服连通性
uv run garmin-coach runs --days 14          # 查看近 14 天跑步记录
uv run garmin-coach analyze                 # 深度拆解最近一次跑步（含 .fit 心率漂移）
uv run garmin-coach readiness               # 查看今天适不适合跑步（红/黄/绿灯）
uv run garmin-coach trends --days 28        # 查看近 28 天恢复与跑量趋势
uv run garmin-coach profile                 # 查看个人心率区间与 VO2Max
uv run garmin-coach fit ./activity.zip      # 离线分析本地导出的 .fit / .zip
```

## 开发与测试

```bash
uv run pytest -q
```
