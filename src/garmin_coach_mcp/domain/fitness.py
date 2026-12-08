"""Deterministic running fitness: VDOT (跑力), race predictions and training paces.

Garmin's Personal API only exposes the raw VO2max (maxMET) value, not race predictions,
lactate-threshold pace or Training Status.  We derive them with the published
Daniels–Gilbert equations and the Swain %HRmax ↔ %VO2max relation, and label every
number as `derived` so it is never confused with Garmin's own figures.
"""

from __future__ import annotations

from datetime import date, timedelta
import math
from typing import Any

from .formatting import format_duration_hms, pace_sec_to_str, safe_round
from .provenance import derived_source

RACE_DISTANCES_M: dict[str, float] = {
    "5k": 5000.0,
    "10k": 10000.0,
    "half_marathon": 21097.5,
    "marathon": 42195.0,
}

MIN_RUN_DISTANCE_M = 3000.0
MIN_RUN_SECONDS = 15 * 60
MIN_HR_FRACTION = 0.65  # below this the HR→%VO2max mapping is too noisy
MAX_GAIN_M_PER_KM = 15.0  # hilly runs inflate HR relative to flat pace
RACE_EFFORT_HR_FRACTION = 0.88
EXCLUDED_SPORTS = {"trail_running", "ultra_run", "treadmill_running", "indoor_running", "virtual_run"}

FITNESS_WINDOW_DAYS = 30
RACE_EFFORT_LOOKBACK_DAYS = 60
SWAIN_HR_INTERCEPT = 0.37
SWAIN_HR_SLOPE = 0.64
MIN_VO2_FRACTION = 0.3
CALIBRATION_FACTOR_MIN = 0.8
CALIBRATION_FACTOR_MAX = 1.1
CONFIDENCE_HIGH_RUNS = 6
CONFIDENCE_MEDIUM_RUNS = 3
TREND_STABLE_BAND = 0.5

TRAINING_PACE_VDOT_FRACTIONS: dict[str, float] = {
    "easy_slow": 0.62,
    "easy_fast": 0.72,
    "threshold": 0.88,
    "interval": 0.975,
    "repetition": 1.05,
}


def vo2_at_velocity(v_m_per_min: float) -> float:
    """Daniels–Gilbert oxygen cost of running (ml/kg/min) at velocity v (m/min)."""
    return -4.60 + 0.182258 * v_m_per_min + 0.000104 * v_m_per_min**2


def velocity_at_vo2(vo2: float) -> float | None:
    """Inverse of `vo2_at_velocity` (positive quadratic root), in m/min."""
    a, b, c = 0.000104, 0.182258, -4.60 - vo2
    disc = b * b - 4 * a * c
    if disc < 0:
        return None
    v = (-b + math.sqrt(disc)) / (2 * a)
    return v if v > 0 else None


def pct_vo2max_sustainable(minutes: float) -> float:
    """Daniels–Gilbert fraction of VO2max sustainable for a race lasting `minutes`."""
    return 0.8 + 0.1894393 * math.exp(-0.012778 * minutes) + 0.2989558 * math.exp(-0.1932605 * minutes)


def vdot_from_performance(distance_m: float, seconds: float) -> float | None:
    """VDOT implied by covering `distance_m` in `seconds` at full race effort."""
    if distance_m <= 0 or seconds <= 0:
        return None
    minutes = seconds / 60.0
    v = distance_m / minutes
    return vo2_at_velocity(v) / pct_vo2max_sustainable(minutes)


def predict_race_seconds(vdot: float, distance_m: float) -> float | None:
    """Solve the Daniels–Gilbert model for race time at a given VDOT (bisection)."""
    if vdot <= 0 or distance_m <= 0:
        return None
    lo, hi = 60.0, 60.0 * 60 * 12  # 1 minute .. 12 hours
    for _ in range(80):
        mid = (lo + hi) / 2.0
        implied = vdot_from_performance(distance_m, mid)
        if implied is None:
            return None
        if implied > vdot:  # too fast for this fitness → need more time
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


def pace_at_fraction(vdot: float, fraction: float) -> float | None:
    """Pace (sec/km) that costs `fraction` × VDOT of oxygen."""
    v = velocity_at_vo2(vdot * fraction)
    if not v:
        return None
    return 1000.0 / v * 60.0


