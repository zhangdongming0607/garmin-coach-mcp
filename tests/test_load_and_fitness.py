"""Tests for derived training load, running fitness (VDOT) and the wiring into the service layer."""

from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace
from typing import Any

import pytest

from garmin_coach_mcp.domain.fitness import (
    estimate_running_fitness,
    predict_race_seconds,
    training_paces,
    vdot_from_performance,
)
from garmin_coach_mcp.domain.physiology import resolve_physiology
from garmin_coach_mcp.domain.readiness import evaluate_readiness
from garmin_coach_mcp.domain.training_load import (
    banister_trimp,
    build_daily_load_series,
    classify_acwr,
    compute_load_metrics,
    intensity_distribution,
    weekly_summaries,
)
from garmin_coach_mcp.service import GarminCoachService

# ----------------------------------------------------------------- training load


def test_banister_trimp_matches_formula_and_sex_coefficients() -> None:
    # 60 min, HRr = (150-50)/(190-50) = 0.714
    male = banister_trimp(3600, 150, 50, 190)
    female = banister_trimp(3600, 150, 50, 190, sex="female")
    assert male == pytest.approx(60 * 0.7142857 * 0.64 * 2.718281828 ** (1.92 * 0.7142857), rel=1e-4)
    assert female is not None and male is not None and female != male
    assert banister_trimp(None, 150, 50, 190) is None
    assert banister_trimp(3600, 150, 50, 60) is None  # implausible HR reserve


def _act(day: date, km: float, minutes: float, hr: float, sport: str = "running", **extra: Any) -> dict[str, Any]:
    return {
        "activity_id": int(day.strftime("%Y%m%d")) * 10 + int(km),
        "sport": sport,
        "is_running": "run" in sport,
        "start_time_local": f"{day.isoformat()} 07:00:00",
        "distance_km": km,
        "moving_seconds": int(minutes * 60),
        "avg_hr": hr,
        "max_hr": hr + 15,
        **extra,
    }


def test_constant_training_converges_to_steady_state() -> None:
    end = date(2026, 12, 8)
    start = end - timedelta(days=119)
    acts = [_act(start + timedelta(days=i), 8.0, 45, 140) for i in range(120)]
    daily = build_daily_load_series(acts, start=start, end=end, rest_hr=50, max_hr=190)
    m = compute_load_metrics(daily, report_days=14)
    assert m["available"] is True
    assert m["fitness_ctl"] == pytest.approx(m["fatigue_atl"], abs=0.5)
    assert m["form_tsb"] == pytest.approx(0.0, abs=0.5)
    assert m["acwr"] == pytest.approx(1.0, abs=0.01)
    assert m["acwr_status"] == "optimal"
    assert m["monotony_7d"] is None  # zero variance → undefined, not infinite
    assert m["confidence"] == "high"
    assert len(m["series"]) == 14


def test_load_spike_flags_high_acwr_and_negative_tsb() -> None:
    end = date(2026, 12, 8)
    start = end - timedelta(days=89)
    acts = [_act(start + timedelta(days=i), 5.0, 30, 135) for i in range(0, 83, 2)]
    acts += [_act(end - timedelta(days=i), 15.0, 90, 160) for i in range(7)]
    daily = build_daily_load_series(acts, start=start, end=end, rest_hr=50, max_hr=190)
    m = compute_load_metrics(daily, report_days=7)
    assert m["acwr"] > 1.5
    assert m["acwr_status"] == "high_risk"
    assert m["form_tsb"] < -10
    assert m["ctl_ramp_7d"] > 0


def test_classify_acwr_boundaries() -> None:
    assert classify_acwr(None)[0] == "unknown"
    assert classify_acwr(0.7)[0] == "low"
    assert classify_acwr(1.3)[0] == "optimal"
    assert classify_acwr(1.4)[0] == "caution"
    assert classify_acwr(1.6)[0] == "high_risk"


