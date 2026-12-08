# garmin-coach-mcp · Agent 工作准则

> 用简体中文沟通（代码、命令、路径保持英文）。
> **开工前先读 `PLAN.md`**：了解项目立项背景、V0.1 已完成模块与下一阶段待办。

## 核心设计纪律

1. **一切 Python 命令走 `uv run`**（Python >= 3.12）。
2. **官方接口优先、零账密折腾**：
   - 默认基于佳明官方 `Garmin Personal API`（`garmin-connect-personal-api-python`），通过 `GARMIN_REGION=cn|com` 原生切换中国区（`https://personal.connectapi.garmin.cn`）与国际区（`https://personal.connectapi.garmin.com`）。
   - 严禁把 API Key、Bearer Token 缓存或个人原始 `.fit` 隐私文件提交进 Git。
3. **LLM 一个数都不许算**：
   - 配速换算、有效运动时长剔除停顿、`.fit` 逐秒心率漂移（有氧解耦率 `Pa:Hr %`）、分段掉速、7/14 天 HRV 与静息心率基线偏离，全部由 `src/garmin_coach_mcp/domain/` 下的纯函数确定性计算并配单元测试。
4. **工具高信噪比**：
   - 保持 MCP 工具精简（控制在 10 个以内），返回经过裁剪与指标聚合的紧凑 JSON，不把几千行原始传感器数组直接塞进大模型上下文。
5. **改动必跑测试**：
   - 每次修改后必须跑通 `uv run pytest -q`。
