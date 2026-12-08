"""Every tool response must label every field as garmin / computed / derived (no unlabelled data)."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any

import pytest

from garmin_coach_mcp import service as service_mod
from garmin_coach_mcp.domain.fit_analysis import SamplePoint, analyze_samples
from garmin_coach_mcp.domain.provenance import DATA_SOURCES_RULE, SOURCE_TIERS, source_of
from garmin_coach_mcp.service import GarminCoachService

META_KEYS = {
    "as_of",
    "window",
    "region",
    "found",
    "filters",
    "count",
    "matched_count",
    "data_sources",
    "file_path",
    "fit_download_warning",
    "date",
    "coach_prompt_note",
    "provenance",
}


def _uncovered(obj: dict[str, Any], sources: dict[str, Any], path: str = "") -> list[str]:
    missing: list[str] = []
    for key, val in obj.items():
        if key in META_KEYS or key.endswith("_source"):
            continue
        p = f"{path}.{key}" if path else key
        if source_of(p, sources):
            continue
        if isinstance(val, dict):
            missing += _uncovered(val, sources, p)
        elif isinstance(val, list) and val and isinstance(val[0], dict):
            missing += _uncovered(val[0], sources, p + "[]")
        else:
            missing.append(p)
    return missing


def _exists(obj: Any, path: str) -> bool:
    cur = obj
    for part in path.split("."):
        is_list = part.endswith("[]")
        key = part[:-2] if is_list else part
        if not isinstance(cur, dict) or key not in cur:
            return False
        cur = cur[key]
        if is_list:
            if not isinstance(cur, list) or not cur:
                return False
            cur = cur[0]
    return True


def _assert_fully_labelled(out: dict[str, Any]) -> None:
    sources = out["data_sources"]
    assert sources["rule"] == DATA_SOURCES_RULE
    declared = [p for t in SOURCE_TIERS for p in sources[t]]
    assert len(declared) == len(set(declared)), "同一路径不能同时属于两种来源"
    assert not [p for p in declared if not _exists(out, p)], "声明了不存在的字段路径"
    assert _uncovered(out, sources) == []


# ----------------------------------------------------------------- fake Garmin


def _raw_activity(start_local: datetime, km: float, minutes: float, hr: float, *, zones: bool) -> dict[str, Any]:
    raw: dict[str, Any] = {
        "activityId": int(start_local.strftime("%Y%m%d")),
        "activityName": "跑步",
        "activityType": {"typeKey": "running"},
        "startTimeLocal": start_local.strftime("%Y-%m-%d %H:%M:%S"),
        "startTimeGMT": (start_local - timedelta(hours=8)).strftime("%Y-%m-%d %H:%M:%S"),
        "distance": km * 1000,
        "movingDuration": minutes * 60,
        "elapsedDuration": minutes * 60 + 120,
        "averageHR": hr,
        "maxHR": hr + 15,
        "averageRunningCadenceInStepsPerMinute": 88,
        "elevationGain": 30,
        "aerobicTrainingEffect": 3.4,
        "anaerobicTrainingEffect": 1.2,
        "activityTrainingLoad": 90.0,
        "vO2MaxValue": 51,
    }
    if zones:
        raw.update({f"hrTimeInZone_{i}": s for i, s in enumerate([300, 2000, 600, 300, 100], start=1)})
    return raw


class _FakeClient:
    def __init__(self, as_of: date) -> None:
        self.as_of = as_of
        self.acts = [
            _raw_activity(datetime.combine(as_of - timedelta(days=i), datetime.min.time()) + timedelta(hours=7), 10.0, 55, 150, zones=i % 4 == 0)
            for i in range(0, 150, 2)
        ]

    def search_activities(self, *, start: int, limit: int, start_date: date, end_date: date) -> list[dict[str, Any]]:
        rows = [a for a in self.acts if start_date.isoformat() <= a["startTimeLocal"][:10] <= end_date.isoformat()]
        return rows[start : start + limit]

    def get_activity(self, activity_id: int) -> dict[str, Any]:
        return next(a for a in self.acts if a["activityId"] == activity_id)

    def download_activity(self, activity_id: int) -> bytes:
        return b"fake-fit"

    def get_heart_rate_zones(self) -> list[dict[str, Any]]:
        floors = {f"zone{i}Floor": v for i, v in enumerate([95, 114, 133, 152, 171], start=1)}
        return [{"sport": "RUNNING", **floors, "maxHeartRateUsed": 190, "lactateThresholdHeartRateUsed": 168, "trainingMethod": "HR_RESERVE"}]

    def get_user_profile_settings(self) -> dict[str, Any]:
        return {"userData": {"gender": "MALE"}}

    def get_daily_summaries(self, start: date, end: date) -> dict[str, Any]:
        days = (end - start).days + 1
        return {
            "data": [
                {
                    "calendarDate": (start + timedelta(days=i)).isoformat(),
                    "heartRate": {"restingValue": 50 + i % 3, "minValue": 45, "maxValue": 170},
                    "stress": {"avgLevel": 28},
                    "bodyBattery": {"maxValue": 80, "minValue": 20, "latestValue": 60},
                    "movement": {"steps": {"value": 9000}},
                }
                for i in range(days)
            ]
        }

    def get_daily_vo2_max(self, start: date, end: date, *, sport: list[str]) -> list[dict[str, Any]]:
        return [
            {"running": {"calendarDate": (end - timedelta(days=80)).isoformat(), "vo2MaxPreciseValue": 51.2}},
            {"running": {"calendarDate": end.isoformat(), "vo2MaxPreciseValue": 52.4}},
        ]

    def _sleep(self, d: date) -> dict[str, Any]:
        return {
            "dailySleepDTO": {
                "calendarDate": d.isoformat(),
                "sleepTimeSeconds": 7.5 * 3600,
                "deepSleepSeconds": 5000,
                "remSleepSeconds": 6000,
                "lightSleepSeconds": 15000,
                "awakeSleepSeconds": 600,
                "sleepScores": {"overall": {"value": 82, "qualifierKey": "GOOD"}},
            }
        }

    def get_daily_sleep(self, d: date) -> dict[str, Any]:
        return self._sleep(d)

    def get_daily_sleep_summaries(self, start: date, end: date) -> list[dict[str, Any]]:
        return [self._sleep(start + timedelta(days=i)) for i in range((end - start).days + 1)]

    def _hrv(self, d: date) -> dict[str, Any]:
        return {
            "calendarDate": d.isoformat(),
            "lastNightAvg": 55,
            "lastNight5MinHigh": 70,
            "weeklyAvg": 54,
            "baseline": {"balancedLow": 48, "balancedUpper": 62},
            "status": "BALANCED",
        }

    def get_daily_hrv(self, d: date) -> dict[str, Any]:
        return {"hrvSummary": self._hrv(d)}

    def get_daily_hrv_summaries(self, start: date, end: date) -> dict[str, Any]:
        return {"hrvSummaries": [self._hrv(start + timedelta(days=i)) for i in range((end - start).days + 1)]}

    def get_daily_body_battery(self, start: date, end: date) -> list[dict[str, Any]]:
        return [{"date": end.isoformat(), "charged": 60, "drained": 40, "bodyBatteryValuesArray": [[0, 30], [1, 85], [2, 70]]}]

    def get_menstrual_cycle_summary(self, d: date) -> dict[str, Any]:
        return {"currentPhase": "FOLLICULAR", "dayInCycle": 8, "cycleLength": 28}


class _FakeGateway:
    def __init__(self, client: _FakeClient) -> None:
        self._client = client
        self.config = SimpleNamespace(region="cn")

    def call(self, fn: Any) -> Any:
        return fn(self._client)

    def fetch_chunked_list(self, start: date, end: date, fn: Any, extractor: Any) -> list[dict[str, Any]]:
        return extractor(fn(self._client, start, end))


def _fake_fit_analysis(payload: bytes, **_: Any) -> dict[str, Any]:
    t0 = datetime(2026, 12, 8, 7, 0, tzinfo=timezone.utc)
    samples = [SamplePoint(t0 + timedelta(seconds=i), i * 3.0, 3.0, 150 + i // 120, 170.0, 1.1, 8.5, 240.0) for i in range(1201)]
    out = analyze_samples(samples, segment={"last_km": 1.0})
    out["laps"] = {"count": 1, "truncated": False, "items": [{"lap": 1, "distance_km": 3.6}], "note": "lap"}
    return out


@pytest.fixture()
def svc(monkeypatch: pytest.MonkeyPatch) -> GarminCoachService:
    monkeypatch.setattr(service_mod, "parse_fit_stream", _fake_fit_analysis)
    return GarminCoachService(_FakeGateway(_FakeClient(service_mod._athlete_today())))  # type: ignore[arg-type]


# ----------------------------------------------------------------- tests


def test_list_recent_runs_is_fully_labelled(svc: GarminCoachService) -> None:
    out = svc.list_recent_runs(days=14)
    _assert_fully_labelled(out)
    assert source_of("activities[].avg_hr", out["data_sources"]) == "garmin"
    assert source_of("activities[].paused_seconds", out["data_sources"]) == "computed"


def test_analyze_run_is_fully_labelled(svc: GarminCoachService) -> None:
    out = svc.analyze_run()
    _assert_fully_labelled(out)
    src = out["data_sources"]
    assert source_of("fit_stream_analysis.aerobic_decoupling.decoupling_pct", src) == "computed"
    assert source_of("fit_stream_analysis.laps.items[].distance_km", src) == "garmin"
    assert source_of("summary.aerobic_te", src) == "garmin"


def test_readiness_is_fully_labelled(svc: GarminCoachService) -> None:
    out = svc.check_running_readiness()
    assert "recovery_time" in out
    _assert_fully_labelled(out)
    src = out["data_sources"]
    assert source_of("readiness_score", src) == "derived"
    assert source_of("metrics_snapshot.sleep.sleep_score", src) == "garmin"
    assert source_of("metrics_snapshot.resting_hr_baseline_bpm", src) == "computed"
    assert source_of("recovery_time.remaining_hours", src) == "derived"


def test_recovery_trends_is_fully_labelled(svc: GarminCoachService) -> None:
    out = svc.get_recovery_trends(days=14)
    assert "menstrual_cycle" in out
    _assert_fully_labelled(out)
    assert source_of("daily[].hrv_night_ms", out["data_sources"]) == "garmin"
    assert source_of("daily[].run_km", out["data_sources"]) == "computed"


def test_training_load_is_fully_labelled(svc: GarminCoachService) -> None:
    out = svc.get_training_load(days=28)
    _assert_fully_labelled(out)
    src = out["data_sources"]
    assert source_of("load_model.acwr", src) == "derived"
    assert source_of("weekly[].run_km", src) == "computed"
    assert source_of("weekly[].trimp", src) == "derived"
    assert source_of("physiology_used.max_hr_bpm", src) == "garmin"
    assert source_of("physiology_used.resting_hr_bpm", src) == "computed"


def test_running_fitness_is_fully_labelled(svc: GarminCoachService) -> None:
    out = svc.get_running_fitness()
    _assert_fully_labelled(out)
    src = out["data_sources"]
    assert source_of("running_fitness.vdot", src) == "derived"
    assert source_of("garmin_vo2max.latest", src) == "garmin"
    assert source_of("garmin_vo2max.change_90d", src) == "computed"
    assert source_of("heart_rate.zones", src) == "garmin"


def test_analyze_local_fit_is_fully_labelled(svc: GarminCoachService, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(service_mod, "load_fit_bytes_from_path", lambda _path: b"fake-fit")
    out = svc.analyze_local_fit("activity.fit", max_hr=190)
    _assert_fully_labelled(out)


def test_agent_is_told_about_data_sources_in_every_data_tool() -> None:
    import asyncio

    from garmin_coach_mcp.server import COACH_INSTRUCTIONS, SOURCES_NOTE, mcp

    assert "data_sources" in COACH_INSTRUCTIONS
    tools = {t.name: t for t in asyncio.run(mcp.list_tools())}
    data_tools = set(tools) - {"garmin_auth_status"}
    assert len(data_tools) == 7
    assert all(SOURCES_NOTE in (tools[n].description or "") for n in data_tools)


def test_source_of_prefers_most_specific_path() -> None:
    src = {"garmin": ["a[]"], "computed": ["a[].x"], "derived": []}
    assert source_of("a[].y", src) == "garmin"
    assert source_of("a[].x", src) == "computed"
    assert source_of("a[].x.z", src) == "computed"
    assert source_of("b", src) is None
