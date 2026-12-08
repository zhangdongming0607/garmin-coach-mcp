# 安装与接入（详细步骤）

> 大多数人不需要读这一页：把 [README](../README.md#install) 里那段话发给你的 AI 助手，它会照着这页帮你装好。
> 这一页写给**执行安装的 AI 助手**，以及想自己动手的人。

## 1. 给 AI 助手的执行清单

请按顺序执行。标 🙋 的步骤必须停下来，让用户本人操作，不要替用户编造或跳过。

1. **检查环境**：确认有 `git` 和 `uv`（`uv --version`）。没有 uv 就安装：`curl -LsSf https://astral.sh/uv/install.sh | sh`（Windows 见 [uv 官网](https://docs.astral.sh/uv/getting-started/installation/)）。
2. **下载代码**：`git clone https://github.com/zhangdongming0607/garmin-coach-mcp.git ~/garmin-coach-mcp`。目录已存在就进入后 `git pull`。
3. **确认区服**：问用户佳明账号是中国区（connect.garmin.cn，默认）还是国际区（connect.garmin.com）。国际区后面所有命令加 `--region com`。
4. 🙋 **生成 Personal API Key**：请用户打开对应链接，点“创建”，有效期选 1 年，复制 Key。详见[第 2 节](#api-key)。
5. 🙋 **保存 Key**：**推荐**请用户自己在终端运行下面的命令并粘贴 Key，这样 Key 不经过对话、不经过 AI 服务商：
   ```bash
   cd ~/garmin-coach-mcp && uv run garmin-coach set-key
   ```
   如果用户坚持把 Key 发给你，用 `printf '%s' '<KEY>' | uv run garmin-coach set-key` 保存，不要把 Key 写进任何其他文件或日志。
6. **验证 Key**：`uv run garmin-coach status`，看到 `"token_valid": true` 才继续。失败见[常见问题](#faq)。
7. **生成本机配置**：`uv run garmin-coach mcp-config`。它会输出 uv 与项目目录的**绝对路径**、通用 JSON、各命令行客户端的添加命令和豆包工作的表单字段。后面接入一律用这里的值。
8. **接入当前客户端**：按[第 3 节](#clients)找到你自己（当前客户端）的接入方式。
   - 写配置文件前先备份；只在 `mcpServers` 里**新增** `garmin-coach`，不要覆盖用户已有的其他服务器。
   - 图形界面客户端（豆包工作、WorkBuddy、Claude 桌面版等）需要用户点按钮的地方，标 🙋 告诉用户点哪里。
9. **验证接入**：确认能看到 8 个工具，然后调用一次 `garmin_auth_status`。
10. **告诉用户可以怎么问**，并说明返回数据里 `data_sources` 标注了哪些是佳明原样、哪些是推算（见 [指标说明](METRICS.md)）。

---

<a id="api-key"></a>
## 2. 佳明 Personal API Key（需要用户本人操作）

| 区服 | 创建 Key 的页面 |
|---|---|
| 中国区（默认） | <https://connect.garmin.cn/app/settings/personalApiToken> |
| 国际区 | <https://connect.garmin.com/app/settings/personalApiToken> |

- 登录佳明网页，点**创建**，有效期建议 1 年（最长 1 年，到期后重新生成）。
- 电脑网页提示 **429（请求过多）** 时，换手机浏览器、用手机网络打开即可。实测是电脑这边的网络出口被限流。
- Key 保存在本机 `~/.config/garmin/connect-personal-api-key`，权限 600，只有你自己能读。不想存文件，也可以用环境变量 `GARMIN_PERSONAL_API_KEY`。
- 不用了或担心泄露：在同一页面删除 Key，立即失效。

<a id="clients"></a>
## 3. 接入各客户端

下面的 `<UV>`、`<DIR>` 分别是 `uv run garmin-coach mcp-config` 输出里的 `command` 和项目目录（都是绝对路径）。**图形界面客户端不会继承终端的 PATH，命令必须写绝对路径**，这是“连接失败 / ENOENT”最常见的原因。

测试状态见 [README · 支持的客户端](../README.md#clients)。

### WorkBuddy 🙋

实测 WorkBuddy 5.12.3（国内版）支持由 AI 全程自动安装并写入 `~/.workbuddy/mcp.json`。如需手动接入，两种方式任选：

- **配置文件**（AI 助手可代做）：把 `json.mcpServers.garmin-coach` 合并进 `~/.workbuddy/mcp.json`。注意是不带点前缀的 `mcp.json`，带点的 `.mcp.json` 由系统生成，会被覆盖。保存后**完全退出并重启** WorkBuddy 生效。
- **图形界面**：侧边栏 **专家 · 技能 · 连接器** → **连接器** → 右上角 **自定义连接器** → **配置 MCP / 添加 MCP**，粘贴 `mcp-config` 输出里的 `json`，保存。

如果 MCP 列表提示需要授权，点 **信任** 使状态变绿即可生效（实测 5.12.3 重启后直接识别全部 8 个工具）。

### 豆包工作（豆包电脑版）🙋

豆包工作（实测 2.38.20）在 **新工作任务 → 本地电脑** 下可由 AI 自动完成下载、装依赖与检查 Key，但客户端目前**不支持写配置文件或导入 JSON**，最后一步必须由用户在图形界面手动填表：

1. 打开豆包电脑版并**登录**（未登录时侧边栏看不到入口）。
2. 左侧 **插件 · 技能 · 伙伴**（不同版本也叫“技能 · 连接器 · 伙伴”）→ 右上角 **+ 添加 / 新建** → **新建自定义连接器**（弹窗提示“自定义连接器仅支持在本地电脑中使用”）。
3. 照 AI 输出或 `mcp-config` 里的 `doubao_work_form` 逐项填写：
   - **服务器名称**：`garmin-coach`
   - **传输类型**：选 **STDIO**
   - **命令**：`<UV>`（**必须填绝对路径**，如 `/opt/homebrew/bin/uv`，不要只填 `uv`）
   - **参数**：逐项点 **`+ 添加`**，依次填入 4 条：
     1. `run`
     2. `--directory`
     3. `<DIR>`（**必须填绝对路径**，如 `/Users/<用户名>/garmin-coach-mcp`，不要只填文件夹名 `garmin-coach-mcp`）
     4. `garmin-coach-mcp`
   - **环境变量**：点 **`+ 添加`**，左框填 `GARMIN_REGION`，右框填 `cn`
4. 点 **保存**。首次提示“运行失败”时，到连接器列表点 **重新启动**。
5. 使用时点 **新工作任务**，运行环境选 **本地电脑**，确认已启用/选中 `garmin-coach`（或用 `@` 呼出）。

### Hermes

```bash
hermes mcp add garmin_coach --env GARMIN_REGION=cn -- <UV> run --directory <DIR> garmin-coach-mcp
hermes mcp test garmin_coach     # 应显示 Tools discovered: 8
hermes gateway restart
```

### Codex CLI

```bash
codex mcp add garmin-coach --env GARMIN_REGION=cn -- <UV> run --directory <DIR> garmin-coach-mcp
```

### Claude Code

```bash
claude mcp add garmin-coach -s user -e GARMIN_REGION=cn -- <UV> run --directory <DIR> garmin-coach-mcp
```

### Cursor

编辑 `~/.cursor/mcp.json`（全局）或项目里的 `.cursor/mcp.json`，把 `mcp-config` 输出里 `json.mcpServers` 下的 `garmin-coach` 一项合并进去。然后在 Cursor 设置 → MCP 里确认它已启用。

### Claude 桌面版 / Trae / 其他支持本地（stdio）MCP 的客户端

把 `mcp-config` 输出的 `json` 合并进客户端的 MCP 配置，然后重启客户端。Claude 桌面版的配置文件在 `~/Library/Application Support/Claude/claude_desktop_config.json`（macOS）。

## 4. 验证

接入后对 AI 说：

> 列出 garmin-coach 的所有工具，然后调用 garmin_auth_status。

应看到 8 个工具，并且 `token_valid` 为 `true`。再试一个真实问题，顺便检查 AI 有没有分清数据来源：

> 我最近 7 天跑了几次、多少公里？我的推算跑力和佳明官方 VO2max 分别是多少？每个数字注明来源（佳明原样 / 精确计算 / 推算）。

正确的回答会把跑力标为“推算”、把佳明 VO2max 标为“佳明原样”，两者不混为一谈。

<a id="faq"></a>
## 5. 常见问题

| 现象 | 原因与处理 |
|---|---|
| 客户端里连接失败 / `ENOENT` / 找不到 uv | 图形界面客户端没有继承终端 PATH，把命令改成 `mcp-config` 输出的绝对路径 |
| `status` 报 401 | Key 过期、被删除，或区服不对（国区 Key 只能配 `GARMIN_REGION=cn`） |
| 佳明网页 429 | 换手机浏览器、手机网络生成 Key |
| 国区连不上 | 国区默认直连、不走系统代理；确实需要代理时设 `GARMIN_USE_ENV_PROXY=1` |
| “今天”的日期不对 | 设环境变量 `GARMIN_TIMEZONE`（如 `Asia/Shanghai`） |
| 想卸载 | 删掉客户端配置里的 `garmin-coach`，删除 `~/.config/garmin/connect-personal-api-key`，并在佳明网页删除 Key |
