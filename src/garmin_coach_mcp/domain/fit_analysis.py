"""Deterministic FIT binary / ZIP activity parser and running dynamics engine.

All calculations (moving vs stationary time, aerobic decoupling / cardiac drift Pa:Hr,
1km splits, pace stability CV, HR zone distribution, and running biomechanics)
are executed here in pure Python so the LLM never performs arithmetic.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import io
import math
from pathlib import Path
import statistics
from typing import Any
import zipfile

import fitdecode

from .formatting import (
    format_duration_hms,
    meters_to_km,
    pace_sec_to_str,
    safe_round,
    speed_to_pace_sec_per_km,
    speed_to_pace_str,
)
from .provenance import computed_source

# Slower than 0.8 m/s (~20'50"/km) is treated as stationary / waiting at lights / paused.
MOVING_SPEED_THRESHOLD_MPS = 0.8
# Gaps > 15s between consecutive FIT records represent watch auto-pause or manual stop.
MAX_SAMPLE_DT_SECONDS = 15.0
# Skip initial warm-up HR ramp (first 180s) when moving duration is at least 16 minutes.
WARMUP_SKIP_SECONDS = 180.0
MIN_DURATION_FOR_WARMUP_SKIP_SECONDS = 960.0
MAX_FIT_UNCOMPRESSED_BYTES = 50 * 1024 * 1024  # 50 MB zip-bomb safety cap
# Garmin running cadence below this is single-leg (rpm) and is doubled to steps/min.
SINGLE_LEG_CADENCE_MAX = 130.0

DECOUPLING_MIN_MOVING_SECONDS = 300.0
DECOUPLING_MIN_HR_SECONDS = 240.0
DECOUPLING_EXCELLENT_PCT = 3.5
DECOUPLING_GOOD_PCT = 5.0
DECOUPLING_MODERATE_PCT = 8.0

MIN_PARTIAL_SPLIT_M = 199.5
NEGATIVE_SPLIT_SEC_PER_KM = -3.0
EVEN_SPLIT_SEC_PER_KM = 5.0

# Zone lower bounds as fractions of max HR, used only when Garmin's zone table is unavailable.
DEFAULT_ZONE_FLOORS_PCT_MAX_HR: tuple[float, ...] = (0.50, 0.60, 0.70, 0.80, 0.90)
ZONE_NAMES = ("Z1 热身恢复", "Z2 轻松有氧", "Z3 马拉松有氧", "Z4 乳酸阈值", "Z5 无氧极限")

FIT_ANALYSIS_PROVENANCE = computed_source(
    f"由佳明 .fit 逐秒记录直接计算：速度 ≥ {MOVING_SPEED_THRESHOLD_MPS:g} m/s 且采样间隔 ≤ {MAX_SAMPLE_DT_SECONDS:g}s 记为移动；"
    "有氧解耦 = 前后半程（速度 ÷ 心率）之差 ÷ 前半程；每公里分段在公里边界线性插值；心率区间用佳明区间表。",
    doc_anchor="fit-analysis",
)


@dataclass(frozen=True)
class SamplePoint:
    """Normalized per-second (or smart-recording) FIT record frame."""

    timestamp: datetime
    distance_m: float | None
    speed_mps: float | None
    heart_rate: int | None
    cadence_spm: float | None
    step_length_m: float | None
    vertical_oscillation_cm: float | None
    stance_time_ms: float | None


@dataclass(frozen=True)
class HrZoneBoundary:
    """Heart rate zone [low_bpm, high_bpm)."""

    zone: int
    name: str
    low_bpm: int
    high_bpm: int


def default_hr_zones(max_hr: int) -> list[HrZoneBoundary]:
    """Standard 5-zone %MaxHR boundaries when device zone table is unavailable."""
    floors = [int(round(max_hr * pct)) for pct in DEFAULT_ZONE_FLOORS_PCT_MAX_HR]
    return _zones_from_floors(floors, max_hr)


def _zones_from_floors(floors: list[int], max_hr: int) -> list[HrZoneBoundary]:
    highs = floors[1:] + [max_hr + 30]
    return [
        HrZoneBoundary(i + 1, ZONE_NAMES[i], floors[i], highs[i])
        for i in range(len(ZONE_NAMES))
    ]


def parse_garmin_hr_zones(
    raw_zones: Any,
    *,
    fallback_max_hr: int | None = None,
) -> list[HrZoneBoundary]:
    """Parse Garmin Personal API `/biometric-service/heartRateZones/v2` response."""
    items: list[dict[str, Any]] = []
    if isinstance(raw_zones, list):
        items = [x for x in raw_zones if isinstance(x, dict)]
    elif isinstance(raw_zones, dict):
        items = [raw_zones]

    chosen: dict[str, Any] | None = None
    for entry in items:
        sport = str(entry.get("sport") or "").upper()
        if sport == "RUNNING":
            chosen = entry
            break
    if chosen is None and items:
        chosen = items[0]

    if chosen:
        z1 = chosen.get("zone1Floor")
        z2 = chosen.get("zone2Floor")
        z3 = chosen.get("zone3Floor")
        z4 = chosen.get("zone4Floor")
        z5 = chosen.get("zone5Floor")
        max_hr = chosen.get("maxHeartRateUsed") or fallback_max_hr or 200
        if all(isinstance(z, (int, float)) and z > 0 for z in (z1, z2, z3, z4, z5)):
            return _zones_from_floors([int(z1), int(z2), int(z3), int(z4), int(z5)], int(max_hr))

    if fallback_max_hr and fallback_max_hr >= 120:
        return default_hr_zones(fallback_max_hr)
    return []


def extract_fit_bytes(payload: bytes) -> bytes:
    """Return raw FIT bytes from either a .fit binary or a Garmin activity .zip archive."""
    if not payload:
        raise ValueError("Empty FIT/ZIP payload.")
    if payload[:4] == b"PK\x03\x04":
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            fit_infos = [
                info
                for info in archive.infolist()
                if not info.is_dir() and info.filename.lower().endswith(".fit")
            ]
            if not fit_infos:
                fit_infos = [info for info in archive.infolist() if not info.is_dir()]
            if not fit_infos:
                raise ValueError("ZIP archive contains no FIT file.")
            target = fit_infos[0]
            if target.file_size > MAX_FIT_UNCOMPRESSED_BYTES:
                raise ValueError(f"FIT file exceeds safety cap ({target.file_size} bytes).")
            return archive.read(target)
    return payload


def load_fit_bytes_from_path(file_path: str | Path) -> bytes:
    """Load raw FIT bytes from a local .fit or .zip file."""
    path = Path(file_path).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(f"FIT/ZIP file not found: {path}")
    return extract_fit_bytes(path.read_bytes())


def parse_fit_stream(
    payload: bytes,
    *,
    hr_zones: list[HrZoneBoundary] | None = None,
    segment: dict[str, float | None] | None = None,
) -> dict[str, Any]:
    """Parse FIT binary/ZIP bytes and return a complete deterministic running analysis."""
    fit_bytes = extract_fit_bytes(payload)

    raw_records: list[dict[str, Any]] = []
    session_meta: dict[str, Any] = {}
    fit_laps: list[dict[str, Any]] = []

    with fitdecode.FitReader(io.BytesIO(fit_bytes)) as reader:
        for frame in reader:
            if not isinstance(frame, fitdecode.FitDataMessage):
                continue
            if frame.name == "session":
                session_meta = {f.name: f.value for f in frame.fields if f.value is not None}
            elif frame.name == "lap":
                fit_laps.append({f.name: f.value for f in frame.fields if f.value is not None})
            elif frame.name == "record":
                raw_records.append({f.name: f.value for f in frame.fields if f.value is not None})

    sport = str(session_meta.get("sport") or "running").lower()
    is_running_like = sport in {"running", "trail_running", "treadmill", "track_running", "walking", "hiking"}

    samples: list[SamplePoint] = []
    for rec in raw_records:
        ts = rec.get("timestamp")
        if not isinstance(ts, datetime):
            continue

        spd_raw = rec.get("enhanced_speed")
        if spd_raw is None:
            spd_raw = rec.get("speed")
        speed_mps = float(spd_raw) if isinstance(spd_raw, (int, float)) else None

        dist_raw = rec.get("distance")
        distance_m = float(dist_raw) if isinstance(dist_raw, (int, float)) else None

        hr_raw = rec.get("heart_rate")
        heart_rate = int(hr_raw) if isinstance(hr_raw, (int, float)) and hr_raw > 0 else None

        cad_raw = rec.get("cadence")
        frac_cad = rec.get("fractional_cadence") or 0.0
        cadence_spm: float | None = None
        if isinstance(cad_raw, (int, float)) and cad_raw > 0:
            cad_val = float(cad_raw) + (float(frac_cad) if isinstance(frac_cad, (int, float)) else 0.0)
            # Garmin FIT running cadence is single-leg cycles/min (~80-100 rpm) -> multiply by 2 for spm.
            if is_running_like and cad_val < SINGLE_LEG_CADENCE_MAX:
                cadence_spm = cad_val * 2.0
            else:
                cadence_spm = cad_val

        sl_raw = rec.get("step_length")
        step_length_m = (
            float(sl_raw) / 1000.0
            if isinstance(sl_raw, (int, float)) and 200.0 <= float(sl_raw) <= 3000.0
            else None
        )

        vo_raw = rec.get("vertical_oscillation")
        vertical_osc_cm = (
            float(vo_raw) / 10.0
            if isinstance(vo_raw, (int, float)) and 10.0 <= float(vo_raw) <= 300.0
            else None
        )

        st_raw = rec.get("stance_time")
        stance_ms = (
            float(st_raw)
            if isinstance(st_raw, (int, float)) and 80.0 <= float(st_raw) <= 1000.0
            else None
        )

        samples.append(
            SamplePoint(
                timestamp=ts,
                distance_m=distance_m,
                speed_mps=speed_mps,
                heart_rate=heart_rate,
                cadence_spm=cadence_spm,
                step_length_m=step_length_m,
                vertical_oscillation_cm=vertical_osc_cm,
                stance_time_ms=stance_ms,
            )
        )

    result = analyze_samples(
        samples,
        session_meta=session_meta,
        hr_zones=hr_zones,
        segment=segment,
    )
    if fit_laps:
        result["laps"] = summarize_fit_laps(fit_laps, is_running_like=is_running_like)
    return result


MAX_LAPS_RETURNED = 60


def summarize_fit_laps(fit_laps: list[dict[str, Any]], *, is_running_like: bool = True) -> dict[str, Any]:
    """Compact table of device laps (auto-lap, manual lap button, or structured-workout steps)."""
    rows: list[dict[str, Any]] = []
    for idx, lap in enumerate(fit_laps, start=1):
        dist = lap.get("total_distance")
        timer = lap.get("total_timer_time")
        speed = lap.get("enhanced_avg_speed") or lap.get("avg_speed")
        if not speed and isinstance(dist, (int, float)) and isinstance(timer, (int, float)) and timer > 0:
            speed = float(dist) / float(timer)
        cad = lap.get("avg_running_cadence") or lap.get("avg_cadence")
        if isinstance(cad, (int, float)):
            frac = lap.get("avg_fractional_cadence")
            cad = float(cad) + (float(frac) if isinstance(frac, (int, float)) else 0.0)
            if is_running_like and cad < SINGLE_LEG_CADENCE_MAX:
                cad *= 2.0
        rows.append(
            {
                "lap": idx,
                "distance_km": meters_to_km(dist),
                "timer": format_duration_hms(timer),
                "pace": speed_to_pace_str(speed),
                "avg_hr": safe_round(lap.get("avg_heart_rate"), 0),
                "max_hr": safe_round(lap.get("max_heart_rate"), 0),
                "avg_cadence_spm": safe_round(cad, 0),
                "ascent_m": safe_round(lap.get("total_ascent"), 0),
                "intensity": str(lap.get("intensity")) if lap.get("intensity") is not None else None,
                "trigger": str(lap.get("lap_trigger")) if lap.get("lap_trigger") is not None else None,
            }
        )
    return {
        "count": len(rows),
        "truncated": len(rows) > MAX_LAPS_RETURNED,
        "items": rows[:MAX_LAPS_RETURNED],
        "note": "手表记录的分圈（自动分圈/手动按圈/结构化课表步骤），字段取自 .fit lap 消息。",
    }


def analyze_samples(
    samples: list[SamplePoint],
    *,
    session_meta: dict[str, Any] | None = None,
    hr_zones: list[HrZoneBoundary] | None = None,
    segment: dict[str, float | None] | None = None,
) -> dict[str, Any]:
    """Deterministically analyze ordered FIT SamplePoints."""
    meta = session_meta or {}
    if len(samples) < 2:
        return {
            "sample_count": len(samples),
            "error": "Insufficient FIT record samples for stream analysis.",
        }

    ordered = sorted(samples, key=lambda s: s.timestamp)
    wall_elapsed_s = max(0.0, (ordered[-1].timestamp - ordered[0].timestamp).total_seconds())
    session_elapsed_s = float(meta.get("total_elapsed_time") or wall_elapsed_s)
    elapsed_seconds = max(wall_elapsed_s, session_elapsed_s)

    total_distance_m = 0.0
    if ordered[-1].distance_m is not None and ordered[0].distance_m is not None:
        total_distance_m = max(0.0, ordered[-1].distance_m - ordered[0].distance_m)
    if meta.get("total_distance"):
        total_distance_m = max(total_distance_m, float(meta["total_distance"]))

    # Build weighted moving intervals: (dt, cumulative_moving_s, speed_mps, hr, sample)
    moving_intervals: list[tuple[float, float, float, int | None, SamplePoint]] = []
    moving_seconds = 0.0
    moving_distance_m = 0.0

    for prev, curr in zip(ordered, ordered[1:]):
        raw_dt = (curr.timestamp - prev.timestamp).total_seconds()
        if raw_dt <= 0:
            continue
        # Cap gap for watch pause
        dt = min(raw_dt, MAX_SAMPLE_DT_SECONDS)

        spd = curr.speed_mps
        if spd is None and curr.distance_m is not None and prev.distance_m is not None and raw_dt <= MAX_SAMPLE_DT_SECONDS:
            spd = max(0.0, (curr.distance_m - prev.distance_m) / raw_dt)

        if spd is not None and spd >= MOVING_SPEED_THRESHOLD_MPS and raw_dt <= MAX_SAMPLE_DT_SECONDS:
            moving_seconds += dt
            if curr.distance_m is not None and prev.distance_m is not None and curr.distance_m >= prev.distance_m:
                moving_distance_m += curr.distance_m - prev.distance_m
            else:
                moving_distance_m += spd * dt
            moving_intervals.append((dt, moving_seconds, spd, curr.heart_rate, curr))

    stationary_seconds = max(0.0, elapsed_seconds - moving_seconds)
    effective_distance_m = total_distance_m if total_distance_m > 0 else moving_distance_m
    moving_avg_speed = (effective_distance_m / moving_seconds) if moving_seconds > 0 else None
    elapsed_avg_speed = (effective_distance_m / elapsed_seconds) if elapsed_seconds > 0 else None

    # Weighted HR & biomechanics on moving intervals
    hr_weighted_sum = 0.0
    hr_weight = 0.0
    max_hr = 0
    cad_vals: list[tuple[float, float]] = []
    sl_vals: list[tuple[float, float]] = []
    vo_vals: list[tuple[float, float]] = []
    st_vals: list[tuple[float, float]] = []

    for dt, _, _, hr, pt in moving_intervals:
        if hr is not None and hr > 0:
            hr_weighted_sum += hr * dt
            hr_weight += dt
            if hr > max_hr:
                max_hr = hr
        if pt.cadence_spm is not None:
            cad_vals.append((pt.cadence_spm, dt))
        if pt.step_length_m is not None:
            sl_vals.append((pt.step_length_m, dt))
        if pt.vertical_oscillation_cm is not None:
            vo_vals.append((pt.vertical_oscillation_cm, dt))
        if pt.stance_time_ms is not None:
            st_vals.append((pt.stance_time_ms, dt))

    avg_moving_hr = (hr_weighted_sum / hr_weight) if hr_weight > 0 else None
    if meta.get("max_heart_rate"):
        max_hr = max(max_hr, int(meta["max_heart_rate"]))

    # Aerobic decoupling (Pa:Hr %)
    decoupling = _compute_aerobic_decoupling(moving_intervals, moving_seconds)

    # 1 km splits from moving stream
    km_splits, split_consistency = _compute_km_splits(ordered)

    # HR zone distribution
    active_zones = hr_zones or (default_hr_zones(max_hr) if max_hr >= 120 else [])
    zone_breakdown = _compute_hr_zone_distribution(moving_intervals, active_zones)

    segment_result = (
        compute_segment(ordered, segment, whole_pace_s=speed_to_pace_sec_per_km(moving_avg_speed), whole_hr=avg_moving_hr)
        if segment and any(v is not None for v in segment.values())
        else None
    )

    return {
        "sample_count": len(ordered),
        "distance_km": meters_to_km(effective_distance_m),
        "duration": {
            "moving_seconds": int(round(moving_seconds)),
            "moving_hms": format_duration_hms(moving_seconds),
            "elapsed_seconds": int(round(elapsed_seconds)),
            "elapsed_hms": format_duration_hms(elapsed_seconds),
            "paused_or_stationary_seconds": int(round(stationary_seconds)),
            "paused_or_stationary_hms": format_duration_hms(stationary_seconds),
            "stationary_ratio_pct": safe_round(
                (stationary_seconds / elapsed_seconds) * 100.0 if elapsed_seconds > 0 else 0.0,
                1,
            ),
        },
        "pace": {
            "moving_pace": speed_to_pace_str(moving_avg_speed),
            "moving_pace_sec_per_km": safe_round(speed_to_pace_sec_per_km(moving_avg_speed), 1),
            "elapsed_pace": speed_to_pace_str(elapsed_avg_speed),
        },
        "heart_rate": {
            "avg_moving_bpm": safe_round(avg_moving_hr, 1),
            "max_bpm": max_hr if max_hr > 0 else None,
        },
        "aerobic_decoupling": decoupling,
        "running_dynamics": {
            "avg_cadence_spm": safe_round(_weighted_mean(cad_vals), 1),
            "avg_step_length_m": safe_round(_weighted_mean(sl_vals), 2),
            "avg_vertical_oscillation_cm": safe_round(_weighted_mean(vo_vals), 1),
            "avg_ground_contact_ms": safe_round(_weighted_mean(st_vals), 0),
        },
        "split_consistency": split_consistency,
        "km_splits": km_splits,
        "hr_zones": zone_breakdown,
        **({"segment": segment_result} if segment_result is not None else {}),
        "provenance": FIT_ANALYSIS_PROVENANCE,
    }


def _moving_steps(ordered: list[SamplePoint]) -> list[dict[str, Any]]:
    """Per-interval moving steps with cumulative distance (m) and cumulative moving time (s)."""
    steps: list[dict[str, Any]] = []
    cum_dist = 0.0
    cum_mov = 0.0
    for prev, curr in zip(ordered, ordered[1:]):
        raw_dt = (curr.timestamp - prev.timestamp).total_seconds()
        if raw_dt <= 0:
            continue
        dd = 0.0
        if curr.distance_m is not None and prev.distance_m is not None and curr.distance_m >= prev.distance_m:
            dd = curr.distance_m - prev.distance_m
        spd = curr.speed_mps
        if spd is None and raw_dt <= MAX_SAMPLE_DT_SECONDS:
            spd = dd / raw_dt
        cum_dist += dd
        moving = spd is not None and spd >= MOVING_SPEED_THRESHOLD_MPS and raw_dt <= MAX_SAMPLE_DT_SECONDS
        if moving:
            cum_mov += raw_dt
        steps.append(
            {
                "moving": moving,
                "dt": raw_dt if moving else 0.0,
                "dd": dd,
                "hr": curr.heart_rate,
                "cad": curr.cadence_spm,
                "dist_end": cum_dist,
                "mov_end": cum_mov,
            }
        )
    return steps


def compute_segment(
    ordered: list[SamplePoint],
    spec: dict[str, float | None],
    *,
    whole_pace_s: float | None = None,
    whole_hr: float | None = None,
) -> dict[str, Any]:
    """Analyze a custom window of the run (distance or moving-time based).

    spec keys (first match wins): last_km, last_minutes, or start_km / end_km.
    """
    steps = _moving_steps(ordered)
    if not steps:
        return {"available": False, "reason": "样本不足。"}
    total_dist = steps[-1]["dist_end"]
    total_mov = steps[-1]["mov_end"]

    last_km = spec.get("last_km")
    last_min = spec.get("last_minutes")
    if last_km:
        lo, hi, mode = max(0.0, total_dist - float(last_km) * 1000.0), total_dist, "distance"
        label = f"最后 {last_km:g} km"
    elif last_min:
        lo, hi, mode = max(0.0, total_mov - float(last_min) * 60.0), total_mov, "time"
        label = f"最后 {last_min:g} 分钟（按有效移动时间）"
    else:
        start_km = float(spec.get("start_km") or 0.0)
        end_km = spec.get("end_km")
        lo = start_km * 1000.0
        hi = float(end_km) * 1000.0 if end_km is not None else total_dist
        mode = "distance"
        label = f"第 {start_km:g}–{(hi / 1000.0):g} km"
    if hi <= lo:
        return {"available": False, "reason": f"区间无效：{label}（全程 {round(total_dist / 1000.0, 2)} km）。"}

    key = "dist_end" if mode == "distance" else "mov_end"
    sel = [s for s in steps if lo < s[key] <= hi]
    mov_s = sum(s["dt"] for s in sel)
    dist_m = sum(s["dd"] for s in sel)
    stopped_s = sum(1 for s in sel if not s["moving"])
    hr_pairs = [(float(s["hr"]), s["dt"]) for s in sel if s["moving"] and s["hr"]]
    cad_pairs = [(float(s["cad"]), s["dt"]) for s in sel if s["moving"] and s["cad"]]
    if mov_s <= 0 or dist_m <= 0:
        return {"available": False, "reason": f"{label} 内没有有效移动数据。"}

    pace_s = mov_s / (dist_m / 1000.0)
    avg_hr = _weighted_mean(hr_pairs)
    return {
        "available": True,
        "label": label,
        "distance_km": round(dist_m / 1000.0, 2),
        "moving_hms": format_duration_hms(mov_s),
        "moving_pace": pace_sec_to_str(pace_s),
        "avg_hr": safe_round(avg_hr, 0),
        "max_hr": max((int(s["hr"]) for s in sel if s["hr"]), default=None),
        "avg_cadence_spm": safe_round(_weighted_mean(cad_pairs), 0),
        "stopped_samples": stopped_s,
        "vs_whole_run": {
            "pace_delta_sec_per_km": safe_round(pace_s - whole_pace_s, 0) if whole_pace_s else None,
            "hr_delta_bpm": safe_round(avg_hr - whole_hr, 0) if (avg_hr is not None and whole_hr) else None,
            "note": "配速差为正=比全程慢；心率差为正=比全程高。",
        },
    }


def _weighted_mean(pairs: list[tuple[float, float]]) -> float | None:
    if not pairs:
        return None
    total_w = sum(w for _, w in pairs)
    if total_w <= 0:
        return None
    return sum(v * w for v, w in pairs) / total_w


def _compute_aerobic_decoupling(
    moving_intervals: list[tuple[float, float, float, int | None, SamplePoint]],
    total_moving_seconds: float,
) -> dict[str, Any]:
    """Compute first-half vs second-half Efficiency Factor (Speed / HR) decoupling %."""
    if total_moving_seconds < DECOUPLING_MIN_MOVING_SECONDS:
        return {
            "available": False,
            "reason": "有效连续移动时长不足 5 分钟，不计算有氧解耦率。",
        }

    start_offset = (
        WARMUP_SKIP_SECONDS
        if total_moving_seconds >= MIN_DURATION_FOR_WARMUP_SKIP_SECONDS
        else 0.0
    )
    valid = [
        (dt, cum_t, spd, hr)
        for dt, cum_t, spd, hr, _ in moving_intervals
        if cum_t > start_offset and hr is not None and hr > 40
    ]
    effective_span = sum(dt for dt, _, _, _ in valid)
    if effective_span < DECOUPLING_MIN_HR_SECONDS:
        return {
            "available": False,
            "reason": "带有效心率的移动采样不足 4 分钟，无法可靠计算心率漂移。",
        }

    half_span = effective_span / 2.0
    acc = 0.0
    first_spd_w = first_hr_w = first_w = 0.0
    second_spd_w = second_hr_w = second_w = 0.0

    for dt, _, spd, hr in valid:
        assert hr is not None
        if acc + dt <= half_span:
            first_spd_w += spd * dt
            first_hr_w += hr * dt
            first_w += dt
        elif acc >= half_span:
            second_spd_w += spd * dt
            second_hr_w += hr * dt
            second_w += dt
        else:
            w1 = half_span - acc
            w2 = dt - w1
            first_spd_w += spd * w1
            first_hr_w += hr * w1
            first_w += w1
            second_spd_w += spd * w2
            second_hr_w += hr * w2
            second_w += w2
        acc += dt

    if first_w <= 0 or second_w <= 0:
        return {"available": False, "reason": "分段窗口不足。"}

    spd1 = first_spd_w / first_w
    hr1 = first_hr_w / first_w
    spd2 = second_spd_w / second_w
    hr2 = second_hr_w / second_w

    ef1 = spd1 / hr1
    ef2 = spd2 / hr2
    decoupling_pct = ((ef1 - ef2) / ef1) * 100.0
    grade, verdict = grade_decoupling(decoupling_pct)

    return {
        "available": True,
        "warmup_excluded_seconds": int(start_offset),
        "first_half_pace": speed_to_pace_str(spd1),
        "first_half_avg_hr": safe_round(hr1, 1),
        "second_half_pace": speed_to_pace_str(spd2),
        "second_half_avg_hr": safe_round(hr2, 1),
        "decoupling_pct": safe_round(decoupling_pct, 2),
        "grade": grade,
        "verdict": verdict,
    }


def grade_decoupling(decoupling_pct: float) -> tuple[str, str]:
    if decoupling_pct < DECOUPLING_EXCELLENT_PCT:
        return "excellent", f"有氧极稳（心率漂移 < {DECOUPLING_EXCELLENT_PCT:g}%，当前配速完全在有氧舒适区内）"
    if decoupling_pct <= DECOUPLING_GOOD_PCT:
        return "good", f"有氧达标（心率漂移在 {DECOUPLING_GOOD_PCT:g}% 黄金阈值内，耐力底座扎实）"
    if decoupling_pct <= DECOUPLING_MODERATE_PCT:
        return "moderate_drift", (
            f"轻中度心率漂移（{DECOUPLING_GOOD_PCT:g}%–{DECOUPLING_MODERATE_PCT:g}%，"
            "后半程心率相对配速上升，注意补水散热或略降配速）"
        )
    return "high_drift", f"明显心率漂移（> {DECOUPLING_MODERATE_PCT:g}%，当前配速或时长超出当日有氧恢复状态）"


def classify_pacing(second_vs_first_half_sec_per_km: float) -> str:
    delta = second_vs_first_half_sec_per_km
    if delta < NEGATIVE_SPLIT_SEC_PER_KM:
        return "negative_split"
    if abs(delta) <= EVEN_SPLIT_SEC_PER_KM:
        return "even_split"
    return "positive_split_slowdown"


def _compute_km_splits(
    ordered: list[SamplePoint],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Build deterministic 1 km splits from cumulative distance samples."""
    pts = [p for p in ordered if p.distance_m is not None]
    if len(pts) < 2:
        return [], {}

    base_dist = pts[0].distance_m or 0.0
    splits: list[dict[str, Any]] = []
    km_index = 1
    bucket_moving_s = 0.0
    bucket_elapsed_s = 0.0
    bucket_dist_m = 0.0
    bucket_hr_sum = 0.0
    bucket_hr_w = 0.0
    bucket_max_hr = 0
    bucket_cad_sum = 0.0
    bucket_cad_w = 0.0

    def flush_split(dist_m: float, is_partial: bool = False) -> None:
        nonlocal bucket_moving_s, bucket_elapsed_s, bucket_dist_m
        nonlocal bucket_hr_sum, bucket_hr_w, bucket_max_hr, bucket_cad_sum, bucket_cad_w
        if dist_m <= 0 or bucket_moving_s <= 0:
            return
        spd = dist_m / bucket_moving_s
        splits.append(
            {
                "km": km_index if not is_partial else round(km_index - 1 + dist_m / 1000.0, 2),
                "distance_km": round(dist_m / 1000.0, 2),
                "moving_pace": speed_to_pace_str(spd),
                "moving_pace_sec_per_km": safe_round(speed_to_pace_sec_per_km(spd), 1),
                "moving_time": format_duration_hms(bucket_moving_s),
                "paused_seconds": int(round(max(0.0, bucket_elapsed_s - bucket_moving_s))),
                "avg_hr": safe_round(bucket_hr_sum / bucket_hr_w, 1) if bucket_hr_w > 0 else None,
                "max_hr": bucket_max_hr if bucket_max_hr > 0 else None,
                "avg_cadence_spm": safe_round(bucket_cad_sum / bucket_cad_w, 1) if bucket_cad_w > 0 else None,
                "partial": is_partial,
            }
        )
        bucket_moving_s = 0.0
        bucket_elapsed_s = 0.0
        bucket_dist_m = 0.0
        bucket_hr_sum = 0.0
        bucket_hr_w = 0.0
        bucket_max_hr = 0
        bucket_cad_sum = 0.0
        bucket_cad_w = 0.0

    for prev, curr in zip(pts, pts[1:]):
        raw_dt = (curr.timestamp - prev.timestamp).total_seconds()
        if raw_dt <= 0:
            continue
        d_prev = (prev.distance_m or 0.0) - base_dist
        d_curr = (curr.distance_m or 0.0) - base_dist
        dd = max(0.0, d_curr - d_prev)

        dt = min(raw_dt, MAX_SAMPLE_DT_SECONDS)
        spd = (
            curr.speed_mps
            if curr.speed_mps is not None
            else (dd / raw_dt if raw_dt <= MAX_SAMPLE_DT_SECONDS else 0.0)
        )
        is_moving = (
            spd is not None
            and spd >= MOVING_SPEED_THRESHOLD_MPS
            and raw_dt <= MAX_SAMPLE_DT_SECONDS
        )

        rem_dd = dd
        rem_raw_dt = raw_dt
        rem_dt = dt
        seg_start = d_prev

        while rem_dd > 0 and seg_start + rem_dd >= km_index * 1000.0:
            boundary = km_index * 1000.0
            need = max(0.0, boundary - seg_start)
            frac = min(1.0, need / rem_dd) if rem_dd > 0 else 1.0

            bucket_elapsed_s += rem_raw_dt * frac
            if is_moving:
                step_dt = rem_dt * frac
                bucket_moving_s += step_dt
                if curr.heart_rate:
                    bucket_hr_sum += curr.heart_rate * step_dt
                    bucket_hr_w += step_dt
                    bucket_max_hr = max(bucket_max_hr, curr.heart_rate)
                if curr.cadence_spm:
                    bucket_cad_sum += curr.cadence_spm * step_dt
                    bucket_cad_w += step_dt
            bucket_dist_m += need

            flush_split(1000.0, is_partial=False)
            km_index += 1

            seg_start = boundary
            rem_dd -= need
            rem_raw_dt *= 1.0 - frac
            rem_dt *= 1.0 - frac

        if rem_raw_dt > 0 or rem_dd > 0:
            bucket_elapsed_s += rem_raw_dt
            if is_moving and rem_dt > 0:
                bucket_moving_s += rem_dt
                if curr.heart_rate:
                    bucket_hr_sum += curr.heart_rate * rem_dt
                    bucket_hr_w += rem_dt
                    bucket_max_hr = max(bucket_max_hr, curr.heart_rate)
                if curr.cadence_spm:
                    bucket_cad_sum += curr.cadence_spm * rem_dt
                    bucket_cad_w += rem_dt
            bucket_dist_m += rem_dd

    if bucket_dist_m >= MIN_PARTIAL_SPLIT_M and bucket_moving_s > 0:
        flush_split(bucket_dist_m, is_partial=True)

    full_paces = [
        float(s["moving_pace_sec_per_km"])
        for s in splits
        if not s["partial"] and s["moving_pace_sec_per_km"] is not None
    ]
    consistency: dict[str, Any] = {}
    if len(full_paces) >= 2:
        mean_p = statistics.fmean(full_paces)
        stdev_p = statistics.pstdev(full_paces)
        cv_pct = (stdev_p / mean_p) * 100.0 if mean_p > 0 else 0.0
        mid = len(full_paces) // 2
        first_half_mean = statistics.fmean(full_paces[:mid])
        second_half_mean = statistics.fmean(full_paces[mid:])
        delta_sec = second_half_mean - first_half_mean
        consistency = {
            "full_km_count": len(full_paces),
            "fastest_km_pace": pace_sec_to_str(min(full_paces)),
            "slowest_km_pace": pace_sec_to_str(max(full_paces)),
            "pace_cv_pct": safe_round(cv_pct, 2),
            "second_vs_first_half_sec_per_km": safe_round(delta_sec, 1),
            "pacing_pattern": classify_pacing(delta_sec),
        }

    return splits, consistency


