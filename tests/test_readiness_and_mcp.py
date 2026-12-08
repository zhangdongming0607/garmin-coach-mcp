"""Tests for deterministic running readiness rules and MCP server tool registration."""

from __future__ import annotations

import asyncio

from garmin_coach_mcp.domain.readiness import evaluate_readiness, normalize_activity_summary
from garmin_coach_mcp.server import garmin_auth_status, mcp


def test_evaluate_readiness_green_when_well_recovered() -> None:
    verdict = evaluate_readiness(
        target_date="2026-12-08",
        sleep={"sleep_hours": 7.8, "sleep_score": 85, "deep_pct": 19.0, "rem_pct": 22.0},
        today_hrv={"date": "2026-12-08", "last_night_avg_ms": 58, "baseline_low_ms": 50, "status": "BALANCED"},
        hrv_history=[
            {"date": "2026-12-05", "last_night_avg_ms": 55},
            {"date": "2026-12-06", "last_night_avg_ms": 57},
            {"date": "2026-12-07", "last_night_avg_ms": 56},
        ],
        daily_history=[
            {"date": "2026-12-05", "resting_hr_bpm": 50},
            {"date": "2026-12-06", "resting_hr_bpm": 51},
            {"date": "2026-12-07", "resting_hr_bpm": 50},
            {"date": "2026-12-08", "resting_hr_bpm": 50, "body_battery_high": 88, "body_battery_latest": 65},
        ],
        body_battery_today={"date": "2026-12-08", "peak": 88, "latest": 65},
        recent_runs_7d=[{"distance_km": 6.0, "moving_seconds": 2100, "aerobic_te": 2.8, "start_time_local": "2026-12-06 18:00:00"}],
    )
    assert verdict["signal"] == "green"
    assert verdict["recommended_intensity_cap"] == "quality_ok"
    assert verdict["readiness_score"] >= 85
    assert verdict["risk_flags"] == []


def test_evaluate_readiness_red_when_poor_sleep_low_hrv_and_elevated_rhr() -> None:
    verdict = evaluate_readiness(
        target_date="2026-12-08",
        sleep={"sleep_hours": 4.9, "sleep_score": 46},
        today_hrv={"date": "2026-12-08", "last_night_avg_ms": 36, "baseline_low_ms": 48, "status": "LOW"},
        hrv_history=[
            {"date": "2026-12-05", "last_night_avg_ms": 52},
            {"date": "2026-12-06", "last_night_avg_ms": 51},
            {"date": "2026-12-07", "last_night_avg_ms": 50},
        ],
        daily_history=[
            {"date": "2026-12-05", "resting_hr_bpm": 49},
            {"date": "2026-12-06", "resting_hr_bpm": 50},
            {"date": "2026-12-07", "resting_hr_bpm": 49},
            {"date": "2026-12-08", "resting_hr_bpm": 57, "body_battery_high": 40, "body_battery_latest": 20},
        ],
        body_battery_today={"date": "2026-12-08", "peak": 40, "latest": 20},
        recent_runs_7d=[],
    )
    assert verdict["signal"] == "red"
    assert verdict["recommended_intensity_cap"] == "rest_or_walk"
    assert len(verdict["risk_flags"]) >= 3


def test_normalize_activity_summary_computes_pace_and_pause() -> None:
    raw = {
        "activityId": 998877,
        "activityName": "北京市 跑步",
        "activityType": {"typeKey": "running"},
        "startTimeLocal": "2026-12-08 18:10:00",
        "distance": 10000.0,
        "movingDuration": 3300.0,
        "elapsedDuration": 6900.0,
        "averageHR": 152.0,
        "maxHR": 171.0,
        "averageRunningCadenceInStepsPerMinute": 175.4,
        "aerobicTrainingEffect": 3.9,
    }
    norm = normalize_activity_summary(raw)
    assert norm["is_running"] is True
    assert norm["distance_km"] == 10.0
    assert norm["moving_pace"] == "5'30\""
    assert norm["elapsed_pace"] == "11'30\""
    assert norm["paused_seconds"] == 3600


def test_mcp_exposes_exact_8_focused_tools() -> None:
    tools = asyncio.run(mcp.list_tools())
    names = {t.name for t in tools}
    assert names == {
        "garmin_auth_status",
        "list_recent_runs",
        "analyze_run",
        "check_running_readiness",
        "get_recovery_trends",
        "get_training_load",
        "get_running_fitness",
        "analyze_fit_file",
    }

    status = garmin_auth_status(verify_remote=False)
    assert status["region"] in {"cn", "com"}
    assert "key_portal_url" in status
