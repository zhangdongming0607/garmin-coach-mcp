"""Deterministic recovery & running readiness evaluation rules.

All numeric baselines, deltas, and traffic-light readiness verdicts are computed
here in pure functions so the LLM never guesses or fabricates numbers.
"""

from __future__ import annotations

import statistics
from typing import Any

from .formatting import format_duration_hms, meters_to_km, safe_round, speed_to_pace_str
from .provenance import derived_source
from .training_load import ACWR_CAUTION, ACWR_HIGH, TSB_OVERREACHING

BASE_SCORE = 80.0
RED_SCORE_CUTOFF = 58
YELLOW_SCORE_CUTOFF = 74
MIN_BASELINE_SAMPLES = 3

SLEEP_RED_HOURS = 5.5
SLEEP_RED_SCORE = 50
SLEEP_YELLOW_HOURS = 6.5
SLEEP_YELLOW_SCORE = 68
SLEEP_BONUS_HOURS = 7.5
SLEEP_BONUS_SCORE = 80

HRV_RED_MARGIN_BELOW_BASELINE_MS = 4.0
HRV_DROP_VS_MEAN_RATIO = 0.86

RHR_RED_DELTA_BPM = 6.0
RHR_YELLOW_DELTA_BPM = 3.5

BODY_BATTERY_RED_PEAK = 45
BODY_BATTERY_YELLOW_PEAK = 65
BODY_BATTERY_LOW_LATEST = 25

HARD_RUN_MIN_KM = 10.0
HARD_RUN_MIN_AEROBIC_TE = 3.8
HARD_RUN_RECENT_COUNT = 2

TSB_FRESH_POSITIVE = 5.0

SCORE_ADJUSTMENTS: dict[str, float] = {
    "sleep_red": -25.0,
    "sleep_yellow": -12.0,
    "sleep_good": 6.0,
    "hrv_red": -24.0,
    "hrv_yellow": -13.0,
    "hrv_drop_vs_mean": -12.0,
    "hrv_good": 5.0,
    "rhr_red": -20.0,
    "rhr_yellow": -10.0,
    "body_battery_red": -18.0,
    "body_battery_yellow": -8.0,
    "body_battery_good": 4.0,
    "body_battery_low_latest": -10.0,
    "recent_hard_run": -8.0,
    "acwr_high": -12.0,
    "acwr_caution": -6.0,
    "tsb_overreaching": -10.0,
}

RUNNING_TYPE_KEYS = {
    "running",
    "street_running",
    "track_running",
    "trail_running",
    "treadmill_running",
    "ultra_run",
    "indoor_running",
    "virtual_run",
}


# Fields of `normalize_activity_summary` that are our arithmetic rather than Garmin values.
ACTIVITY_COMPUTED_FIELDS = ("is_running", "paused_seconds", "elapsed_pace")