def _compute_hr_zone_distribution(
    moving_intervals: list[tuple[float, float, float, int | None, SamplePoint]],
    zones: list[HrZoneBoundary],
) -> list[dict[str, Any]]:
    """Compute exact seconds and percentage in each HR zone across moving intervals."""
    if not zones:
        return []
    totals = {z.zone: 0.0 for z in zones}
    total_hr_seconds = 0.0

    sorted_zones = sorted(zones, key=lambda z: z.zone)
    for dt, _, _, hr, _ in moving_intervals:
        if hr is None or hr <= 0:
            continue
        total_hr_seconds += dt
        placed = False
        for z in sorted_zones:
            if z.low_bpm <= hr < z.high_bpm:
                totals[z.zone] += dt
                placed = True
                break
        if not placed:
            if hr < sorted_zones[0].low_bpm:
                totals[sorted_zones[0].zone] += dt
            else:
                totals[sorted_zones[-1].zone] += dt

    if total_hr_seconds <= 0:
        return []

    return [
        {
            "zone": z.zone,
            "name": z.name,
            "range_bpm": f"{z.low_bpm}-{z.high_bpm}" if z.zone < 5 else f"{z.low_bpm}+",
            "seconds": int(round(totals[z.zone])),
            "duration": format_duration_hms(totals[z.zone]),
            "pct": safe_round((totals[z.zone] / total_hr_seconds) * 100.0, 1),
        }
        for z in sorted_zones
    ]
