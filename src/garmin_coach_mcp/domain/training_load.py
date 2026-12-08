"""Deterministic training load model: TRIMP, ATL/CTL/TSB, ACWR, monotony and intensity mix.

Garmin's Personal API does NOT expose Training Status / Acute Load / Load Focus, so we
derive an equivalent picture from per-activity heart rate and duration.  Every output is
labelled with provenance so the LLM (and the athlete) can tell Garmin data from our math.
"""

from __future__ import annotations

from datetime import date, timedelta
import math
import statistics
from typing import Any

from .formatting import safe_round
from .provenance import derived_source, garmin_source

ATL_DAYS = 7
CTL_DAYS = 42
SEED_DAYS = 28

TRIMP_COEFFICIENTS: dict[str, tuple[float, float]] = {"male": (0.64, 1.92), "female": (0.86, 1.67)}
MIN_HR_RESERVE_BPM = 20

ACWR_LOW = 0.8
ACWR_CAUTION = 1.3
ACWR_HIGH = 1.5

TSB_FRESH = 15.0
TSB_NEUTRAL_FLOOR = -10.0
TSB_OVERREACHING = -30.0

MONOTONY_WARNING = 2.0
CONFIDENCE_HIGH_DAYS = 90
CONFIDENCE_MEDIUM_DAYS = 42

POLARIZED_MIN_LOW_PCT = 75.0
POLARIZED_MAX_MODERATE_PCT = 10.0
PYRAMIDAL_MIN_LOW_PCT = 70.0
THRESHOLD_HEAVY_MIN_MODERATE_PCT = 25.0


def banister_trimp(
    duration_s: float | int | None,
    avg_hr: float | int | None,
    rest_hr: float | int | None,
    max_hr: float | int | None,
    *,
    sex: str = "male",
) -> float | None:
    """Banister TRIMP = minutes × HRr × k1 × e^(k2 × HRr).

    HRr = (avg − rest) / (max − rest).  Coefficients: male 0.64/1.92, female 0.86/1.67.
    """
    if not all(isinstance(v, (int, float)) for v in (duration_s, avg_hr, rest_hr, max_hr)):
        return None
    duration_min = float(duration_s) / 60.0  # type: ignore[arg-type]
    reserve = float(max_hr) - float(rest_hr)  # type: ignore[arg-type]
    if duration_min <= 0 or reserve <= MIN_HR_RESERVE_BPM:
        return None
    hrr = (float(avg_hr) - float(rest_hr)) / reserve  # type: ignore[arg-type]
    hrr = max(0.0, min(1.0, hrr))
    k1, k2 = TRIMP_COEFFICIENTS["female" if str(sex).lower().startswith("f") else "male"]
    return duration_min * hrr * k1 * math.exp(k2 * hrr)


def activity_date(act: dict[str, Any]) -> str | None:
    raw = str(act.get("start_time_local") or "")
    return raw[:10] if len(raw) >= 10 else None


def build_daily_load_series(
    activities: list[dict[str, Any]],
    *,
    start: date,
    end: date,
    rest_hr: float,
    max_hr: float,
    sex: str = "male",
) -> list[dict[str, Any]]:
    """Aggregate normalized activities into one row per calendar day (all sports count)."""
    days: dict[str, dict[str, Any]] = {}
    cursor = start
    while cursor <= end:
        ds = cursor.isoformat()
        days[ds] = {
            "date": ds,
            "trimp": 0.0,
            "garmin_load": 0.0,
            "garmin_load_sessions": 0,
            "sessions": 0,
            "run_km": 0.0,
            "moving_minutes": 0.0,
        }
        cursor += timedelta(days=1)

    for act in activities:
        ds = activity_date(act)
        if ds not in days:
            continue
        row = days[ds]
        row["sessions"] += 1
        moving = act.get("moving_seconds")
        if isinstance(moving, (int, float)):
            row["moving_minutes"] += float(moving) / 60.0
        if act.get("is_running"):
            row["run_km"] += float(act.get("distance_km") or 0.0)
        trimp = banister_trimp(moving, act.get("avg_hr"), rest_hr, max_hr, sex=sex)
        if trimp is not None:
            row["trimp"] += trimp
        g_load = act.get("training_load")
        if isinstance(g_load, (int, float)):
            row["garmin_load"] += float(g_load)
            row["garmin_load_sessions"] += 1

    out = []
    for row in days.values():
        row["trimp"] = round(row["trimp"], 1)
        row["garmin_load"] = round(row["garmin_load"], 1)
        row["run_km"] = round(row["run_km"], 2)
        row["moving_minutes"] = int(round(row["moving_minutes"]))
        out.append(row)
    return out


def _ewma_series(values: list[float], days: int, seed: float) -> list[float]:
    out: list[float] = []
    prev = seed
    for v in values:
        prev = prev + (v - prev) / float(days)
        out.append(prev)
    return out