def normalize_activity_summary(raw: dict[str, Any]) -> dict[str, Any]:
    """Normalize an item from Garmin `search_activities` or `get_activity`."""
    summary = raw.get("summaryDTO") if isinstance(raw.get("summaryDTO"), dict) else raw
    act_type_obj = (
        raw.get("activityType")
        or raw.get("activityTypeDTO")
        or summary.get("activityType")
        or {}
    )
    type_key = str(
        act_type_obj.get("typeKey") if isinstance(act_type_obj, dict) else act_type_obj or "unknown"
    ).lower()

    distance_m = summary.get("distance")
    moving_s = summary.get("movingDuration") or summary.get("duration")
    timer_s = summary.get("duration") or moving_s
    elapsed_s = summary.get("elapsedDuration") or timer_s

    avg_speed = summary.get("averageMovingSpeed") or summary.get("averageSpeed")
    if not avg_speed and isinstance(distance_m, (int, float)) and isinstance(moving_s, (int, float)) and moving_s > 0:
        avg_speed = float(distance_m) / float(moving_s)

    elapsed_speed = (
        float(distance_m) / float(elapsed_s)
        if isinstance(distance_m, (int, float)) and isinstance(elapsed_s, (int, float)) and elapsed_s > 0
        else None
    )

    paused_s = (
        max(0.0, float(elapsed_s) - float(moving_s))
        if isinstance(elapsed_s, (int, float)) and isinstance(moving_s, (int, float))
        else None
    )

    cadence = (
        summary.get("averageRunningCadenceInStepsPerMinute")
        or summary.get("averageRunCadence")
    )
    if isinstance(cadence, (int, float)) and type_key in RUNNING_TYPE_KEYS and 0 < cadence < 130:
        cadence = float(cadence) * 2.0

    return {
        "activity_id": raw.get("activityId"),
        "name": raw.get("activityName") or summary.get("activityName"),
        "sport": type_key,
        "is_running": type_key in RUNNING_TYPE_KEYS or "run" in type_key,
        "start_time_local": summary.get("startTimeLocal") or raw.get("startTimeLocal"),
        "start_time_gmt": summary.get("startTimeGMT") or raw.get("startTimeGMT"),
        "distance_km": meters_to_km(distance_m),
        "moving_duration": format_duration_hms(moving_s),
        "moving_seconds": int(round(float(moving_s))) if isinstance(moving_s, (int, float)) else None,
        "elapsed_duration": format_duration_hms(elapsed_s),
        "elapsed_seconds": int(round(float(elapsed_s))) if isinstance(elapsed_s, (int, float)) else None,
        "paused_seconds": int(round(paused_s)) if paused_s is not None else None,
        "moving_pace": speed_to_pace_str(avg_speed),
        "elapsed_pace": speed_to_pace_str(elapsed_speed),
        "avg_hr": safe_round(summary.get("averageHR"), 0),
        "max_hr": safe_round(summary.get("maxHR"), 0),
        "avg_cadence_spm": safe_round(cadence, 1),
        "elevation_gain_m": safe_round(summary.get("elevationGain"), 1),
        "aerobic_te": safe_round(
            summary.get("aerobicTrainingEffect") or summary.get("trainingEffect"),
            1,
        ),
        "anaerobic_te": safe_round(summary.get("anaerobicTrainingEffect"), 1),
        "training_effect_label": summary.get("trainingEffectLabel") or raw.get("trainingEffectLabel"),
        "training_load": safe_round(summary.get("activityTrainingLoad"), 1),
        "vo2max": safe_round(summary.get("vO2MaxValue"), 1),
        "hr_time_in_zone_s": _extract_time_in_zones(summary, raw),
    }


def _extract_time_in_zones(summary: dict[str, Any], raw: dict[str, Any]) -> list[float] | None:
    """Garmin activity summaries may carry `hrTimeInZone_1..5` (seconds)."""
    vals: list[float] = []
    for i in range(1, 6):
        v = summary.get(f"hrTimeInZone_{i}", raw.get(f"hrTimeInZone_{i}"))
        vals.append(float(v) if isinstance(v, (int, float)) else 0.0)
    return vals if any(v > 0 for v in vals) else None