def test_weekly_summaries_group_by_monday() -> None:
    start = date(2026, 11, 30)  # Monday
    acts = [_act(start + timedelta(days=i), 10.0, 50, 140) for i in range(14)]
    daily = build_daily_load_series(acts, start=start, end=start + timedelta(days=13), rest_hr=50, max_hr=190)
    weeks = weekly_summaries(daily, weeks=4)
    assert [w["week_start"] for w in weeks] == ["2026-11-30", "2026-12-07"]
    assert weeks[0]["run_km"] == 70.0 and weeks[0]["sessions"] == 7


def test_intensity_distribution_prefers_garmin_zone_seconds() -> None:
    floors = [95.0, 114.0, 133.0, 152.0, 171.0]
    exact = intensity_distribution(
        [_act(date(2026, 12, 1), 10, 60, 140, hr_time_in_zone_s=[600, 2400, 300, 300, 0])],
        zone_floors=floors,
    )
    assert exact["low_pct_z1_z2"] == pytest.approx(83.3, abs=0.1)
    assert exact["provenance"]["source"] == "garmin"

    approx = intensity_distribution([_act(date(2026, 12, 1), 10, 60, 140)], zone_floors=floors)
    assert approx["moderate_pct_z3"] == 100.0
    assert approx["pattern"] == "threshold_heavy"
    assert approx["provenance"]["source"] == "derived"


# ----------------------------------------------------------------- fitness / VDOT


@pytest.mark.parametrize(
    ("distance", "seconds", "expected_vdot"),
    [
        (5000, 19 * 60 + 57, 50.0),  # Daniels table: VDOT 50 → 5K 19:57
        (10000, 41 * 60 + 21, 50.0),  # 10K 41:21
        (42195, 3 * 3600 + 10 * 60 + 49, 50.0),  # M 3:10:49
        (5000, 30 * 60 + 40, 30.0),  # VDOT 30 → 5K 30:40
    ],
)
def test_vdot_matches_daniels_tables(distance: float, seconds: float, expected_vdot: float) -> None:
    assert vdot_from_performance(distance, seconds) == pytest.approx(expected_vdot, abs=0.3)


def test_race_prediction_round_trips_and_paces_ordered() -> None:
    secs = predict_race_seconds(50.0, 21097.5)
    assert secs == pytest.approx(1 * 3600 + 31 * 60 + 35, abs=20)
    assert vdot_from_performance(21097.5, secs) == pytest.approx(50.0, abs=0.01)
    paces = training_paces(50.0)
    assert paces["threshold"] == "4'15\"/km"
    assert paces["interval"] == "3'55\"/km"


def test_estimate_running_fitness_uses_hr_model_and_filters_runs() -> None:
    as_of = date(2026, 12, 8)
    runs = [
        # Easy runs at 5:30/km and ~74% HRmax → consistent VDOT around low 50s.
        _act(as_of - timedelta(days=i), 10.0, 55, 140, elevation_gain_m=40) for i in range(1, 25, 3)
    ]
    runs.append(_act(as_of - timedelta(days=2), 2.0, 12, 150))  # too short
    runs.append(_act(as_of - timedelta(days=3), 12.0, 80, 150, sport="trail_running"))  # terrain
    runs.append(_act(as_of - timedelta(days=4), 10.0, 60, 150, elevation_gain_m=400))  # too hilly
    out = estimate_running_fitness(runs, max_hr=190, as_of=as_of)
    assert out["available"] is True
    assert out["primary_source"] == "hr_weighted_uncalibrated"
    assert 40 < out["vdot"] < 60
    assert out["runs_used"] == 8 and out["confidence"] == "medium"  # uncalibrated caps confidence
    assert out["skipped_runs"] == {"too_short": 1, "terrain_or_indoor": 1, "too_hilly": 1}
    assert out["provenance"]["source"] == "derived"
    assert set(out["race_predictions"]) == {"5k", "10k", "half_marathon", "marathon"}


