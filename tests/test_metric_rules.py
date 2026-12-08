"""Boundary tests for the documented rules in docs/METRICS.md (grades, gates, clamps, provenance)."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import math
from typing import Any

import pytest

from garmin_coach_mcp.domain.fit_analysis import (
    SamplePoint,
    analyze_samples,
    classify_pacing,
    default_hr_zones,
    grade_decoupling,
    parse_garmin_hr_zones,
)
from garmin_coach_mcp.domain.fitness import (
    CALIBRATION_FACTOR_MAX,
    estimate_running_fitness,
    hr_based_vo2max,
    vo2_at_velocity,
)
from garmin_coach_mcp.domain.readiness import SCORE_ADJUSTMENTS, evaluate_readiness
from garmin_coach_mcp.domain.training_load import TRIMP_PROVENANCE, classify_tsb, compute_load_metrics

# ----------------------------------------------------------------- .fit computed rules


@pytest.mark.parametrize(
    ("pct", "grade"),
    [(3.49, "excellent"), (3.5, "good"), (5.0, "good"), (5.01, "moderate_drift"), (8.0, "moderate_drift"), (8.01, "high_drift")],
)
def test_decoupling_grade_boundaries(pct: float, grade: str) -> None:
    assert grade_decoupling(pct)[0] == grade


@pytest.mark.parametrize(
    ("delta", "pattern"),
    [(-5.5, "negative_split"), (-3.01, "negative_split"), (-3.0, "even_split"), (5.0, "even_split"), (5.01, "positive_split_slowdown")],
)
def test_pacing_pattern_boundaries(delta: float, pattern: str) -> None:
    assert classify_pacing(delta) == pattern


def test_default_zones_follow_pct_max_hr_and_garmin_floors_win() -> None:
    zones = default_hr_zones(200)
    assert [z.low_bpm for z in zones] == [100, 120, 140, 160, 180]
    assert [z.high_bpm for z in zones[:4]] == [120, 140, 160, 180]

    garmin = parse_garmin_hr_zones(
        [{"sport": "RUNNING", "zone1Floor": 98, "zone2Floor": 118, "zone3Floor": 137, "zone4Floor": 157, "zone5Floor": 176, "maxHeartRateUsed": 196}],
        fallback_max_hr=200,
    )
    assert [z.low_bpm for z in garmin] == [98, 118, 137, 157, 176]
    assert garmin[-1].high_bpm == 196 + 30


def test_fit_analysis_is_labelled_computed_with_doc_link() -> None:
    t0 = datetime(2026, 12, 8, 7, 0, tzinfo=timezone.utc)
    samples = [
        SamplePoint(t0 + timedelta(seconds=i), i * 3.0, 3.0, 150, 170.0, None, None, None)
        for i in range(601)
    ]
    out = analyze_samples(samples)
    assert out["provenance"]["source"] == "computed"
    assert out["provenance"]["doc"] == "docs/METRICS.md#fit-analysis"


# ----------------------------------------------------------------- training load


@pytest.mark.parametrize(
    ("tsb", "status"),
    [(None, "unknown"), (15.01, "fresh"), (15.0, "neutral"), (-10.0, "neutral"), (-10.01, "productive"), (-30.0, "productive"), (-30.01, "overreaching")],
)
def test_tsb_status_boundaries(tsb: float | None, status: str) -> None:
    assert classify_tsb(tsb)[0] == status


def test_monotony_warning_on_uniform_week() -> None:
    start = date(2026, 12, 1)
    loads = [10, 11, 10, 11, 10, 11, 10]
    daily = [{"date": (start + timedelta(days=i)).isoformat(), "trimp": v} for i, v in enumerate(loads)]
    m = compute_load_metrics(daily, report_days=7)
    assert m["monotony_7d"] > 2.0
    assert m["monotony_warning"] is True
    assert m["acwr"] is None  # < 28 days of history
    assert m["confidence"] == "low"


def test_derived_provenance_points_to_metrics_doc() -> None:
    assert TRIMP_PROVENANCE["source"] == "derived"
    assert TRIMP_PROVENANCE["doc"] == "docs/METRICS.md#training-load"
    assert "disclaimer" in TRIMP_PROVENANCE


# ----------------------------------------------------------------- running fitness


def test_hr_based_vo2max_follows_swain_and_daniels() -> None:
    # 10 km in 50 min → v = 200 m/min; HR 160 / 190
    est = hr_based_vo2max(10000, 3000, 160, 190)
    expected = vo2_at_velocity(200.0) / ((160 / 190 - 0.37) / 0.64)
    assert est == pytest.approx(expected, rel=1e-9)
    assert hr_based_vo2max(10000, 3000, 120, 190) is None  # < 65 % HRmax


def test_calibration_factor_is_clamped() -> None:
    as_of = date(2026, 12, 8)
    long_hard = {
        "activity_id": 1,
        "sport": "running",
        "is_running": True,
        "start_time_local": "2026-12-01 07:00:00",
        "distance_km": 24.0,
        "moving_seconds": 120 * 60,
        "avg_hr": 188,
    }
    out = estimate_running_fitness([long_hard], max_hr=190, as_of=as_of)
    assert out["calibration_factor"] == CALIBRATION_FACTOR_MAX
    assert out["primary_source"] == "hr_weighted_calibrated"
    assert out["provenance"]["doc"] == "docs/METRICS.md#running-fitness"


# ----------------------------------------------------------------- readiness


def _readiness(**overrides: Any) -> dict[str, Any]:
    kwargs: dict[str, Any] = {
        "target_date": "2026-12-08",
        "sleep": {"sleep_hours": 7.0, "sleep_score": 75},
        "today_hrv": {"date": "2026-12-08", "last_night_avg_ms": 55, "baseline_low_ms": 45, "status": "BALANCED"},
        "hrv_history": [{"date": f"2026-12-0{d}", "last_night_avg_ms": 55} for d in (5, 6, 7)],
        "daily_history": [{"date": f"2026-12-0{d}", "resting_hr_bpm": 50} for d in (5, 6, 7)]
        + [{"date": "2026-12-08", "resting_hr_bpm": 50}],
        "body_battery_today": {"date": "2026-12-08", "peak": 70, "latest": 50},
        "recent_runs_7d": [],
    }
    kwargs.update(overrides)
    return evaluate_readiness(**kwargs)


def test_readiness_score_is_sum_of_documented_adjustments() -> None:
    v = _readiness(
        today_hrv={"date": "2026-12-08", "last_night_avg_ms": 45, "baseline_low_ms": 40, "status": "BALANCED"},
        daily_history=[{"date": f"2026-12-0{d}", "resting_hr_bpm": 50} for d in (5, 6, 7)]
        + [{"date": "2026-12-08", "resting_hr_bpm": 54}],
    )
    expected = 80 + SCORE_ADJUSTMENTS["hrv_drop_vs_mean"] + SCORE_ADJUSTMENTS["rhr_yellow"] + SCORE_ADJUSTMENTS["body_battery_good"]
    assert v["readiness_score"] == expected == 62
    assert v["signal"] == "yellow"
    assert v["recommended_intensity_cap"] == "easy_aerobic_only"
    assert v["provenance"]["doc"] == "docs/METRICS.md#readiness"


def test_single_red_item_with_decent_score_is_yellow_not_red() -> None:
    v = _readiness(
        sleep={"sleep_hours": 8.0, "sleep_score": 85},
        body_battery_today={"date": "2026-12-08", "peak": 40, "latest": 40},
    )
    assert v["readiness_score"] == 80 + 6 + 5 - 18
    assert v["signal"] == "yellow"


def test_two_red_items_are_red() -> None:
    v = _readiness(
        sleep={"sleep_hours": 5.0, "sleep_score": 60},
        daily_history=[{"date": f"2026-12-0{d}", "resting_hr_bpm": 50} for d in (5, 6, 7)]
        + [{"date": "2026-12-08", "resting_hr_bpm": 57}],
    )
    assert v["signal"] == "red"
    assert v["recovery_level"] == "not_recovered"


def test_no_recovery_signals_is_unknown() -> None:
    v = _readiness(sleep=None, today_hrv=None, hrv_history=[], daily_history=[], body_battery_today=None)
    assert v["signal"] == "unknown"
    assert v["readiness_score"] is None


def test_hard_run_and_load_gates_flag_yellow() -> None:
    v = _readiness(
        recent_runs_7d=[{"distance_km": 12.0, "moving_seconds": 3600, "start_time_local": "2026-12-07 07:00:00"}],
        training_load={"available": True, "acwr": 1.6, "form_tsb": -35.0, "fitness_ctl": 50, "fatigue_atl": 85},
    )
    flags = " ".join(v["risk_flags"])
    assert "12.0 km" in flags and "ACWR 1.6" in flags and "TSB -35.0" in flags
    assert v["signal"] == "yellow"
    base = 80 + 5 + 4  # HRV good + body battery good (sleep 7 h / 75 gets no bonus)
    assert v["readiness_score"] == base + SCORE_ADJUSTMENTS["recent_hard_run"] + SCORE_ADJUSTMENTS["acwr_high"] + SCORE_ADJUSTMENTS["tsb_overreaching"]
    assert math.isclose(v["metrics_snapshot"]["training_load"]["acwr"], 1.6)
