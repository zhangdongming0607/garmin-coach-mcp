"""Deterministic "time until fully recovered" estimate (推算值).

Garmin's Personal API does not expose the watch's Recovery Time.  We estimate it as the
maximum of three transparent components:

1. Session component — hours suggested by the most recent session's Garmin Training Effect
   (aerobic or anaerobic, whichever is higher), minus the hours already elapsed since it ended.
   Tiers follow common coaching guidance: TE 2.0–2.9 → 12 h, 3.0–3.9 → 24 h,
   4.0–4.9 → 48 h, ≥ 5.0 → 72 h.
2. Load component — hours until the PMC projection (no further training) brings form
   TSB = CTL − ATL back to ≥ −10, using continuous exponential decay (τ 7 d / 42 d).
3. Physiology floor — at least 24 h when today's readiness signal is red.
"""

from __future__ import annotations

from datetime import datetime, timedelta
import math
from typing import Any

from .provenance import derived_source
from .training_load import ATL_DAYS, CTL_DAYS

TSB_RECOVERED_THRESHOLD = -10.0
LOOKBACK_HOURS = 96
RED_FLOOR_HOURS = 24.0
MAX_PROJECTION_DAYS = 60
# (minimum Training Effect, suggested recovery hours), highest tier first.
TE_RECOVERY_TIERS: tuple[tuple[float, float], ...] = ((5.0, 72.0), (4.0, 48.0), (3.0, 24.0), (2.0, 12.0))


def te_recovery_hours(aerobic_te: float | None, anaerobic_te: float | None) -> float:
    te = max(float(aerobic_te or 0.0), float(anaerobic_te or 0.0))
    for min_te, hours in TE_RECOVERY_TIERS:
        if te >= min_te:
            return hours
    return 0.0


def hours_until_tsb(ctl: float, atl: float, *, threshold: float = TSB_RECOVERED_THRESHOLD) -> float:
    """Hours of complete rest until CTL·e^(−t/42d) − ATL·e^(−t/7d) ≥ threshold."""

    def tsb(h: float) -> float:
        d = h / 24.0
        return ctl * math.exp(-d / CTL_DAYS) - atl * math.exp(-d / ATL_DAYS)

    if tsb(0.0) >= threshold:
        return 0.0
    lo, hi = 0.0, 24.0 * MAX_PROJECTION_DAYS
    if tsb(hi) < threshold:
        return hi
    for _ in range(60):
        mid = (lo + hi) / 2.0
        if tsb(mid) >= threshold:
            hi = mid
        else:
            lo = mid
    return hi


def _parse_local(raw: Any) -> datetime | None:
    if not raw:
        return None
    s = str(raw).replace("T", " ")[:19]
    try:
        return datetime.strptime(s, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def estimate_recovery_time(
    *,
    now_utc: datetime,
    activities: list[dict[str, Any]],
    ctl_end_of_day: float | None,
    atl_end_of_day: float | None,
    readiness_signal: str | None,
) -> dict[str, Any]:
    """Estimate remaining hours to full recovery from recent sessions, load and readiness.

    `now_utc` is a naive UTC datetime. Session timing uses Garmin `startTimeGMT` so the
    result does not depend on the machine's time zone; the recovered-at time is reported in
    the athlete's local time (offset derived from startTimeLocal − startTimeGMT).
    """
    # 1. Most recent meaningful session within the look-back window.
    session_part: dict[str, Any] | None = None
    local_offset: timedelta | None = None
    candidates = []
    for act in activities:
        start_gmt = _parse_local(act.get("start_time_gmt"))
        start_local = _parse_local(act.get("start_time_local"))
        if start_gmt is None:
            continue
        if start_local is not None and local_offset is None:
            local_offset = start_local - start_gmt
        elapsed = act.get("elapsed_seconds") or act.get("moving_seconds") or 0
        end = start_gmt + timedelta(seconds=float(elapsed))
        if end > now_utc or (now_utc - end) > timedelta(hours=LOOKBACK_HOURS):
            continue
        need = te_recovery_hours(act.get("aerobic_te"), act.get("anaerobic_te"))
        if need <= 0:
            continue
        since = (now_utc - end).total_seconds() / 3600.0
        candidates.append((max(0.0, need - since), need, since, act))
    session_raw_remaining = 0.0
    if candidates:
        remaining, need, since, act = max(candidates, key=lambda c: c[0])
        session_raw_remaining = remaining
        session_part = {
            "activity_id": act.get("activity_id"),
            "start_time_local": act.get("start_time_local"),
            "aerobic_te": act.get("aerobic_te"),
            "anaerobic_te": act.get("anaerobic_te"),
            "suggested_hours": need,
            "hours_since_end": round(since, 1),
            "remaining_hours": round(remaining, 1),
        }

    # 2. Load projection.
    load_hours = None
    load_raw = 0.0
    if isinstance(ctl_end_of_day, (int, float)) and isinstance(atl_end_of_day, (int, float)):
        load_raw = hours_until_tsb(float(ctl_end_of_day), float(atl_end_of_day))
        load_hours = round(load_raw, 1)

    # 3. Physiology floor.
    floor = RED_FLOOR_HOURS if readiness_signal == "red" else 0.0

    total = max(floor, load_raw, session_raw_remaining)
    drivers = []
    if session_part and session_raw_remaining == total and total > 0:
        drivers.append("recent_session")
    if load_raw and load_raw == total and total > 0:
        drivers.append("accumulated_load")
    if floor and floor == total:
        drivers.append("readiness_red")

    if total <= 0:
        status, text = "recovered", "已基本恢复：可以按计划训练（仍以当天体感为准）。"
    elif total <= 24:
        status, text = "recovering", f"约 {round(total)} 小时后完全恢复：期间以轻松有氧为主。"
    else:
        status, text = "recovering_long", f"约 {round(total)} 小时后完全恢复：建议暂停高强度课，安排休息或恢复跑。"

    ready_at = None
    if total > 0:
        ready = now_utc + timedelta(hours=total) + (local_offset or timedelta(0))
        ready_at = ready.strftime("%Y-%m-%d %H:%M") + (" (运动当地时间)" if local_offset is not None else " (UTC)")

    return {
        "status": status,
        "remaining_hours": round(total, 1),
        "fully_recovered_at": ready_at,
        "summary": text,
        "drivers": drivers,
        "components": {
            "session": session_part,
            "load_projection_hours": load_hours,
            "readiness_floor_hours": floor or None,
        },
        "provenance": derived_source(
            "取三者最大值：① 最近一次训练的佳明训练效果 TE 分档建议恢复时长（2–2.9→12h、3–3.9→24h、4–4.9→48h、≥5→72h）"
            "减去已过去的时间；② 不再训练时 PMC 模型下 TSB 回升到 −10 所需时间；③ 当天准备度红灯时至少 24h。",
            inputs=["最近 4 天活动的训练效果与结束时间", "当日 CTL/ATL", "当日准备度信号"],
            note="佳明 Personal API 未开放手表上的“恢复时间”，此为本工具推算值，与手表显示可能不同。",
            doc_anchor="recovery-time",
        ),
    }