def normalize_sleep(raw: Any) -> dict[str, Any] | None:
    """Extract compact sleep metrics from Garmin `get_daily_sleep` payload."""
    if not isinstance(raw, dict):
        return None
    dto = raw.get("dailySleepDTO") if isinstance(raw.get("dailySleepDTO"), dict) else raw
    sleep_sec = dto.get("sleepTimeSeconds")
    if not isinstance(sleep_sec, (int, float)) or sleep_sec <= 0:
        return None

    deep_sec = float(dto.get("deepSleepSeconds") or 0)
    rem_sec = float(dto.get("remSleepSeconds") or 0)
    light_sec = float(dto.get("lightSleepSeconds") or 0)
    awake_sec = float(dto.get("awakeSleepSeconds") or 0)

    scores = dto.get("sleepScores") if isinstance(dto.get("sleepScores"), dict) else {}
    overall = scores.get("overall") if isinstance(scores.get("overall"), dict) else {}
    score_val = overall.get("value") if overall else dto.get("sleepScore")

    return {
        "date": dto.get("calendarDate"),
        "sleep_hours": safe_round(float(sleep_sec) / 3600.0, 2),
        "sleep_hms": format_duration_hms(sleep_sec),
        "sleep_score": int(score_val) if isinstance(score_val, (int, float)) else None,
        "qualifier": overall.get("qualifierKey"),
        "deep_pct": safe_round((deep_sec / float(sleep_sec)) * 100.0, 1),
        "rem_pct": safe_round((rem_sec / float(sleep_sec)) * 100.0, 1),
        "light_pct": safe_round((light_sec / float(sleep_sec)) * 100.0, 1),
        "awake_minutes": int(round(awake_sec / 60.0)),
    }


def normalize_hrv_day(raw: Any) -> dict[str, Any] | None:
    """Extract compact HRV metrics from `get_daily_hrv` or an item of `hrvSummaries`."""
    if not isinstance(raw, dict):
        return None
    dto = raw.get("hrvSummary") if isinstance(raw.get("hrvSummary"), dict) else raw
    last_night = dto.get("lastNightAvg")
    weekly_avg = dto.get("weeklyAvg")
    if last_night is None and weekly_avg is None:
        return None

    baseline = dto.get("baseline") if isinstance(dto.get("baseline"), dict) else {}
    balanced_low = baseline.get("balancedLow") or baseline.get("lowUpper")
    balanced_high = baseline.get("balancedUpper")

    return {
        "date": dto.get("calendarDate"),
        "last_night_avg_ms": safe_round(last_night, 0),
        "last_night_5min_high_ms": safe_round(dto.get("lastNight5MinHigh"), 0),
        "weekly_avg_ms": safe_round(weekly_avg, 0),
        "baseline_low_ms": safe_round(balanced_low, 0),
        "baseline_high_ms": safe_round(balanced_high, 0),
        "status": dto.get("status"),
    }


def extract_hrv_list(raw: Any) -> list[dict[str, Any]]:
    """Extract list of normalized HRV days from `get_daily_hrv_summaries`."""
    items: list[Any] = []
    if isinstance(raw, list):
        items = raw
    elif isinstance(raw, dict):
        for key in ("hrvSummaries", "summaries", "data"):
            if isinstance(raw.get(key), list):
                items = raw[key]
                break
    out = [n for x in items if (n := normalize_hrv_day(x)) is not None]
    return sorted(out, key=lambda d: str(d.get("date") or ""))


def normalize_body_battery_list(raw: Any) -> list[dict[str, Any]]:
    """Extract daily Body Battery peak/low/latest from `get_daily_body_battery`."""
    items = raw if isinstance(raw, list) else (raw.get("data", []) if isinstance(raw, dict) else [])
    results: list[dict[str, Any]] = []
    for entry in items:
        if not isinstance(entry, dict):
            continue
        arr = entry.get("bodyBatteryValuesArray")
        vals: list[int] = []
        if isinstance(arr, list):
            for pair in arr:
                if isinstance(pair, (list, tuple)) and len(pair) >= 2 and isinstance(pair[1], (int, float)):
                    vals.append(int(pair[1]))
        high = max(vals) if vals else entry.get("highestValue")
        low = min(vals) if vals else entry.get("lowestValue")
        latest = vals[-1] if vals else entry.get("mostRecentValue")
        results.append(
            {
                "date": entry.get("date") or entry.get("calendarDate"),
                "charged": entry.get("charged"),
                "drained": entry.get("drained"),
                "peak": high,
                "low": low,
                "latest": latest,
            }
        )
    return sorted(results, key=lambda d: str(d.get("date") or ""))