def test_estimate_running_fitness_calibrates_hr_model_with_race_effort() -> None:
    as_of = date(2026, 12, 8)
    runs = [_act(as_of - timedelta(days=i), 8.0, 50, 130) for i in range(1, 20, 4)]
    runs.append(_act(as_of - timedelta(days=10), 10.0, 41.35, 172))  # 41:21 10K at 90.5% HRmax
    out = estimate_running_fitness(runs, max_hr=190, as_of=as_of)
    assert out["primary_source"] == "hr_weighted_calibrated"
    assert out["best_race_effort"]["vdot"] == pytest.approx(50.0, abs=0.3)
    assert "_hr_estimate" not in out["best_race_effort"]
    # Raw Swain estimate over-reads on easy runs; calibration pulls it back toward the race VDOT.
    assert out["hr_weighted_vdot_raw"] > out["vdot"]
    assert 0.8 <= out["calibration_factor"] < 1.0
    assert out["vdot"] == pytest.approx(50.8, abs=1.0)


def test_estimate_running_fitness_unavailable_without_eligible_runs() -> None:
    out = estimate_running_fitness([], max_hr=190, as_of=date(2026, 12, 8))
    assert out["available"] is False


# ----------------------------------------------------------------- physiology & readiness


def test_extract_daily_rows_supports_personal_api_v2_nested_shape() -> None:
    """Regression: real cn Personal API v2 `dailysummaries` nests heartRate/stress/bodyBattery."""
    from garmin_coach_mcp.domain.readiness import extract_daily_rhr_and_stress

    v2 = {
        "data": [
            {
                "calendarDate": "2026-12-07",
                "includesWellnessData": True,
                "heartRate": {"minValue": 68, "maxValue": 112, "restingValue": 70},
                "stress": {"avgLevel": 36, "maxLevel": 89, "qualifier": "stressful"},
                "bodyBattery": {"minValue": 13, "maxValue": 43, "latestValue": 28},
                "movement": {"steps": {"value": 8123, "goal": 8000}},
                "pulseOx": {"avgValue": 93},
                "respiration": {"avgValue": 18},
            }
        ]
    }
    row = extract_daily_rhr_and_stress(v2)[0]
    assert row["resting_hr_bpm"] == 70
    assert row["avg_stress"] == 36
    assert (row["body_battery_high"], row["body_battery_low"], row["body_battery_latest"]) == (43, 13, 28)
    assert row["steps"] == 8123
    assert row["avg_spo2"] == 93

    legacy = extract_daily_rhr_and_stress([{"calendarDate": "2026-12-07", "restingHeartRate": 52, "totalSteps": 9000}])[0]
    assert legacy["resting_hr_bpm"] == 52 and legacy["steps"] == 9000


def test_resolve_physiology_fallbacks_are_reported() -> None:
    p = resolve_physiology(
        zones_raw=None,
        profile_raw={"userData": {"gender": "FEMALE"}},
        daily_rows=[{"date": f"2026-12-0{i}", "resting_hr_bpm": 48 + i} for i in range(1, 6)],
        activities=[{"max_hr": 181}, {"max_hr": 186}],
    )
    assert p["max_hr"] == 186 and p["max_hr_source"] == "observed_activity_max"
    assert p["rest_hr"] == 51 and p["rest_hr_source"] == "median_daily_rhr_14d"
    assert p["sex"] == "female"
    assert len(p["zone_floors"]) == 5


def test_readiness_penalizes_load_spike_and_labels_provenance() -> None:
    base_kwargs: dict[str, Any] = {
        "target_date": "2026-12-08",
        "sleep": {"sleep_hours": 7.8, "sleep_score": 85},
        "today_hrv": {"date": "2026-12-08", "last_night_avg_ms": 58, "baseline_low_ms": 50, "status": "BALANCED"},
        "hrv_history": [],
        "daily_history": [],
        "body_battery_today": {"peak": 88, "latest": 65},
        "recent_runs_7d": [],
    }
    calm = evaluate_readiness(**base_kwargs)
    spiked = evaluate_readiness(
        **base_kwargs,
        training_load={"available": True, "acwr": 1.7, "form_tsb": -35, "fitness_ctl": 40, "fatigue_atl": 75},
    )
    assert calm["signal"] == "green" and calm["recovery_level"] == "recovered"
    assert spiked["signal"] == "yellow" and spiked["recovery_level"] == "partially_recovered"
    assert spiked["readiness_score"] < calm["readiness_score"]
    assert spiked["metrics_snapshot"]["training_load"]["acwr"] == 1.7
    assert calm["provenance"]["source"] == "derived"