def training_paces(vdot: float) -> dict[str, Any]:
    """Daniels-style training paces (sec/km strings) for a VDOT."""
    marathon_s = predict_race_seconds(vdot, RACE_DISTANCES_M["marathon"])
    m_pace = (marathon_s / (RACE_DISTANCES_M["marathon"] / 1000.0)) if marathon_s else None
    f = TRAINING_PACE_VDOT_FRACTIONS
    easy_slow = pace_at_fraction(vdot, f["easy_slow"])
    easy_fast = pace_at_fraction(vdot, f["easy_fast"])
    return {
        "easy": f"{pace_sec_to_str(easy_fast)}–{pace_sec_to_str(easy_slow)}/km",
        "marathon": f"{pace_sec_to_str(m_pace)}/km",
        "threshold": f"{pace_sec_to_str(pace_at_fraction(vdot, f['threshold']))}/km",
        "interval": f"{pace_sec_to_str(pace_at_fraction(vdot, f['interval']))}/km",
        "repetition": f"{pace_sec_to_str(pace_at_fraction(vdot, f['repetition']))}/km",
    }


def race_predictions(vdot: float) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, dist in RACE_DISTANCES_M.items():
        secs = predict_race_seconds(vdot, dist)
        out[key] = {
            "time": format_duration_hms(secs),
            "pace": f"{pace_sec_to_str(secs / (dist / 1000.0))}/km" if secs else None,
        }
    return out


def hr_based_vo2max(
    distance_m: float,
    moving_s: float,
    avg_hr: float,
    max_hr: float,
) -> float | None:
    """Effective VO2max from a sub-maximal run (Runalyze-style).

    %VO2max = (%HRmax − 0.37) / 0.64  (Swain et al. 1994), VO2max = VO2(pace) / %VO2max.
    """
    if distance_m <= 0 or moving_s <= 0 or max_hr <= 0:
        return None
    hr_frac = avg_hr / max_hr
    if hr_frac < MIN_HR_FRACTION or hr_frac > 1.0:
        return None
    vo2_frac = (hr_frac - SWAIN_HR_INTERCEPT) / SWAIN_HR_SLOPE
    if vo2_frac <= MIN_VO2_FRACTION:
        return None
    v = distance_m / (moving_s / 60.0)
    return vo2_at_velocity(v) / min(vo2_frac, 1.0)


def _run_eligibility(run: dict[str, Any]) -> str | None:
    """Return a reason string if the run should be skipped, else None."""
    if not run.get("is_running"):
        return "not_running"
    if str(run.get("sport") or "") in EXCLUDED_SPORTS:
        return "terrain_or_indoor"
    dist_km = run.get("distance_km")
    mv = run.get("moving_seconds")
    if not isinstance(dist_km, (int, float)) or dist_km * 1000.0 < MIN_RUN_DISTANCE_M:
        return "too_short"
    if not isinstance(mv, (int, float)) or mv < MIN_RUN_SECONDS:
        return "too_short"
    if not isinstance(run.get("avg_hr"), (int, float)):
        return "no_hr"
    gain = run.get("elevation_gain_m")
    if isinstance(gain, (int, float)) and gain / max(dist_km, 0.1) > MAX_GAIN_M_PER_KM:
        return "too_hilly"
    return None


