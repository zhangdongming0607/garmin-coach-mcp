"""MCP server exposing 8 high-signal, deterministic Garmin running coach tools."""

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
4. 训练负荷用 `get_training_load`，跑力/成绩预测/训练配速用 `get_running_fitness`。
5. 来源标注（最重要）：每个工具返回都带 `data_sources`，按字段路径标明来源，路径越具体越优先：
   - garmin：佳明官方原样数据；
   - computed：对佳明原始数据的精确计算（如 .fit 逐秒停顿剔除、心率漂移），可复核、不是估算；
   - derived：本工具用公开模型推算的佳明未开放指标（准备度分、训练负荷、跑力 VDOT、成绩预测、恢复时间等）。
   向用户引用 derived 字段时必须说明“推算值”，绝不能说成“佳明/手表显示的”；同一指标佳明有原样值时
   （如佳明 VO2max 与推算跑力），两者要分开说、注明各自来源。
   用户问“这个数怎么来的”时，引用 provenance.method，完整公式与参数见 provenance.doc 指向的文档。
"""

SOURCES_NOTE = (
    "返回中的 data_sources 标明每个字段是佳明原样（garmin）、精确计算（computed）还是推算（derived），"
    "推算值必须向用户注明“推算”，不得说成佳明手表数据。"
)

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
    description=(
        "按条件查询近期活动（默认只看跑步，最多回溯 365 天）：可按运动类型（running/all/佳明 typeKey 如 trail_running、cycling）、"
        "距离、移动时长、配速区间（如 faster_than_pace='5:00'）、名称关键字筛选。返回确定性计算的移动配速、停顿时长、"
        "心率、步频、训练效果与匹配活动的汇总跑量。" + SOURCES_NOTE
    ),
)
@_safe_tool
def list_recent_runs(
    days: int = 14,
    limit: int = 10,
    include_all_sports: bool = False,
    sport: str | None = None,
    min_distance_km: float | None = None,
    max_distance_km: float | None = None,
    min_minutes: float | None = None,
    max_minutes: float | None = None,
    faster_than_pace: str | None = None,
    slower_than_pace: str | None = None,
    name_keyword: str | None = None,
) -> dict[str, Any]:
    return GarminCoachService().list_recent_runs(
        days=days,
        limit=limit,
        include_all_sports=include_all_sports,
        sport=sport,
        min_distance_km=min_distance_km,
        max_distance_km=max_distance_km,
        min_minutes=min_minutes,
        max_minutes=max_minutes,
        faster_than_pace=faster_than_pace,
        slower_than_pace=slower_than_pace,
        name_keyword=name_keyword,
    )


def _segment_spec(
    segment_start_km: float | None,
    segment_end_km: float | None,
    last_km: float | None,
    last_minutes: float | None,
) -> dict[str, float | None] | None:
    spec = {"start_km": segment_start_km, "end_km": segment_end_km, "last_km": last_km, "last_minutes": last_minutes}
    return spec if any(v is not None for v in spec.values()) else None


@mcp.tool(
    name="analyze_run",
    description=(
        "深度拆解一次跑步（不传 activity_id 默认分析最新一次跑步）：自动下载原始 .fit 逐秒计算真实移动配速、"
        "停顿剔除、前后半程心率漂移（有氧解耦率 Pa:Hr %）、每公里分段、手表分圈（自动/手动/课表步骤）、"
        "心率区间占比与跑姿。可选自定义区间：segment_start_km/segment_end_km（如第 5–8 km）、last_km（最后 N 公里）、"
        "last_minutes（最后 N 分钟），返回该区间配速/心率及与全程的差值。" + SOURCES_NOTE
    ),
)
@_safe_tool
def analyze_run(
    activity_id: int | None = None,
    segment_start_km: float | None = None,
    segment_end_km: float | None = None,
    last_km: float | None = None,
    last_minutes: float | None = None,
) -> dict[str, Any]:
    return GarminCoachService().analyze_run(
        activity_id=activity_id,
        segment=_segment_spec(segment_start_km, segment_end_km, last_km, last_minutes),
    )


@mcp.tool(
    name="check_running_readiness",
    description=(
        "评估“今天适不适合跑步”与恢复状态：聚合昨晚睡眠、夜间 HRV vs 个人基线、静息心率偏移、身体电量、近期负荷（ACWR/TSB），"
        "输出红/黄/绿灯、恢复等级、可溯源风险项、建议强度上限，以及推算的“预计完全恢复时间”（仅当天）。" + SOURCES_NOTE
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
    description=(
        "获取过去 N 天（3–90 天，自动跨 28 天分块）的每日睡眠、夜间 HRV、静息心率、身体电量、压力与日跑量趋势对照表；"
        "若用户记录了生理周期则附带周期阶段。" + SOURCES_NOTE
    ),
)
@_safe_tool
def get_recovery_trends(
    days: int = 14,
    end_date: str | None = None,
) -> dict[str, Any]:
    return GarminCoachService().get_recovery_trends(days=days, end_date=end_date)


@mcp.tool(
    name="get_training_load",
    description=(
        "训练负荷全景（推算值）：体能 CTL / 疲劳 ATL / 状态 TSB、急慢性负荷比 ACWR、单调性、近几周跑量与负荷表、"
        "低/中/高强度分布（80/20）。佳明 Personal API 未开放 Training Status，这些数值由本工具用 TRIMP + PMC 模型推算，"
        "用于回答“最近练得多不多/有没有过度训练/要不要减量”。" + SOURCES_NOTE
    ),
)
@_safe_tool
def get_training_load(days: int = 42, end_date: str | None = None) -> dict[str, Any]:
    return GarminCoachService().get_training_load(days=days, end_date=end_date)


@mcp.tool(
    name="get_running_fitness",
    description=(
        "跑力与体能档案：推算跑力 VDOT（含趋势）、5K/10K/半马/全马成绩预测、E/M/T/I/R 训练配速（均标注为推算），"
        "并附佳明官方 VO2max 趋势、心率区间、最大/静息/乳酸阈值心率。用于制定配速课表或评估比赛目标。" + SOURCES_NOTE
    ),
)
@_safe_tool
def get_running_fitness(end_date: str | None = None) -> dict[str, Any]:
    return GarminCoachService().get_running_fitness(end_date=end_date)


@mcp.tool(
    name="analyze_fit_file",
    description=(
        "离线分析本地导出的 .fit 或 .zip 跑步原始文件（无需联网或 API Key，输出完整心率漂移、分段与跑姿指标）。"
        + SOURCES_NOTE
    ),
)
@_safe_tool
def analyze_fit_file(
    file_path: str,
    max_hr: int | None = None,
    segment_start_km: float | None = None,
    segment_end_km: float | None = None,
    last_km: float | None = None,
    last_minutes: float | None = None,
) -> dict[str, Any]:
    return GarminCoachService().analyze_local_fit(
        file_path,
        max_hr=max_hr,
        segment=_segment_spec(segment_start_km, segment_end_km, last_km, last_minutes),
    )


def main() -> None:
    """Entrypoint for `garmin-coach-mcp` over stdio."""
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