# ----------------------------------------------------------------- service wiring (fake Garmin)


class _FakeClient:
    def __init__(self, activities: list[dict[str, Any]]) -> None:
        self._acts = activities

    def search_activities(self, *, start: int, limit: int, start_date: date, end_date: date) -> list[dict[str, Any]]:
        rows = [a for a in self._acts if start_date.isoformat() <= a["startTimeLocal"][:10] <= end_date.isoformat()]
        return rows[start : start + limit]

    def get_heart_rate_zones(self) -> list[dict[str, Any]]:
        return [
            {
                "sport": "RUNNING",
                "zone1Floor": 95,
                "zone2Floor": 114,
                "zone3Floor": 133,
                "zone4Floor": 152,
                "zone5Floor": 171,
                "maxHeartRateUsed": 190,
                "restingHeartRateUsed": 50,
                "lactateThresholdHeartRateUsed": 168,
            }
        ]

    def get_user_profile_settings(self) -> dict[str, Any]:
        return {"userData": {"gender": "MALE"}, "measurementSystem": "metric"}

    def get_daily_summaries(self, start: date, end: date) -> dict[str, Any]:
        days = (end - start).days + 1
        return {"data": [{"calendarDate": (start + timedelta(days=i)).isoformat(), "restingHeartRate": 50} for i in range(days)]}

    def get_daily_vo2_max(self, start: date, end: date, *, sport: list[str]) -> list[dict[str, Any]]:
        return [
            {"running": {"calendarDate": "2026-09-10", "vo2MaxPreciseValue": 51.2}},
            {"running": {"calendarDate": "2026-12-06", "vo2MaxPreciseValue": 52.4}},
        ]


class _FakeGateway:
    def __init__(self, client: _FakeClient) -> None:
        self._client = client
        self.config = SimpleNamespace(region="cn")

    def call(self, fn: Any) -> Any:
        return fn(self._client)


def _raw_activity(day: date, km: float, minutes: float, hr: float) -> dict[str, Any]:
    return {
        "activityId": int(day.strftime("%Y%m%d")),
        "activityName": "跑步",
        "activityType": {"typeKey": "running"},
        "startTimeLocal": f"{day.isoformat()} 07:00:00",
        "distance": km * 1000,
        "movingDuration": minutes * 60,
        "elapsedDuration": minutes * 60,
        "averageHR": hr,
        "maxHR": hr + 15,
        "activityTrainingLoad": 90.0,
    }


def _service(as_of: date, n_days: int = 150) -> GarminCoachService:
    acts = [_raw_activity(as_of - timedelta(days=i), 10.0, 55, 145) for i in range(0, n_days, 2)]
    return GarminCoachService(_FakeGateway(_FakeClient(acts)))  # type: ignore[arg-type]


def test_service_training_load_end_to_end() -> None:
    as_of = date(2026, 12, 8)
    out = _service(as_of).get_training_load(days=28, end_date=as_of.isoformat())
    lm = out["load_model"]
    assert lm["available"] is True and lm["confidence"] == "high"
    assert lm["acwr_status"] == "optimal"
    assert out["provenance"]["source"] == "derived"
    assert out["physiology_used"]["max_hr_source"] == "garmin_hr_zones"
    assert out["garmin_activity_training_load"]["sessions_with_value"] == 14
    assert len(out["last_14_days"]) == 14 and "series" not in lm
    assert out["intensity_distribution"]["available"] is True


def test_service_running_fitness_end_to_end() -> None:
    as_of = date(2026, 12, 8)
    out = _service(as_of).get_running_fitness(end_date=as_of.isoformat())
    assert out["running_fitness"]["available"] is True
    assert out["running_fitness"]["provenance"]["source"] == "derived"
    assert out["garmin_vo2max"]["latest"] == 52.4
    assert out["garmin_vo2max"]["change_90d"] == 1.2
    assert out["garmin_vo2max"]["provenance"]["source"] == "garmin"
    assert out["heart_rate"]["lactate_threshold_hr_bpm"] == 168
    assert len(out["heart_rate"]["zones"]) == 5
