"""Deterministic recovery & running readiness evaluation rules.

All numeric baselines, deltas, and traffic-light readiness verdicts are computed
here in pure functions so the LLM never guesses or fabricates numbers.
"""

from __future__ import annotations

import statistics
from typing import Any

from .formatting import format_duration_hms, meters_to_km, safe_round, speed_to_pace_str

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
        "distance_km": meters_to_km(distance_m),
        "moving_duration": format_duration_hms(moving_s),
        "moving_seconds": int(round(float(moving_s))) if isinstance(moving_s, (int, float)) else None,
        "elapsed_duration": format_duration_hms(elapsed_s),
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
    }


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
        rows.append(
            {
                "date": cdate,
                "resting_hr_bpm": item.get("restingHeartRate"),
                "min_hr_bpm": item.get("minHeartRate"),
                "max_hr_bpm": item.get("maxHeartRate"),
                "avg_stress": item.get("averageStressLevel"),
                "steps": item.get("totalSteps"),
                "body_battery_high": item.get("bodyBatteryHighestValue"),
                "body_battery_low": item.get("bodyBatteryLowestValue"),
                "body_battery_latest": item.get("bodyBatteryMostRecentValue"),
            }
        )
    return sorted(rows, key=lambda r: str(r["date"]))


def evaluate_readiness(
    *,
    target_date: str,
    sleep: dict[str, Any] | None,
    today_hrv: dict[str, Any] | None,
    hrv_history: list[dict[str, Any]],
    daily_history: list[dict[str, Any]],
    body_battery_today: dict[str, Any] | None,
    recent_runs_7d: list[dict[str, Any]],
) -> dict[str, Any]:
    """Deterministically evaluate whether today is suitable for running and at what intensity.

    Scoring & traffic-light rules are explicit and traceable:
    - Starts from neutral/good base of 80 points (or weighted available signals)
    - Deducts or adds points with logged human-readable explanations.
    """
    score = 80.0
    flags: list[str] = []
    positives: list[str] = []
    red_triggers = 0
    yellow_triggers = 0

    # 1. Sleep Gate
    if sleep and sleep.get("sleep_hours") is not None:
        sh = float(sleep["sleep_hours"])
        sscore = sleep.get("sleep_score")
        if sh < 5.5 or (isinstance(sscore, int) and sscore < 50):
            score -= 25.0
            red_triggers += 1
            flags.append(
                f"睡眠明显不足：昨晚仅睡 {sh} 小时"
                + (f"（睡眠分 {sscore}）" if sscore is not None else "")
            )
        elif sh < 6.5 or (isinstance(sscore, int) and sscore < 68):
            score -= 12.0
            yellow_triggers += 1
            flags.append(
                f"睡眠偏少或恢复一般：昨晚 {sh} 小时"
                + (f"（睡眠分 {sscore}）" if sscore is not None else "")
            )
        else:
            if sh >= 7.5 and (sscore is None or sscore >= 80):
                score += 6.0
            positives.append(
                f"睡眠充足：{sh} 小时" + (f"（睡眠分 {sscore}）" if sscore is not None else "")
            )

    # 2. HRV Gate
    hrv_vals = [
        float(d["last_night_avg_ms"])
        for d in hrv_history
        if d.get("last_night_avg_ms") is not None and str(d.get("date")) < target_date
    ]
    baseline_hrv_mean = safe_round(statistics.fmean(hrv_vals), 1) if len(hrv_vals) >= 3 else None

    active_hrv = today_hrv or (hrv_history[-1] if hrv_history else None)
    if active_hrv and active_hrv.get("last_night_avg_ms") is not None:
        ln = float(active_hrv["last_night_avg_ms"])
        status = str(active_hrv.get("status") or "").upper()
        base_low = active_hrv.get("baseline_low_ms")

        if status in {"LOW", "POOR"} or (base_low is not None and ln < float(base_low) - 4):
            score -= 24.0
            red_triggers += 1
            flags.append(
                f"夜间 HRV 显著偏低：{int(ln)} ms"
                + (f"（个人基线下沿 {int(base_low)} ms，状态 {status}）" if base_low else f"（状态 {status}）")
            )
        elif status == "UNBALANCED" or (base_low is not None and ln < float(base_low)):
            score -= 13.0
            yellow_triggers += 1
            flags.append(
                f"夜间 HRV 低于平衡区间：{int(ln)} ms"
                + (f"（基线下沿 {int(base_low)} ms）" if base_low else "")
            )
        elif baseline_hrv_mean is not None and ln < baseline_hrv_mean * 0.86:
            score -= 12.0
            yellow_triggers += 1
            flags.append(f"夜间 HRV ({int(ln)} ms) 较近期均值 ({baseline_hrv_mean} ms) 下跌超 14%")
        else:
            score += 5.0
            positives.append(f"夜间 HRV 处于良好水平：{int(ln)} ms" + (f"（{status}）" if status else ""))

    # 3. Resting Heart Rate (RHR) Elevation Gate
    prior_rhrs = [
        float(r["resting_hr_bpm"])
        for r in daily_history
        if isinstance(r.get("resting_hr_bpm"), (int, float)) and str(r.get("date")) < target_date
    ]
    today_row = next((r for r in reversed(daily_history) if str(r.get("date")) == target_date), None)
    today_rhr = float(today_row["resting_hr_bpm"]) if today_row and isinstance(today_row.get("resting_hr_bpm"), (int, float)) else None
    rhr_baseline = safe_round(statistics.fmean(prior_rhrs), 1) if len(prior_rhrs) >= 3 else None
    rhr_delta = safe_round(today_rhr - rhr_baseline, 1) if (today_rhr is not None and rhr_baseline is not None) else None

    if rhr_delta is not None and today_rhr is not None and rhr_baseline is not None:
        if rhr_delta >= 6.0:
            score -= 20.0
            red_triggers += 1
            flags.append(f"静息心率显著升高：{int(today_rhr)} bpm（较基线 {rhr_baseline} bpm 偏高 +{rhr_delta} bpm）")
        elif rhr_delta >= 3.5:
            score -= 10.0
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
        if bb_peak < 45:
            score -= 18.0
            red_triggers += 1
            flags.append(f"晨起身体电量峰值过低：{int(bb_peak)}/100（身体未充分充电）")
        elif bb_peak < 65:
            score -= 8.0
            yellow_triggers += 1
            flags.append(f"今日身体电量峰值一般：{int(bb_peak)}/100")
        else:
            score += 4.0
            positives.append(f"身体电量充电充分：峰值 {int(bb_peak)}/100")
    if isinstance(bb_latest, (int, float)) and bb_latest < 25:
        score -= 10.0
        yellow_triggers += 1
        flags.append(f"当前剩余身体电量偏低：{int(bb_latest)}/100，晚间不宜上强度")

    # 5. Recent 7-Day Running Load Gate
    total_7d_km = round(sum(float(r.get("distance_km") or 0.0) for r in recent_runs_7d), 2)
    total_7d_min = int(round(sum(float(r.get("moving_seconds") or 0) for r in recent_runs_7d) / 60.0))
    hard_runs_last_48h = [
        r
        for r in recent_runs_7d[:2]
        if (r.get("distance_km") or 0) >= 10.0 or (r.get("aerobic_te") or 0) >= 3.8
    ]
    if hard_runs_last_48h:
        latest_hard = hard_runs_last_48h[0]
        score -= 8.0
        yellow_triggers += 1
        flags.append(
            f"近期刚有较大单次负荷：{latest_hard.get('start_time_local', '')[:10]} "
            f"跑了 {latest_hard.get('distance_km')} km"
            + (f"（有氧 TE {latest_hard.get('aerobic_te')}）" if latest_hard.get("aerobic_te") else "")
            + "，注意避免背靠背上强度"
        )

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
    elif red_triggers >= 1 and final_score < 58 or red_triggers >= 2:
        signal = "red"
        cap = "rest_or_walk"
        headline = "生理恢复信号偏红灯：今天建议休息、拉伸或散步，不要硬顶跑步课表。"
    elif yellow_triggers >= 1 or final_score < 74:
        signal = "yellow"
        cap = "easy_aerobic_only"
        headline = "恢复处于黄灯区间：适合轻松有氧慢跑（全程压在 Z2 心率内、可轻松聊天），不建议跑间歇或节奏跑。"
    else:
        signal = "green"
        cap = "quality_ok"
        headline = "各项生理恢复指标绿灯：可以按原计划正常训练（含节奏/间歇等质量课，注意热身与体感）。"

    return {
        "date": target_date,
        "signal": signal,
        "readiness_score": final_score if available_signals > 0 else None,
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
        },
        "coach_prompt_note": "请再结合跑者主观腿脚酸痛/跟腱膝盖反应与当晚收工时间给出最终排课。",
    }
