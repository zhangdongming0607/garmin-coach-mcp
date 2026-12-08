"""MCP server exposing 7 high-signal, deterministic Garmin running coach tools."""

from __future__ import annotations

from functools import wraps
from typing import Any, Callable

from garmin_personal_api import GarminPersonalApiError, HttpError
from mcp.server.mcpserver import MCPServer

from . import __version__
from .service import GarminCoachService

COACH_INSTRUCTIONS = """\
garmin-coach-mcp 是基于佳明官方 Personal API（支持中国区 garmin.cn 与国际区 garmin.com）的跑步教练工具集。
使用守则：
1. 所有配速、心率漂移（有氧解耦率 Pa:Hr %）、停顿剔除、HRV/静息心率基线偏离均已由 Python 确定性算好，请直接引用返回数字，切勿心算篡改。
2. 分析单次跑步优先调用 `analyze_run`（自动下载 .fit 逐秒计算有效运动配速与前后半程心率漂移）。
3. 判断“今天适不适合跑 / 怎么排课”优先调用 `check_running_readiness`，并结合跑者主观腿脚体感与作息给出建议。
"""

mcp = MCPServer(
    name="garmin-coach-mcp",
    title="Garmin Running Coach MCP",
    description="Deterministic Garmin running analysis & readiness gate on Garmin's official Personal API (.cn & .com).",
    instructions=COACH_INSTRUCTIONS,
    version=__version__,
)


def _safe_tool(fn: Callable[..., dict[str, Any]]) -> Callable[..., dict[str, Any]]:
    """Wrap tool errors into actionable diagnostics rather than opaque crashes."""

    @wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> dict[str, Any]:
        try:
            return fn(*args, **kwargs)
        except HttpError as err:
            svc = GarminCoachService()
            return {
                "ok": False,
                "error_type": "garmin_http_error",
                "status_code": err.status_code,
                "url": err.url,
                "message": str(err),
                "hint": (
                    f"请确认 API Key 有效且区服（当前 GARMIN_REGION={svc.gateway.config.region}）与账号一致；"
                    f"密钥管理入口：{svc.gateway.config.key_portal_url}"
                ),
            }
        except GarminPersonalApiError as err:
            svc = GarminCoachService()
            return {
                "ok": False,
                "error_type": "garmin_auth_or_config_error",
                "message": str(err),
                "setup_guide": (
                    f"打开 {svc.gateway.config.key_portal_url} 生成 Personal API Key，"
                    f"然后执行 `garmin-coach set-key <YOUR_KEY>` 或配置环境变量 `GARMIN_PERSONAL_API_KEY`。"
                ),
            }
        except Exception as err:  # noqa: BLE001
            return {
                "ok": False,
                "error_type": type(err).__name__,
                "message": str(err),
            }

    return wrapper


@mcp.tool(
    name="garmin_auth_status",
    description="检查佳明官方 Personal API Key 配置、当前区服（cn/com）及远程连通状态；未配 Key 时返回申请链接。",
)
@_safe_tool
def garmin_auth_status(verify_remote: bool = True) -> dict[str, Any]:
    return GarminCoachService().auth_status(verify_remote=verify_remote)


@mcp.tool(
    name="list_recent_runs",
    description="获取近期跑步记录列表（含确定性计算的每公里有效配速、停顿时间、平均/最大心率、步频、训练效果与跑量汇总）。",
)
@_safe_tool
def list_recent_runs(
    days: int = 14,
    limit: int = 10,
    include_all_sports: bool = False,
) -> dict[str, Any]:
    return GarminCoachService().list_recent_runs(
        days=days,
        limit=limit,
        include_all_sports=include_all_sports,
    )


@mcp.tool(
    name="analyze_run",
    description=(
        "深度拆解一次跑步（不传 activity_id 默认分析最新一次跑步）：自动下载原始 .fit 逐秒计算真实移动配速、"
        "停顿剔除、前后半程心率漂移（有氧解耦率 Pa:Hr %）、每公里分段掉速、心率区间占比与步频/步幅/触地动力学。"
    ),
)
@_safe_tool
def analyze_run(activity_id: int | None = None) -> dict[str, Any]:
    return GarminCoachService().analyze_run(activity_id=activity_id)


@mcp.tool(
    name="check_running_readiness",
    description=(
        "评估“今天适不适合跑步”：聚合昨晚睡眠、夜间 HRV vs 个人基线、静息心率偏移、身体电量与近 7 天跑量负荷，"
        "输出确定性红/黄/绿灯、可溯源风险项与建议训练强度上限。"
    ),
)
@_safe_tool
def check_running_readiness(
    target_date: str | None = None,
    baseline_days: int = 14,
) -> dict[str, Any]:
    return GarminCoachService().check_running_readiness(
        target_date=target_date,
        baseline_days=baseline_days,
    )


@mcp.tool(
    name="get_recovery_trends",
    description="获取过去 N 天（3–90 天，自动跨 28 天分块）的每日睡眠、夜间 HRV、静息心率、身体电量、压力与日跑量趋势对照表。",
)
@_safe_tool
def get_recovery_trends(
    days: int = 14,
    end_date: str | None = None,
) -> dict[str, Any]:
    return GarminCoachService().get_recovery_trends(days=days, end_date=end_date)


@mcp.tool(
    name="get_runner_profile",
    description="获取跑者官方心率区间（Z1-Z5 阈值、最大心率、乳酸阈值心率）与最新跑步 VO2Max，用于制定配速或心率课表。",
)
@_safe_tool
def get_runner_profile() -> dict[str, Any]:
    return GarminCoachService().get_runner_profile()


@mcp.tool(
    name="analyze_fit_file",
    description="离线分析本地导出的 .fit 或 .zip 跑步原始文件（无需联网或 API Key，输出完整心率漂移、分段与跑姿指标）。",
)
@_safe_tool
def analyze_fit_file(file_path: str, max_hr: int | None = None) -> dict[str, Any]:
    return GarminCoachService().analyze_local_fit(file_path, max_hr=max_hr)


def main() -> None:
    """Entrypoint for `garmin-coach-mcp` over stdio."""
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