def extract_daily_rhr_and_stress(raw_summaries: Any) -> list[dict[str, Any]]:
    """Extract daily resting heart rate, stress, and body battery from `daily-summaries`."""
    items: list[Any] = []
    if isinstance(raw_summaries, list):
        items = raw_summaries
    elif isinstance(raw_summaries, dict):
        for key in ("allMetrics", "dailySummaries", "summaries", "data"):
            if isinstance(raw_summaries.get(key), list):
                items = raw_summaries[key]
                break
        if not items and raw_summaries.get("calendarDate"):
            items = [raw_summaries]

    rows: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        cdate = item.get("calendarDate")
        if not cdate:
            continue
        # Personal API v2 `dailysummaries` nests metrics (heartRate/stress/bodyBattery/...);
        # older/legacy payloads are flat. Support both.
        hr = _sub(item, "heartRate")
        stress = _sub(item, "stress")
        bb = _sub(item, "bodyBattery")
        steps_obj = _sub(_sub(item, "movement"), "steps")
        rows.append(
            {
                "date": cdate,
                "resting_hr_bpm": _first(hr.get("restingValue"), item.get("restingHeartRate")),
                "min_hr_bpm": _first(hr.get("minValue"), item.get("minHeartRate")),
                "max_hr_bpm": _first(hr.get("maxValue"), item.get("maxHeartRate")),
                "avg_stress": _first(stress.get("avgLevel"), item.get("averageStressLevel")),
                "steps": _first(steps_obj.get("value"), steps_obj.get("total"), item.get("totalSteps")),
                "body_battery_high": _first(bb.get("maxValue"), item.get("bodyBatteryHighestValue")),
                "body_battery_low": _first(bb.get("minValue"), item.get("bodyBatteryLowestValue")),
                "body_battery_latest": _first(bb.get("latestValue"), item.get("bodyBatteryMostRecentValue")),
                "avg_spo2": _sub(item, "pulseOx").get("avgValue"),
                "avg_respiration": _sub(item, "respiration").get("avgValue"),
            }
        )
    return sorted(rows, key=lambda r: str(r["date"]))


def _sub(obj: Any, key: str) -> dict[str, Any]:
    val = obj.get(key) if isinstance(obj, dict) else None
    return val if isinstance(val, dict) else {}


def _first(*vals: Any) -> Any:
    for v in vals:
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return v
    return None