def classify_acwr(acwr: float | None) -> tuple[str, str]:
    if acwr is None:
        return "unknown", "历史数据不足，无法计算急慢性负荷比。"
    if acwr < ACWR_LOW:
        return "low", f"负荷低于近期习惯水平（<{ACWR_LOW:g}）：处于减量/恢复或训练不足。"
    if acwr <= ACWR_CAUTION:
        return "optimal", f"负荷增长处于安全区间（{ACWR_LOW:g}–{ACWR_CAUTION:g}）。"
    if acwr <= ACWR_HIGH:
        return "caution", f"负荷上升偏快（{ACWR_CAUTION:g}–{ACWR_HIGH:g}）：注意控制强度课与总量。"
    return "high_risk", f"负荷骤增（>{ACWR_HIGH:g}）：伤病风险显著升高，建议本周减量。"


def classify_tsb(tsb: float | None) -> tuple[str, str]:
    if tsb is None:
        return "unknown", "历史数据不足。"
    if tsb > TSB_FRESH:
        return "fresh", f"状态很新鲜（TSB > +{TSB_FRESH:g}）：适合比赛或测试；若长期如此说明训练刺激不足。"
    if tsb >= TSB_NEUTRAL_FLOOR:
        return "neutral", f"疲劳与体能基本平衡（{TSB_NEUTRAL_FLOOR:g} ~ +{TSB_FRESH:g}）：维持期。"
    if tsb >= TSB_OVERREACHING:
        return "productive", f"处于有效训练负荷区（{TSB_OVERREACHING:g} ~ {TSB_NEUTRAL_FLOOR:g}）：体能在积累，注意睡眠与营养。"
    return "overreaching", f"疲劳累积过深（TSB < {TSB_OVERREACHING:g}）：过度训练风险，建议安排恢复周。"


def compute_load_metrics(
    daily: list[dict[str, Any]],
    *,
    report_days: int,
    load_key: str = "trimp",
) -> dict[str, Any]:
    """Compute PMC (ATL/CTL/TSB), ACWR, monotony/strain and ramp rate from a daily series.

    `daily` must be contiguous and sorted ascending; the last row is the "as of" day.
    CTL/ATL are seeded with the mean daily load of the first SEED_DAYS to reduce cold-start bias.
    """
    if not daily:
        return {"available": False, "reason": "无活动数据。"}

    loads = [float(r.get(load_key) or 0.0) for r in daily]
    seed_window = loads[: min(SEED_DAYS, len(loads))]
    seed = statistics.fmean(seed_window) if seed_window else 0.0
    atl = _ewma_series(loads, ATL_DAYS, seed)
    ctl = _ewma_series(loads, CTL_DAYS, seed)

    n = len(loads)
    last7 = loads[-7:]
    last28 = loads[-28:]
    acute_7d = sum(last7)
    chronic_weekly = (sum(last28) / 4.0) if n >= 28 else None
    acwr = (acute_7d / chronic_weekly) if chronic_weekly and chronic_weekly > 0 else None

    monotony = None
    strain = None
    if len(last7) == 7:
        sd = statistics.pstdev(last7)
        mean7 = statistics.fmean(last7)
        if sd > 0:
            monotony = mean7 / sd
            strain = acute_7d * monotony

    ctl_now = ctl[-1]
    atl_now = atl[-1]
    tsb_today = (ctl[-2] - atl[-2]) if n >= 2 else None  # form entering the last day
    ramp = (ctl_now - ctl[-8]) if n >= 8 else None

    acwr_status, acwr_text = classify_acwr(acwr)
    tsb_status, tsb_text = classify_tsb(tsb_today)

    history_days = n
    confidence = (
        "high"
        if history_days >= CONFIDENCE_HIGH_DAYS
        else ("medium" if history_days >= CONFIDENCE_MEDIUM_DAYS else "low")
    )

    series = []
    for i in range(max(0, n - report_days), n):
        series.append(
            {
                "date": daily[i]["date"],
                "load": round(loads[i], 1),
                "atl": round(atl[i], 1),
                "ctl": round(ctl[i], 1),
                "tsb": round(ctl[i - 1] - atl[i - 1], 1) if i >= 1 else None,
            }
        )

    return {
        "available": True,
        "load_unit": load_key,
        "fitness_ctl": round(ctl_now, 1),
        "fatigue_atl": round(atl_now, 1),
        "form_tsb": safe_round(tsb_today, 1),
        "form_status": tsb_status,
        "form_explanation": tsb_text,
        "acute_load_7d": round(acute_7d, 1),
        "chronic_weekly_load_28d": safe_round(chronic_weekly, 1),
        "acwr": safe_round(acwr, 2),
        "acwr_status": acwr_status,
        "acwr_explanation": acwr_text,
        "monotony_7d": safe_round(monotony, 2),
        "strain_7d": safe_round(strain, 0),
        "monotony_warning": bool(monotony is not None and monotony > MONOTONY_WARNING),
        "ctl_ramp_7d": safe_round(ramp, 1),
        "history_days_used": history_days,
        "confidence": confidence,
        "series": series,
    }