def estimate_running_fitness(
    runs: list[dict[str, Any]],
    *,
    max_hr: float,
    as_of: date,
    window_days: int = FITNESS_WINDOW_DAYS,
) -> dict[str, Any]:
    """Estimate current VDOT (跑力) from recent runs.

    Primary: duration-weighted mean of per-run HR-based VO2max over the last `window_days`.
    If a race-effort run (avg HR ≥ 88 % HRmax) exists within 60 days, its pace-only VDOT is
    reported too and preferred when higher (it carries no HR-model error).
    """
    window_start = as_of - timedelta(days=window_days - 1)
    prev_start = window_start - timedelta(days=window_days)
    race_start = as_of - timedelta(days=RACE_EFFORT_LOOKBACK_DAYS - 1)

    current: list[tuple[float, float]] = []
    previous: list[tuple[float, float]] = []
    per_run: list[dict[str, Any]] = []
    race_efforts: list[dict[str, Any]] = []
    skipped: dict[str, int] = {}

    for run in runs:
        ds = str(run.get("start_time_local") or "")[:10]
        try:
            d = date.fromisoformat(ds)
        except ValueError:
            continue
        if d > as_of or d < min(prev_start, race_start):
            continue
        reason = _run_eligibility(run)
        if reason:
            skipped[reason] = skipped.get(reason, 0) + 1
            continue
        dist_m = float(run["distance_km"]) * 1000.0
        mv = float(run["moving_seconds"])
        hr = float(run["avg_hr"])
        est = hr_based_vo2max(dist_m, mv, hr, max_hr)

        if d >= race_start and hr / max_hr >= RACE_EFFORT_HR_FRACTION:
            vd = vdot_from_performance(dist_m, mv)
            if vd:
                race_efforts.append(
                    {
                        "date": ds,
                        "activity_id": run.get("activity_id"),
                        "distance_km": run.get("distance_km"),
                        "moving_duration": format_duration_hms(mv),
                        "avg_hr_pct_max": round(hr / max_hr * 100.0, 1),
                        "vdot": round(vd, 1),
                        "_hr_estimate": est,
                    }
                )
        if est is None:
            skipped["hr_too_low"] = skipped.get("hr_too_low", 0) + 1
            continue
        if d >= window_start:
            current.append((est, mv))
            per_run.append(
                {
                    "date": ds,
                    "activity_id": run.get("activity_id"),
                    "distance_km": run.get("distance_km"),
                    "avg_hr": int(hr),
                    "vo2max_estimate": round(est, 1),
                }
            )
        elif d >= prev_start:
            previous.append((est, mv))

    def _wmean(pairs: list[tuple[float, float]]) -> float | None:
        tw = sum(w for _, w in pairs)
        return sum(v * w for v, w in pairs) / tw if tw > 0 else None

    hr_vdot = _wmean(current)
    prev_vdot = _wmean(previous)
    best_race = max(race_efforts, key=lambda r: r["vdot"]) if race_efforts else None

    if hr_vdot is None and best_race is None:
        return {
            "available": False,
            "reason": f"近 {window_days} 天缺少符合条件的平路户外跑（≥3km、≥15 分钟、带心率）。",
            "skipped_runs": skipped,
        }

    # Calibrate the HR model with the athlete's own race effort (Runalyze-style correction factor):
    # the Swain mapping tends to over-estimate VO2max on easy runs for many runners.
    factor = None
    if best_race and best_race.get("_hr_estimate"):
        factor = float(best_race["vdot"]) / float(best_race["_hr_estimate"])
        factor = max(CALIBRATION_FACTOR_MIN, min(CALIBRATION_FACTOR_MAX, factor))
    if best_race:
        best_race.pop("_hr_estimate", None)

    if hr_vdot is not None and factor is not None:
        vdot = hr_vdot * factor
        primary_source = "hr_weighted_calibrated"
    elif hr_vdot is not None:
        vdot = hr_vdot
        primary_source = "hr_weighted_uncalibrated"
    else:
        assert best_race is not None
        vdot = float(best_race["vdot"])
        primary_source = "race_effort"

    trend = None
    if hr_vdot is not None and prev_vdot is not None:
        delta = (hr_vdot - prev_vdot) * (factor or 1.0)
        trend = {
            "previous_window_vdot": round(prev_vdot * (factor or 1.0), 1),
            "delta": round(delta, 1),
            "direction": "up" if delta >= TREND_STABLE_BAND else ("down" if delta <= -TREND_STABLE_BAND else "stable"),
        }

    confidence = (
        "high"
        if len(current) >= CONFIDENCE_HIGH_RUNS
        else ("medium" if len(current) >= CONFIDENCE_MEDIUM_RUNS else "low")
    )
    if primary_source == "hr_weighted_uncalibrated" and confidence == "high":
        confidence = "medium"
    return {
        "available": True,
        "vdot": round(vdot, 1),
        "primary_source": primary_source,
        "hr_weighted_vdot_raw": safe_round(hr_vdot, 1),
        "calibration_factor": safe_round(factor, 3),
        "best_race_effort": best_race,
        "trend_vs_previous_window": trend,
        "runs_used": len(current),
        "confidence": confidence,
        "race_predictions": race_predictions(vdot),
        "training_paces": training_paces(vdot),
        "recent_estimates": sorted(per_run, key=lambda r: r["date"])[-8:],
        "skipped_runs": skipped,
        "provenance": derived_source(
            "跑力(VDOT)：近 30 天平路户外跑按时长加权，单次估算 = Daniels-Gilbert 配速耗氧 ÷ Swain 公式"
            "（%VO2max = (%HRmax − 0.37) / 0.64）；若 60 天内有比赛强度（均心率 ≥ 88% 最大心率）跑步，"
            "用其纯配速 VDOT ÷ 同场心率估算值得到个人校准系数（0.8–1.1）修正心率模型。"
            "成绩预测与训练配速均由 Daniels-Gilbert 方程反解。",
            inputs=["跑步距离", "有效移动时长", "平均心率", "最大心率"],
            note="与佳明手表显示的 VO2max / 比赛预测算法不同，数值可能有差异；越野、跑步机、爬升大的跑步不参与估算。",
            doc_anchor="running-fitness",
        ),
    }