def evaluate_readiness(
    *,
    target_date: str,
    sleep: dict[str, Any] | None,
    today_hrv: dict[str, Any] | None,
    hrv_history: list[dict[str, Any]],
    daily_history: list[dict[str, Any]],
    body_battery_today: dict[str, Any] | None,
    recent_runs_7d: list[dict[str, Any]],
    training_load: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Deterministically evaluate whether today is suitable for running and at what intensity.

    Scoring & traffic-light rules are explicit and traceable:
    - Starts from neutral/good base of 80 points (or weighted available signals)
    - Deducts or adds points with logged human-readable explanations.
    """
    adj = SCORE_ADJUSTMENTS
    score = BASE_SCORE
    flags: list[str] = []
    positives: list[str] = []
    red_triggers = 0
    yellow_triggers = 0

    # 1. Sleep Gate
    if sleep and sleep.get("sleep_hours") is not None:
        sh = float(sleep["sleep_hours"])
        sscore = sleep.get("sleep_score")
        if sh < SLEEP_RED_HOURS or (isinstance(sscore, int) and sscore < SLEEP_RED_SCORE):
            score += adj["sleep_red"]
            red_triggers += 1
            flags.append(
                f"睡眠明显不足：昨晚仅睡 {sh} 小时"
                + (f"（睡眠分 {sscore}）" if sscore is not None else "")
            )
        elif sh < SLEEP_YELLOW_HOURS or (isinstance(sscore, int) and sscore < SLEEP_YELLOW_SCORE):
            score += adj["sleep_yellow"]
            yellow_triggers += 1
            flags.append(
                f"睡眠偏少或恢复一般：昨晚 {sh} 小时"
                + (f"（睡眠分 {sscore}）" if sscore is not None else "")
            )
        else:
            if sh >= SLEEP_BONUS_HOURS and (sscore is None or sscore >= SLEEP_BONUS_SCORE):
                score += adj["sleep_good"]
            positives.append(
                f"睡眠充足：{sh} 小时" + (f"（睡眠分 {sscore}）" if sscore is not None else "")
            )

    # 2. HRV Gate
    hrv_vals = [
        float(d["last_night_avg_ms"])
        for d in hrv_history
        if d.get("last_night_avg_ms") is not None and str(d.get("date")) < target_date
    ]
    baseline_hrv_mean = safe_round(statistics.fmean(hrv_vals), 1) if len(hrv_vals) >= MIN_BASELINE_SAMPLES else None

    active_hrv = today_hrv or (hrv_history[-1] if hrv_history else None)
    if active_hrv and active_hrv.get("last_night_avg_ms") is not None:
        ln = float(active_hrv["last_night_avg_ms"])
        status = str(active_hrv.get("status") or "").upper()
        base_low = active_hrv.get("baseline_low_ms")

        if status in {"LOW", "POOR"} or (
            base_low is not None and ln < float(base_low) - HRV_RED_MARGIN_BELOW_BASELINE_MS
        ):
            score += adj["hrv_red"]
            red_triggers += 1
            flags.append(
                f"夜间 HRV 显著偏低：{int(ln)} ms"
                + (f"（个人基线下沿 {int(base_low)} ms，状态 {status}）" if base_low else f"（状态 {status}）")
            )
        elif status == "UNBALANCED" or (base_low is not None and ln < float(base_low)):
            score += adj["hrv_yellow"]
            yellow_triggers += 1
            flags.append(
                f"夜间 HRV 低于平衡区间：{int(ln)} ms"
                + (f"（基线下沿 {int(base_low)} ms）" if base_low else "")
            )
        elif baseline_hrv_mean is not None and ln < baseline_hrv_mean * HRV_DROP_VS_MEAN_RATIO:
            score += adj["hrv_drop_vs_mean"]
            yellow_triggers += 1
            drop_pct = round((1 - HRV_DROP_VS_MEAN_RATIO) * 100)
            flags.append(f"夜间 HRV ({int(ln)} ms) 较近期均值 ({baseline_hrv_mean} ms) 下跌超 {drop_pct}%")
        else:
            score += adj["hrv_good"]
            positives.append(f"夜间 HRV 处于良好水平：{int(ln)} ms" + (f"（{status}）" if status else ""))

    # 3. Resting Heart Rate (RHR) Elevation Gate
    prior_rhrs = [
        float(r["resting_hr_bpm"])
        for r in daily_history
        if isinstance(r.get("resting_hr_bpm"), (int, float)) and str(r.get("date")) < target_date
    ]
    today_row = next((r for r in reversed(daily_history) if str(r.get("date")) == target_date), None)
    today_rhr = float(today_row["resting_hr_bpm"]) if today_row and isinstance(today_row.get("resting_hr_bpm"), (int, float)) else None
    rhr_baseline = safe_round(statistics.fmean(prior_rhrs), 1) if len(prior_rhrs) >= MIN_BASELINE_SAMPLES else None
    rhr_delta = safe_round(today_rhr - rhr_baseline, 1) if (today_rhr is not None and rhr_baseline is not None) else None

    if rhr_delta is not None and today_rhr is not None and rhr_baseline is not None:
        if rhr_delta >= RHR_RED_DELTA_BPM:
            score += adj["rhr_red"]
            red_triggers += 1
            flags.append(f"静息心率显著升高：{int(today_rhr)} bpm（较基线 {rhr_baseline} bpm 偏高 +{rhr_delta} bpm）")
        elif rhr_delta >= RHR_YELLOW_DELTA_BPM:
            score += adj["rhr_yellow"]
            yellow_triggers += 1
            flags.append(f"静息心率轻度偏高：{int(today_rhr)} bpm（较基线 {rhr_baseline} bpm 偏高 +{rhr_delta} bpm）")
        else:
            positives.append(f"静息心率平稳：{int(today_rhr)} bpm（基线 {rhr_baseline} bpm）")

    # 4. Body Battery Gate
    bb_peak = (
        body_battery_today.get("peak")
        if body_battery_today and body_battery_today.get("peak") is not None
        else (today_row.get("body_battery_high") if today_row else None)
    )
    bb_latest = (
        body_battery_today.get("latest")
        if body_battery_today and body_battery_today.get("latest") is not None
        else (today_row.get("body_battery_latest") if today_row else None)
    )
    if isinstance(bb_peak, (int, float)):
        if bb_peak < BODY_BATTERY_RED_PEAK:
            score += adj["body_battery_red"]
            red_triggers += 1
            flags.append(f"晨起身体电量峰值过低：{int(bb_peak)}/100（身体未充分充电）")
        elif bb_peak < BODY_BATTERY_YELLOW_PEAK:
            score += adj["body_battery_yellow"]
            yellow_triggers += 1
            flags.append(f"今日身体电量峰值一般：{int(bb_peak)}/100")
        else:
            score += adj["body_battery_good"]
            positives.append(f"身体电量充电充分：峰值 {int(bb_peak)}/100")
    if isinstance(bb_latest, (int, float)) and bb_latest < BODY_BATTERY_LOW_LATEST:
        score += adj["body_battery_low_latest"]
        yellow_triggers += 1
        flags.append(f"当前剩余身体电量偏低：{int(bb_latest)}/100，晚间不宜上强度")

    # 5. Recent 7-Day Running Load Gate
    total_7d_km = round(sum(float(r.get("distance_km") or 0.0) for r in recent_runs_7d), 2)
    total_7d_min = int(round(sum(float(r.get("moving_seconds") or 0) for r in recent_runs_7d) / 60.0))
    hard_runs_last_48h = [
        r
        for r in recent_runs_7d[:HARD_RUN_RECENT_COUNT]
        if (r.get("distance_km") or 0) >= HARD_RUN_MIN_KM or (r.get("aerobic_te") or 0) >= HARD_RUN_MIN_AEROBIC_TE
    ]
    if hard_runs_last_48h:
        latest_hard = hard_runs_last_48h[0]
        score += adj["recent_hard_run"]
        yellow_triggers += 1
        flags.append(
            f"近期刚有较大单次负荷：{latest_hard.get('start_time_local', '')[:10]} "
            f"跑了 {latest_hard.get('distance_km')} km"
            + (f"（有氧 TE {latest_hard.get('aerobic_te')}）" if latest_hard.get("aerobic_te") else "")
            + "，注意避免背靠背上强度"
        )

    # 6. Derived training-load gate (ACWR / TSB); only when enough history exists.
    load_snapshot: dict[str, Any] | None = None
    if training_load and training_load.get("available"):
        acwr = training_load.get("acwr")
        tsb = training_load.get("form_tsb")
        if isinstance(acwr, (int, float)):
            if acwr > ACWR_HIGH:
                score += adj["acwr_high"]
                yellow_triggers += 1
                flags.append(f"训练负荷骤增：急慢性负荷比 ACWR {acwr}（>{ACWR_HIGH:g}，伤病风险高）")
            elif acwr > ACWR_CAUTION:
                score += adj["acwr_caution"]
                yellow_triggers += 1
                flags.append(f"训练负荷上升偏快：ACWR {acwr}（{ACWR_CAUTION:g}–{ACWR_HIGH:g}）")
        if isinstance(tsb, (int, float)):
            if tsb < TSB_OVERREACHING:
                score += adj["tsb_overreaching"]
                yellow_triggers += 1
                flags.append(f"疲劳累积过深：状态值 TSB {tsb}（< {TSB_OVERREACHING:g}）")
            elif tsb > TSB_FRESH_POSITIVE:
                positives.append(f"身体状态新鲜：TSB {tsb}")
        load_snapshot = {
            "fitness_ctl": training_load.get("fitness_ctl"),
            "fatigue_atl": training_load.get("fatigue_atl"),
            "form_tsb": tsb,
            "acwr": acwr,
            "acwr_status": training_load.get("acwr_status"),
            "confidence": training_load.get("confidence"),
            "source": "derived",
        }

    final_score = max(0, min(100, int(round(score))))

    available_signals = sum(
        1
        for x in (
            sleep and sleep.get("sleep_hours"),
            active_hrv and active_hrv.get("last_night_avg_ms"),
            today_rhr,
            bb_peak,
        )
        if x is not None
    )

    if available_signals == 0:
        signal = "unknown"
        cap = "check_subjective_feel"
        headline = "当日尚未同步睡眠/HRV/心率等恢复数据，请先在 Garmin Connect App 同步手表后再判。"
    elif red_triggers >= 1 and final_score < RED_SCORE_CUTOFF or red_triggers >= 2:
        signal = "red"
        cap = "rest_or_walk"
        headline = "生理恢复信号偏红灯：今天建议休息、拉伸或散步，不要硬顶跑步课表。"
    elif yellow_triggers >= 1 or final_score < YELLOW_SCORE_CUTOFF:
        signal = "yellow"
        cap = "easy_aerobic_only"
        headline = "恢复处于黄灯区间：适合轻松有氧慢跑（全程压在 Z2 心率内、可轻松聊天），不建议跑间歇或节奏跑。"
    else:
        signal = "green"
        cap = "quality_ok"
        headline = "各项生理恢复指标绿灯：可以按原计划正常训练（含节奏/间歇等质量课，注意热身与体感）。"

    if available_signals == 0:
        recovery_level = "unknown"
    elif signal == "red":
        recovery_level = "not_recovered"
    elif signal == "yellow":
        recovery_level = "partially_recovered"
    else:
        recovery_level = "recovered"

    return {
        "date": target_date,
        "signal": signal,
        "recovery_level": recovery_level,
        "readiness_score": final_score if available_signals > 0 else None,
        "provenance": derived_source(
            f"规则打分：起始 {BASE_SCORE:g} 分，按睡眠、夜间 HRV 与基线、静息心率较基线偏移、身体电量、近期大负荷、"
            f"ACWR/TSB 逐项加减分；任一红灯项且总分 < {RED_SCORE_CUTOFF} 或两项红灯判红灯，"
            f"任一黄灯项或总分 < {YELLOW_SCORE_CUTOFF} 判黄灯。",
            inputs=["睡眠", "HRV", "静息心率", "身体电量", "近期活动"],
            note="佳明 Personal API 未开放官方“训练准备度”，此分数为本工具独立推算，与手表上的数值不同。",
            doc_anchor="readiness",
        ),
        "recommended_intensity_cap": cap,
        "headline": headline,
        "risk_flags": flags,
        "positive_signals": positives,
        "metrics_snapshot": {
            "sleep": sleep,
            "hrv_today": active_hrv,
            "hrv_baseline_mean_ms": baseline_hrv_mean,
            "resting_hr_today_bpm": int(today_rhr) if today_rhr is not None else None,
            "resting_hr_baseline_bpm": rhr_baseline,
            "resting_hr_delta_bpm": rhr_delta,
            "body_battery_peak": bb_peak,
            "body_battery_latest": bb_latest,
            "recent_7d_run_count": len(recent_runs_7d),
            "recent_7d_distance_km": total_7d_km,
            "recent_7d_moving_minutes": total_7d_min,
            "training_load": load_snapshot,
        },
        "coach_prompt_note": "请再结合跑者主观腿脚酸痛/跟腱膝盖反应与当晚收工时间给出最终排课。",
    }