def weekly_summaries(daily: list[dict[str, Any]], *, weeks: int) -> list[dict[str, Any]]:
    """Group the daily series into ISO weeks (Mon–Sun), most recent last."""
    buckets: dict[str, dict[str, Any]] = {}
    for row in daily:
        d = date.fromisoformat(row["date"])
        monday = d - timedelta(days=d.weekday())
        key = monday.isoformat()
        b = buckets.setdefault(
            key,
            {"week_start": key, "run_km": 0.0, "sessions": 0, "moving_minutes": 0, "trimp": 0.0, "garmin_load": 0.0},
        )
        b["run_km"] += float(row.get("run_km") or 0.0)
        b["sessions"] += int(row.get("sessions") or 0)
        b["moving_minutes"] += int(row.get("moving_minutes") or 0)
        b["trimp"] += float(row.get("trimp") or 0.0)
        b["garmin_load"] += float(row.get("garmin_load") or 0.0)
    ordered = [buckets[k] for k in sorted(buckets)][-weeks:]
    for b in ordered:
        b["run_km"] = round(b["run_km"], 1)
        b["trimp"] = round(b["trimp"], 0)
        b["garmin_load"] = round(b["garmin_load"], 0)
    return ordered


def _zone_of(hr: float, zone_floors: list[float]) -> int:
    """Return 1..5 given ascending zone lower bounds [z1_low, z2_low, ..., z5_low]."""
    zone = 1
    for idx, floor in enumerate(zone_floors, start=1):
        if hr >= floor:
            zone = idx
    return zone


def intensity_distribution(
    activities: list[dict[str, Any]],
    *,
    zone_floors: list[float],
) -> dict[str, Any]:
    """Low (Z1–Z2) / moderate (Z3) / high (Z4–Z5) time split.

    Uses Garmin per-activity `hrTimeInZone_*` seconds when present, otherwise attributes the
    whole activity's moving time to the zone of its average heart rate (coarser fallback).
    """
    zone_secs = [0.0] * 5
    exact = 0
    approx = 0
    for act in activities:
        tiz = act.get("hr_time_in_zone_s")
        if isinstance(tiz, list) and len(tiz) == 5 and any(isinstance(x, (int, float)) and x > 0 for x in tiz):
            for i, v in enumerate(tiz):
                zone_secs[i] += float(v or 0.0)
            exact += 1
            continue
        hr = act.get("avg_hr")
        mv = act.get("moving_seconds")
        if isinstance(hr, (int, float)) and isinstance(mv, (int, float)) and len(zone_floors) == 5:
            zone_secs[_zone_of(float(hr), zone_floors) - 1] += float(mv)
            approx += 1

    total = sum(zone_secs)
    if total <= 0:
        return {"available": False, "reason": "缺少心率数据。"}
    low = (zone_secs[0] + zone_secs[1]) / total * 100.0
    mid = zone_secs[2] / total * 100.0
    high = (zone_secs[3] + zone_secs[4]) / total * 100.0
    if low >= POLARIZED_MIN_LOW_PCT and mid <= POLARIZED_MAX_MODERATE_PCT:
        pattern, text = "polarized", "两极化分布：低强度为主 + 少量高强度，符合耐力训练主流建议。"
    elif low >= PYRAMIDAL_MIN_LOW_PCT:
        pattern, text = "pyramidal", "金字塔分布：低强度为主，中强度次之。"
    elif mid >= THRESHOLD_HEAVY_MIN_MODERATE_PCT:
        pattern, text = "threshold_heavy", "中强度（Z3 灰区）占比偏高：容易“不快不慢”累积疲劳，建议把轻松跑压回 Z2。"
    else:
        pattern, text = "high_intensity_heavy", "高强度占比偏高：注意恢复，补充低强度有氧基础。"

    method = "hrTimeInZone" if approx == 0 else ("avg_hr_zone_attribution" if exact == 0 else "mixed")
    return {
        "available": True,
        "low_pct_z1_z2": round(low, 1),
        "moderate_pct_z3": round(mid, 1),
        "high_pct_z4_z5": round(high, 1),
        "zone_minutes": [int(round(s / 60.0)) for s in zone_secs],
        "pattern": pattern,
        "explanation": text,
        "activities_exact_zone_time": exact,
        "activities_avg_hr_fallback": approx,
        "provenance": (
            garmin_source("hrTimeInZone_1..5")
            if method == "hrTimeInZone"
            else derived_source(
                "整次活动按平均心率归入心率区间（粗略近似）" if method != "mixed" else "部分按佳明区间时长、部分按平均心率归区",
                inputs=["avg_hr", "moving_seconds", "hr_zones"],
                doc_anchor="intensity-distribution",
            )
        ),
    }


TRIMP_PROVENANCE = derived_source(
    "Banister TRIMP（时长 × 心率储备比 × 性别系数指数加权）→ ATL 7 天 / CTL 42 天指数滑动平均（PMC 模型），"
    "TSB = 昨日 CTL − 昨日 ATL；ACWR = 近 7 天负荷 ÷ 近 28 天周均负荷；单调性 = 7 日均值 ÷ 标准差（Foster）",
    inputs=["每次活动的有效移动时长", "平均心率", "静息心率", "最大心率"],
    note="佳明 Personal API 未开放 Training Status / 急性负荷，故由本工具独立推算；所有运动类型都计入负荷。",
    doc_anchor="training-load",
)
