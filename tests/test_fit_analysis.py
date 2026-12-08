"""Tests for deterministic FIT stream analysis: pauses, aerobic decoupling, splits, and ZIP safety."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import io
import zipfile

import pytest

from garmin_coach_mcp.domain.fit_analysis import (
    SamplePoint,
    analyze_samples,
    default_hr_zones,
    extract_fit_bytes,
)


def _build_run_samples(
    *,
    first_half_sec: int = 1200,
    second_half_sec: int = 1200,
    pause_gap_sec: int = 0,
    speed1: float = 3.0,
    hr1: int = 145,
    speed2: float = 3.0,
    hr2: int = 146,
) -> list[SamplePoint]:
    t0 = datetime(2026, 12, 8, 10, 0, 0, tzinfo=timezone.utc)
    pts: list[SamplePoint] = []
    dist = 0.0
    cur_t = t0

    pts.append(
        SamplePoint(
            timestamp=cur_t,
            distance_m=0.0,
            speed_mps=speed1,
            heart_rate=hr1,
            cadence_spm=176.0,
            step_length_m=1.02,
            vertical_oscillation_cm=8.4,
            stance_time_ms=242.0,
        )
    )

    for _ in range(first_half_sec):
        cur_t += timedelta(seconds=1)
        dist += speed1
        pts.append(
            SamplePoint(
                timestamp=cur_t,
                distance_m=dist,
                speed_mps=speed1,
                heart_rate=hr1,
                cadence_spm=176.0,
                step_length_m=1.02,
                vertical_oscillation_cm=8.4,
                stance_time_ms=242.0,
            )
        )

    if pause_gap_sec > 0:
        # Simulate standing still / traffic lights + watch pause for `pause_gap_sec`
        cur_t += timedelta(seconds=pause_gap_sec)
        pts.append(
            SamplePoint(
                timestamp=cur_t,
                distance_m=dist,
                speed_mps=0.0,
                heart_rate=110,
                cadence_spm=None,
                step_length_m=None,
                vertical_oscillation_cm=None,
                stance_time_ms=None,
            )
        )

    for _ in range(second_half_sec):
        cur_t += timedelta(seconds=1)
        dist += speed2
        pts.append(
            SamplePoint(
                timestamp=cur_t,
                distance_m=dist,
                speed_mps=speed2,
                heart_rate=hr2,
                cadence_spm=174.0,
                step_length_m=1.00,
                vertical_oscillation_cm=8.6,
                stance_time_ms=248.0,
            )
        )

    return pts


def test_stationary_pause_is_stripped_from_moving_pace() -> None:
    # 40 min actual running at 3.0 m/s (5'33"/km = 7.2 km) + 30 min stationary stop!
    samples = _build_run_samples(
        first_half_sec=1200,
        second_half_sec=1200,
        pause_gap_sec=1800,
        speed1=3.0,
        hr1=145,
        speed2=3.0,
        hr2=146,
    )
    res = analyze_samples(samples, hr_zones=default_hr_zones(190))

    assert res["distance_km"] == 7.2
    assert res["duration"]["moving_seconds"] == 2400
    assert res["duration"]["elapsed_seconds"] == 4200
    assert res["duration"]["paused_or_stationary_seconds"] == 1800
    assert res["pace"]["moving_pace"] == "5'33\""
    # Elapsed pace would be skewed to ~9'43"/km, proving moving_pace isolated real running!
    assert res["pace"]["elapsed_pace"] == "9'43\""
    assert res["aerobic_decoupling"]["available"] is True
    assert res["aerobic_decoupling"]["grade"] == "excellent"
    assert res["aerobic_decoupling"]["decoupling_pct"] < 2.0
    assert len(res["km_splits"]) == 8  # 7 full km + 0.2 km partial


def test_high_cardiac_drift_detected_deterministically() -> None:
    # First half: 3.0 m/s @ 145 bpm; Second half: slows to 2.75 m/s while HR rises to 165 bpm
    samples = _build_run_samples(
        first_half_sec=1200,
        second_half_sec=1200,
        speed1=3.0,
        hr1=145,
        speed2=2.75,
        hr2=165,
    )
    res = analyze_samples(samples)
    dec = res["aerobic_decoupling"]
    assert dec["available"] is True
    assert dec["grade"] == "high_drift"
    assert dec["decoupling_pct"] > 15.0
    assert res["split_consistency"]["pacing_pattern"] == "positive_split_slowdown"


def test_extract_fit_bytes_from_zip_archive() -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("123456_ACTIVITY.fit", b".FIT-DUMMY-BINARY")
    extracted = extract_fit_bytes(buf.getvalue())
    assert extracted == b".FIT-DUMMY-BINARY"


def test_extract_fit_bytes_rejects_empty_payload() -> None:
    with pytest.raises(ValueError, match="Empty"):
        extract_fit_bytes(b"")
