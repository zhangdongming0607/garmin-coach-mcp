"""Tests for the read-parity features vs COROS: filters, laps, custom segments, recovery time, cycle."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

from garmin_coach_mcp.domain.activity_filters import filter_activities, parse_pace_to_sec
from garmin_coach_mcp.domain.cycle import summarize_menstrual_cycle
from garmin_coach_mcp.domain.fit_analysis import SamplePoint, analyze_samples, summarize_fit_laps
from garmin_coach_mcp.domain.recovery_time import (
    estimate_recovery_time,
    hours_until_tsb,
    te_recovery_hours,
)

# ----------------------------------------------------------------- filters


def _a(**kw: Any) -> dict[str, Any]:
    base = {
        "activity_id": 1,
        "name": "跑步",
        "sport": "running",
        "is_running": True,
        "start_time_local": "2026-12-08 07:00:00",
        "distance_km": 10.0,
        "moving_seconds": 3000,
    }
    base.update(kw)
    return base


def test_parse_pace_accepts_common_formats_and_rejects_garbage() -> None:
    assert parse_pace_to_sec("5:30") == 330
    assert parse_pace_to_sec("4'45\"") == 285
    assert parse_pace_to_sec(None) is None
    with pytest.raises(ValueError):
        parse_pace_to_sec("fast")
    with pytest.raises(ValueError):
        parse_pace_to_sec("5:75")


def test_filter_activities_by_distance_pace_sport_and_keyword() -> None:
    acts = [
        _a(activity_id=1, distance_km=5.0, moving_seconds=1350),  # 4:30/km
        _a(activity_id=2, distance_km=21.1, moving_seconds=7000, name="周末长距离"),  # 5:32/km
        _a(activity_id=3, sport="trail_running", distance_km=15.0, moving_seconds=6300),  # 7:00/km
        _a(activity_id=4, sport="cycling", is_running=False, distance_km=40.0, moving_seconds=5400),
    ]
    ids = lambda xs: [x["activity_id"] for x in xs]  # noqa: E731

    assert ids(filter_activities(acts)[0]) == [1, 2, 3]
    assert ids(filter_activities(acts, sport="all")[0]) == [1, 2, 3, 4]
    assert ids(filter_activities(acts, sport="trail_running")[0]) == [3]
    assert ids(filter_activities(acts, min_distance_km=15)[0]) == [2, 3]
    assert ids(filter_activities(acts, faster_than_pace="5:00")[0]) == [1]
    assert ids(filter_activities(acts, slower_than_pace="6:00")[0]) == [3]
    assert ids(filter_activities(acts, min_minutes=100)[0]) == [2, 3]
    assert ids(filter_activities(acts, name_keyword="长距离")[0]) == [2]
    _, applied = filter_activities(acts, min_distance_km=15)
    assert applied == {"sport": "running", "min_distance_km": 15}


# ----------------------------------------------------------------- laps & segments


def test_summarize_fit_laps_doubles_single_leg_cadence() -> None:
    laps = summarize_fit_laps(
        [
            {"total_distance": 1000.0, "total_timer_time": 300.0, "avg_heart_rate": 150, "avg_running_cadence": 88,
             "avg_fractional_cadence": 0.5, "intensity": "active", "lap_trigger": "distance"},
            {"total_distance": 400.0, "total_timer_time": 120.0, "enhanced_avg_speed": 3.3333, "intensity": "rest"},
        ]
    )
    assert laps["count"] == 2
    first, second = laps["items"]
    assert first["pace"] == "5'00\"" and first["avg_cadence_spm"] == 177
    assert first["trigger"] == "distance"
    assert second["pace"] == "5'00\"" and second["intensity"] == "rest"


def _negative_split_run() -> list[SamplePoint]:
    """5 km @ 3.0 m/s, HR 140, then a 120 s traffic-light stop, then 5 km @ 3.5 m/s, HR 160."""
    t = datetime(2026, 12, 8, 7, 0, tzinfo=timezone.utc)
    pts = [SamplePoint(t, 0.0, 3.0, 140, 176.0, None, None, None)]
    dist = 0.0
    for speed, hr, meters in ((3.0, 140, 5000.0), (3.5, 160, 5000.0)):
        if speed == 3.5:
            for _ in range(120):  # stopped, HR still recorded
                t += timedelta(seconds=1)
                pts.append(SamplePoint(t, dist, 0.0, 120, None, None, None, None))
        target = dist + meters
        while dist < target - 1e-9:
            t += timedelta(seconds=1)
            dist = min(target, dist + speed)
            pts.append(SamplePoint(t, dist, speed, hr, 178.0, None, None, None))
    return pts


def test_segment_last_km_compares_against_whole_run() -> None:
    out = analyze_samples(_negative_split_run(), segment={"last_km": 2.0})
    seg = out["segment"]
    assert seg["available"] is True
    assert seg["distance_km"] == pytest.approx(2.0, abs=0.01)
    assert seg["moving_pace"] == "4'46\""  # 1000/3.5
    assert seg["avg_hr"] == 160
    assert seg["vs_whole_run"]["pace_delta_sec_per_km"] < 0  # faster than whole-run average
    assert seg["vs_whole_run"]["hr_delta_bpm"] > 0


def test_segment_distance_window_excludes_stop_from_moving_time() -> None:
    out = analyze_samples(_negative_split_run(), segment={"start_km": 4.0, "end_km": 6.0})
    seg = out["segment"]
    assert seg["distance_km"] == pytest.approx(2.0, abs=0.01)
    # 1 km @ 333 s + 1 km @ 286 s; the 120 s stop must not count as moving time.
    assert seg["moving_hms"] in {"10:19", "10:20"}
    assert seg["stopped_samples"] >= 120


def test_segment_last_minutes_and_invalid_window() -> None:
    run = _negative_split_run()
    seg = analyze_samples(run, segment={"last_minutes": 5.0})["segment"]
    assert seg["available"] is True and seg["avg_hr"] == 160
    bad = analyze_samples(run, segment={"start_km": 12.0, "end_km": 15.0})["segment"]
    assert bad["available"] is False


def test_no_segment_key_when_not_requested() -> None:
    assert "segment" not in analyze_samples(_negative_split_run())


# ----------------------------------------------------------------- recovery time


def test_te_tiers_and_tsb_projection() -> None:
    assert te_recovery_hours(1.5, None) == 0
    assert te_recovery_hours(3.2, 1.0) == 24
    assert te_recovery_hours(2.0, 4.1) == 48
    assert te_recovery_hours(5.0, None) == 72
    assert hours_until_tsb(30, 30) == 0
    h = hours_until_tsb(30, 60)  # TSB −30 → needs ATL to decay
    assert 48 < h < 168


def test_estimate_recovery_time_session_driven() -> None:
    now_utc = datetime(2026, 12, 8, 12, 0)  # 20:00 in Beijing (UTC+8)
    acts = [
        {"activity_id": 9, "start_time_local": "2026-12-08 16:20:00", "start_time_gmt": "2026-12-08 08:20:00",
         "elapsed_seconds": 3600, "aerobic_te": 4.2},
        {"activity_id": 8, "start_time_local": "2026-12-01 16:20:00", "start_time_gmt": "2026-12-01 08:20:00",
         "elapsed_seconds": 3600, "aerobic_te": 5.0},
    ]
    out = estimate_recovery_time(now_utc=now_utc, activities=acts, ctl_end_of_day=28, atl_end_of_day=31, readiness_signal="yellow")
    assert out["components"]["session"]["activity_id"] == 9
    assert out["remaining_hours"] == pytest.approx(48 - 2.67, abs=0.1)
    assert out["drivers"] == ["recent_session"]
    assert out["status"] == "recovering_long"
    # Reported in the athlete's local time (UTC+8), independent of the machine time zone.
    assert out["fully_recovered_at"] == "2026-12-10 17:20 (运动当地时间)"
    assert out["provenance"]["source"] == "derived"


def test_estimate_recovery_time_recovered_and_red_floor() -> None:
    now_utc = datetime(2026, 12, 8, 12, 0)
    old = [{"start_time_local": "2026-12-05 15:00:00", "start_time_gmt": "2026-12-05 07:00:00",
            "elapsed_seconds": 3600, "aerobic_te": 3.0}]
    ok = estimate_recovery_time(now_utc=now_utc, activities=old, ctl_end_of_day=30, atl_end_of_day=25, readiness_signal="green")
    assert ok["status"] == "recovered" and ok["remaining_hours"] == 0 and ok["fully_recovered_at"] is None
    red = estimate_recovery_time(now_utc=now_utc, activities=old, ctl_end_of_day=30, atl_end_of_day=25, readiness_signal="red")
    assert red["remaining_hours"] == 24 and red["drivers"] == ["readiness_red"]


# ----------------------------------------------------------------- athlete time zone


def test_athlete_today_respects_garmin_timezone(monkeypatch: pytest.MonkeyPatch) -> None:
    from datetime import date as _date
    from zoneinfo import ZoneInfo

    from garmin_coach_mcp import service

    monkeypatch.setenv("GARMIN_TIMEZONE", "Pacific/Kiritimati")  # UTC+14
    assert service._athlete_today() == datetime.now(ZoneInfo("Pacific/Kiritimati")).date()
    monkeypatch.delenv("GARMIN_TIMEZONE")
    monkeypatch.setenv("GARMIN_REGION", "cn")
    assert service._athlete_today() == datetime.now(ZoneInfo("Asia/Shanghai")).date()
    monkeypatch.setenv("GARMIN_REGION", "com")
    assert service._athlete_today() == _date.today()


# ----------------------------------------------------------------- menstrual cycle


def test_cycle_summary_keeps_only_recognised_fields() -> None:
    raw = {
        "cycleStartDate": "2026-11-28",
        "dayInCycle": 11,
        "currentPhase": "FOLLICULAR",
        "predictedCycleLength": 29,
        "userProfilePk": 123456,
        "nested": {"fertileWindowStart": "2026-12-09", "uuid": "x"},
    }
    out = summarize_menstrual_cycle(raw)
    assert out["available"] is True
    assert out["fields"]["currentPhase"] == "FOLLICULAR"
    assert out["fields"]["nested.fertileWindowStart"] == "2026-12-09"
    assert "userProfilePk" not in out["fields"]
    assert out["provenance"]["source"] == "garmin"
    assert summarize_menstrual_cycle(None) == {"available": False}
    assert summarize_menstrual_cycle({"userProfilePk": 1}) == {"available": False}
