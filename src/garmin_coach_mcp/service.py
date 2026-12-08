"""High-level coach use cases shared between the MCP server and CLI."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import os
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from garmin_personal_api import GarminPersonalApiError

from .domain.fit_analysis import (
    default_hr_zones,
    load_fit_bytes_from_path,
    parse_fit_stream,
    parse_garmin_hr_zones,
)
from .config import normalize_region
from .domain.activity_filters import filter_activities
from .domain.cycle import summarize_menstrual_cycle
from .domain.recovery_time import estimate_recovery_time
from .domain.formatting import safe_round
from .domain.fitness import estimate_running_fitness
from .domain.physiology import ANCHOR_SOURCE_TIER, resolve_physiology
from .domain.provenance import SOURCE_TIERS, data_sources, derived_source, garmin_source
from .domain.training_load import (
    TRIMP_PROVENANCE,
    build_daily_load_series,
    compute_load_metrics,
    intensity_distribution,
    weekly_summaries,
)
from .domain.readiness import (
    ACTIVITY_COMPUTED_FIELDS,
    evaluate_readiness,
    extract_daily_rhr_and_stress,
    extract_hrv_list,
    normalize_activity_summary,
    normalize_body_battery_list,
    normalize_hrv_day,
    normalize_sleep,
)
from .gateway import GarminPersonalGateway


def _athlete_today() -> date:
    """'Today' in the athlete's time zone, not the machine's.

    GARMIN_TIMEZONE (IANA name) wins; otherwise cn region defaults to Asia/Shanghai, and the
    international region falls back to the machine's local date.
    """
    tz_name = os.environ.get("GARMIN_TIMEZONE", "").strip()
    if not tz_name and normalize_region(os.environ.get("GARMIN_REGION")) == "cn":
        tz_name = "Asia/Shanghai"
    if tz_name:
        try:
            return datetime.now(ZoneInfo(tz_name)).date()
        except ZoneInfoNotFoundError:
            pass
    return date.today()


def _parse_iso_date(raw: str | None) -> date:
    if not raw or not raw.strip():
        return _athlete_today()
    return date.fromisoformat(raw.strip())


LOAD_HISTORY_EXTRA_DAYS = 90
ACTIVITY_PAGE_SIZE = 100
MAX_ACTIVITY_PAGES = 10


def _extract_vo2max_series(vo2_raw: Any) -> list[dict[str, Any]]:
    """Compact daily running VO2max series from Garmin maxmet payload (ascending)."""
    series: list[dict[str, Any]] = []
    if isinstance(vo2_raw, list):
        for entry in vo2_raw:
            if not isinstance(entry, dict):
                continue
            for bucket_key in ("running", "generic"):
                bucket = entry.get(bucket_key)
                if isinstance(bucket, dict):
                    val = bucket.get("vo2MaxPreciseValue") or bucket.get("vo2MaxValue")
                    if isinstance(val, (int, float)):
                        ds = bucket.get("calendarDate") or entry.get("calendarDate")
                        series.append({"date": ds, "vo2max": safe_round(val, 1)})
                        break
    series.sort(key=lambda r: str(r.get("date") or ""))
    return series


def _merge_sources(*parts: dict[str, list[str]]) -> dict[str, Any]:
    merged: dict[str, list[str]] = {t: [] for t in SOURCE_TIERS}
    for part in parts:
        for tier in SOURCE_TIERS:
            merged[tier] += part.get(tier, [])
    return data_sources(**merged)


def _activity_sources(prefix: str) -> dict[str, list[str]]:
    return {"garmin": [prefix], "computed": [f"{prefix}.{f}" for f in ACTIVITY_COMPUTED_FIELDS]}


def _physiology_sources(prefix: str, physio: dict[str, Any]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {t: [] for t in SOURCE_TIERS}
    for field, source_key in (
        ("max_hr_bpm", "max_hr_source"),
        ("resting_hr_bpm", "rest_hr_source"),
        ("sex_for_trimp", "sex_source"),
    ):
        out[ANCHOR_SOURCE_TIER.get(physio[source_key], "derived")].append(prefix + field)
    return out


FIT_SOURCES = {"computed": ["fit_stream_analysis"], "garmin": ["fit_stream_analysis.laps"]}
READINESS_SOURCES = {
    "derived": [
        "signal",
        "recovery_level",
        "readiness_score",
        "recommended_intensity_cap",
        "headline",
        "risk_flags",
        "positive_signals",
        "metrics_snapshot.training_load",
        "recovery_time",
    ],
    "garmin": [
        "metrics_snapshot.sleep",
        "metrics_snapshot.hrv_today",
        "metrics_snapshot.resting_hr_today_bpm",
        "metrics_snapshot.body_battery_peak",
        "metrics_snapshot.body_battery_latest",
    ],
    "computed": [
        "metrics_snapshot.hrv_baseline_mean_ms",
        "metrics_snapshot.resting_hr_baseline_bpm",
        "metrics_snapshot.resting_hr_delta_bpm",
        "metrics_snapshot.recent_7d_run_count",
        "metrics_snapshot.recent_7d_distance_km",
        "metrics_snapshot.recent_7d_moving_minutes",
    ],
}


class GarminCoachService:
    """Orchestrates Garmin Personal API reads with deterministic domain math."""

    def __init__(self, gateway: GarminPersonalGateway | None = None) -> None:
        self.gateway = gateway or GarminPersonalGateway()

    def auth_status(self, *, verify_remote: bool = True) -> dict[str, Any]:
        return self.gateway.auth_diagnostics(verify_remote=verify_remote)

    # ------------------------------------------------------------------ helpers

    def _fetch_activities(self, start_d: date, end_d: date) -> list[dict[str, Any]]:
        """Fetch and normalize ALL activities (every sport) in an inclusive date window."""

        def _run(client: Any) -> list[dict[str, Any]]:
            out: list[dict[str, Any]] = []
            for page in range(MAX_ACTIVITY_PAGES):
                raw = client.search_activities(
                    start=page * ACTIVITY_PAGE_SIZE,
                    limit=ACTIVITY_PAGE_SIZE,
                    start_date=start_d,
                    end_date=end_d,
                )
                items = raw if isinstance(raw, list) else []
                out.extend(normalize_activity_summary(x) for x in items if isinstance(x, dict))
                if len(items) < ACTIVITY_PAGE_SIZE:
                    break
            return out

        acts = self.gateway.call(_run)
        seen: set[Any] = set()
        unique: list[dict[str, Any]] = []
        for a in acts:
            key = a.get("activity_id") or (a.get("start_time_local"), a.get("distance_km"))
            if key in seen:
                continue
            seen.add(key)
            unique.append(a)
        return sorted(unique, key=lambda a: str(a.get("start_time_local") or ""))

    def _training_context(self, end_d: date, report_days: int) -> dict[str, Any]:
        """Shared fetch for load / fitness / readiness: activities + physiology anchors."""
        history_start = end_d - timedelta(days=report_days + LOAD_HISTORY_EXTRA_DAYS - 1)
        activities = self._fetch_activities(history_start, end_d)

        def _fetch(client: Any) -> dict[str, Any]:
            out: dict[str, Any] = {}
            for key, fn in (
                ("zones", lambda: client.get_heart_rate_zones()),
                ("profile", lambda: client.get_user_profile_settings()),
                ("daily", lambda: client.get_daily_summaries(end_d - timedelta(days=14), end_d)),
            ):
                try:
                    out[key] = fn()
                except GarminPersonalApiError as exc:
                    out[f"{key}_error"] = str(exc)
            return out

        bundle = self.gateway.call(_fetch)
        physio = resolve_physiology(
            zones_raw=bundle.get("zones"),
            profile_raw=bundle.get("profile"),
            daily_rows=extract_daily_rhr_and_stress(bundle.get("daily")),
            activities=activities,
        )
        daily = build_daily_load_series(
            activities,
            start=history_start,
            end=end_d,
            rest_hr=physio["rest_hr"],
            max_hr=physio["max_hr"],
            sex=physio["sex"],
        )
        return {"activities": activities, "physiology": physio, "daily": daily, "zones_raw": bundle.get("zones")}

    @staticmethod
    def _physiology_public(physio: dict[str, Any]) -> dict[str, Any]:
        return {
            "max_hr_bpm": int(physio["max_hr"]),
            "max_hr_source": physio["max_hr_source"],
            "resting_hr_bpm": round(physio["rest_hr"], 1),
            "resting_hr_source": physio["rest_hr_source"],
            "sex_for_trimp": physio["sex"],
            "sex_source": physio["sex_source"],
        }

    # ------------------------------------------------------------------ use cases

    def get_training_load(self, *, days: int = 42, end_date: str | None = None) -> dict[str, Any]:
        """Derived training load: CTL/ATL/TSB, ACWR, monotony, weekly volume, intensity mix."""
        days = max(7, min(days, 120))
        end_d = _parse_iso_date(end_date)
        ctx = self._training_context(end_d, days)
        daily = ctx["daily"]
        metrics = compute_load_metrics(daily, report_days=days)

        window_start = (end_d - timedelta(days=days - 1)).isoformat()
        window_acts = [a for a in ctx["activities"] if str(a.get("start_time_local") or "")[:10] >= window_start]
        garmin_sessions = sum(1 for a in window_acts if isinstance(a.get("training_load"), (int, float)))
        garmin_load_total = round(sum(float(a.get("training_load") or 0.0) for a in window_acts), 0)

        # Keep the series compact: weekly table + last 14 days of daily PMC values.
        series = metrics.pop("series", []) if metrics.get("available") else []
        intensity = intensity_distribution(window_acts, zone_floors=ctx["physiology"]["zone_floors"])
        intensity_tier = (intensity.get("provenance") or {}).get("source", "derived")
        return {
            "as_of": end_d.isoformat(),
            "window": {"start_date": window_start, "end_date": end_d.isoformat(), "days": days},
            "data_sources": _merge_sources(
                {
                    "derived": ["load_model", "last_14_days", "weekly[].trimp"],
                    "computed": [
                        "weekly",
                        "garmin_activity_training_load.sessions_with_value",
                        "garmin_activity_training_load.total_in_window",
                    ],
                    "garmin": ["garmin_activity_training_load"],
                },
                {intensity_tier: ["intensity_distribution"]},
                _physiology_sources("physiology_used.", ctx["physiology"]),
            ),
            "load_model": metrics,
            "weekly": weekly_summaries(daily, weeks=max(1, min(12, (days + 6) // 7))),
            "last_14_days": series[-14:],
            "intensity_distribution": intensity,
            "garmin_activity_training_load": {
                "sessions_with_value": garmin_sessions,
                "total_in_window": garmin_load_total if garmin_sessions else None,
                "provenance": garmin_source("activityTrainingLoad"),
                "note": "佳明单次活动自带的训练负荷（EPOC），仅做加总参考；PMC 模型统一使用 TRIMP 以保证口径一致。",
            },
            "physiology_used": self._physiology_public(ctx["physiology"]),
            "provenance": TRIMP_PROVENANCE,
        }

    def get_running_fitness(self, *, end_date: str | None = None) -> dict[str, Any]:
        """跑力 (derived VDOT), race predictions, training paces + Garmin VO2max & HR zones."""
        end_d = _parse_iso_date(end_date)
        ctx = self._training_context(end_d, 60)
        physio = ctx["physiology"]

        def _fetch_vo2(client: Any) -> Any:
            try:
                return client.get_daily_vo2_max(end_d - timedelta(days=89), end_d, sport=["running"])
            except GarminPersonalApiError:
                return None

        vo2_series = _extract_vo2max_series(self.gateway.call(_fetch_vo2))
        garmin_vo2: dict[str, Any] = {"available": False}
        if vo2_series:
            latest = vo2_series[-1]
            oldest = vo2_series[0]
            garmin_vo2 = {
                "available": True,
                "latest": latest["vo2max"],
                "latest_date": latest.get("date"),
                "change_90d": safe_round((latest["vo2max"] or 0) - (oldest["vo2max"] or 0), 1),
                "provenance": garmin_source("maxmet vo2MaxPreciseValue"),
            }

        fitness = estimate_running_fitness(ctx["activities"], max_hr=physio["max_hr"], as_of=end_d)
        zones_tier = ANCHOR_SOURCE_TIER[physio["zones_source"]]
        return {
            "as_of": end_d.isoformat(),
            "data_sources": _merge_sources(
                {
                    "derived": ["running_fitness"],
                    "garmin": ["garmin_vo2max", "heart_rate.lactate_threshold_hr_bpm", "heart_rate.zone_method"],
                    "computed": ["garmin_vo2max.change_90d"],
                },
                {zones_tier: ["heart_rate.zones"]},
                _physiology_sources("heart_rate.", physio),
            ),
            "running_fitness": fitness,
            "garmin_vo2max": garmin_vo2,
            "heart_rate": {
                **self._physiology_public(physio),
                "lactate_threshold_hr_bpm": physio.get("lactate_threshold_hr"),
                "zone_method": physio.get("zone_method"),
                "zones": [
                    {"zone": z.zone, "name": z.name, "low_bpm": z.low_bpm, "high_bpm": z.high_bpm if z.zone < 5 else None}
                    for z in physio["zones"]
                ],
                "provenance": (
                    garmin_source("heartRateZones/v2")
                    if zones_tier == "garmin"
                    else derived_source("未读到佳明心率区间设置，按最大心率百分比划分", doc_anchor="fit-analysis")
                ),
            },
            "region": self.gateway.config.region,
        }

    def list_recent_runs(
        self,
        *,
        days: int = 14,
        limit: int = 10,
        include_all_sports: bool = False,
        end_date: date | None = None,
        sport: str | None = None,
        min_distance_km: float | None = None,
        max_distance_km: float | None = None,
        min_minutes: float | None = None,
        max_minutes: float | None = None,
        faster_than_pace: str | None = None,
        slower_than_pace: str | None = None,
        name_keyword: str | None = None,
    ) -> dict[str, Any]:
        days = max(1, min(days, 365))
        limit = max(1, min(limit, 50))
        end_d = end_date or _athlete_today()
        start_d = end_d - timedelta(days=days - 1)

        all_acts = self._fetch_activities(start_d, end_d)
        matches, applied = filter_activities(
            all_acts,
            sport=sport or ("all" if include_all_sports else "running"),
            min_distance_km=min_distance_km,
            max_distance_km=max_distance_km,
            min_minutes=min_minutes,
            max_minutes=max_minutes,
            faster_than_pace=faster_than_pace,
            slower_than_pace=slower_than_pace,
            name_keyword=name_keyword,
        )
        matches.sort(key=lambda a: str(a.get("start_time_local") or ""), reverse=True)
        selected = [{k: v for k, v in a.items() if k != "hr_time_in_zone_s"} for a in matches[:limit]]

        total_km = round(sum(float(x.get("distance_km") or 0.0) for x in matches), 2)
        total_min = int(round(sum(float(x.get("moving_seconds") or 0) for x in matches) / 60.0))

        return {
            "window": {"start_date": start_d.isoformat(), "end_date": end_d.isoformat(), "days": days},
            "filters": applied,
            "data_sources": _merge_sources(
                {"computed": ["total_distance_km", "total_moving_minutes"]},
                _activity_sources("activities[]"),
            ),
            "matched_count": len(matches),
            "count": len(selected),
            "total_distance_km": total_km,
            "total_moving_minutes": total_min,
            "activities": selected,
        }

    def analyze_run(
        self,
        *,
        activity_id: int | None = None,
        segment: dict[str, float | None] | None = None,
    ) -> dict[str, Any]:
        target_id = activity_id
        if target_id is None:
            recent = self.list_recent_runs(days=60, limit=1, include_all_sports=False)
            acts = recent.get("activities") or []
            if not acts:
                return {
                    "found": False,
                    "message": "过去 60 天内未找到跑步记录，可指定具体的 activity_id 再试。",
                }
            target_id = int(acts[0]["activity_id"])

        def _fetch_bundle(client: Any) -> tuple[Any, Any, bytes | None, str | None]:
            detail = client.get_activity(target_id)
            try:
                zones_raw = client.get_heart_rate_zones()
            except GarminPersonalApiError:
                zones_raw = None
            fit_zip: bytes | None = None
            fit_err: str | None = None
            try:
                fit_zip = client.download_activity(target_id)
            except GarminPersonalApiError as exc:
                fit_err = str(exc)
            return detail, zones_raw, fit_zip, fit_err

        detail, zones_raw, fit_zip, fit_err = self.gateway.call(_fetch_bundle)
        summary = normalize_activity_summary(detail if isinstance(detail, dict) else {"activityId": target_id})

        fallback_max_hr = int(summary["max_hr"]) if summary.get("max_hr") else None
        zones = parse_garmin_hr_zones(zones_raw, fallback_max_hr=fallback_max_hr)

        result: dict[str, Any] = {
            "found": True,
            "data_sources": _merge_sources(_activity_sources("summary"), FIT_SOURCES),
            "summary": summary,
        }
        if fit_zip:
            result["fit_stream_analysis"] = parse_fit_stream(fit_zip, hr_zones=zones, segment=segment)
        else:
            result["fit_stream_analysis"] = None
            result["fit_download_warning"] = fit_err or "未能下载原始 .fit 文件，仅返回活动摘要。"
        return result

    def check_running_readiness(
        self,
        *,
        target_date: str | None = None,
        baseline_days: int = 14,
    ) -> dict[str, Any]:
        baseline_days = max(7, min(baseline_days, 28))
        end_d = _parse_iso_date(target_date)
        start_d = end_d - timedelta(days=baseline_days)
        run_start_d = end_d - timedelta(days=6)

        def _fetch_all(client: Any) -> dict[str, Any]:
            out: dict[str, Any] = {}
            for key, fn in (
                ("sleep", lambda: client.get_daily_sleep(end_d)),
                ("hrv_today", lambda: client.get_daily_hrv(end_d)),
                ("hrv_range", lambda: client.get_daily_hrv_summaries(start_d, end_d)),
                ("daily_summaries", lambda: client.get_daily_summaries(start_d, end_d)),
                ("body_battery", lambda: client.get_daily_body_battery(end_d - timedelta(days=1), end_d)),
                (
                    "recent_activities",
                    lambda: client.search_activities(
                        start=0,
                        limit=30,
                        start_date=run_start_d,
                        end_date=end_d,
                    ),
                ),
            ):
                try:
                    out[key] = fn()
                except GarminPersonalApiError as exc:
                    out[f"{key}_error"] = str(exc)
            return out

        bundle = self.gateway.call(_fetch_all)
        try:
            load_ctx = self._training_context(end_d, 28)
            load_metrics = compute_load_metrics(load_ctx["daily"], report_days=1)
            load_metrics.pop("series", None)
        except GarminPersonalApiError:
            load_metrics = None
        sleep = normalize_sleep(bundle.get("sleep"))
        today_hrv = normalize_hrv_day(bundle.get("hrv_today"))
        hrv_history = extract_hrv_list(bundle.get("hrv_range"))
        daily_history = extract_daily_rhr_and_stress(bundle.get("daily_summaries"))
        bb_list = normalize_body_battery_list(bundle.get("body_battery"))
        bb_today = next((b for b in reversed(bb_list) if str(b.get("date")) == end_d.isoformat()), None)

        raw_acts = bundle.get("recent_activities")
        acts_list = raw_acts if isinstance(raw_acts, list) else []
        runs_7d = [
            n
            for x in acts_list
            if isinstance(x, dict) and (n := normalize_activity_summary(x)).get("is_running")
        ]

        verdict = evaluate_readiness(
            target_date=end_d.isoformat(),
            sleep=sleep,
            today_hrv=today_hrv,
            hrv_history=hrv_history,
            daily_history=daily_history,
            body_battery_today=bb_today,
            recent_runs_7d=runs_7d,
            training_load=load_metrics,
        )
        if end_d == _athlete_today():
            verdict["recovery_time"] = estimate_recovery_time(
                now_utc=datetime.now(timezone.utc).replace(tzinfo=None),
                activities=load_ctx["activities"] if load_metrics is not None else runs_7d,
                ctl_end_of_day=(load_metrics or {}).get("fitness_ctl"),
                atl_end_of_day=(load_metrics or {}).get("fatigue_atl"),
                readiness_signal=verdict.get("signal"),
            )
        verdict["data_sources"] = _merge_sources(READINESS_SOURCES)
        return verdict

    def get_recovery_trends(
        self,
        *,
        days: int = 14,
        end_date: str | None = None,
    ) -> dict[str, Any]:
        days = max(3, min(days, 90))
        end_d = _parse_iso_date(end_date)
        start_d = end_d - timedelta(days=days - 1)

        daily_rows = self.gateway.fetch_chunked_list(
            start_d,
            end_d,
            lambda c, s, e: c.get_daily_summaries(s, e),
            extract_daily_rhr_and_stress,
        )
        hrv_rows = self.gateway.fetch_chunked_list(
            start_d,
            end_d,
            lambda c, s, e: c.get_daily_hrv_summaries(s, e),
            extract_hrv_list,
        )
        sleep_rows = self.gateway.fetch_chunked_list(
            start_d,
            end_d,
            lambda c, s, e: c.get_daily_sleep_summaries(s, e),
            lambda raw: [
                n
                for x in (raw if isinstance(raw, list) else (raw.get("data", []) if isinstance(raw, dict) else []))
                if (n := normalize_sleep(x)) is not None
            ],
        )
        runs = [a for a in self._fetch_activities(start_d, end_d) if a.get("is_running")]

        def _fetch_cycle(client: Any) -> Any:
            try:
                return client.get_menstrual_cycle_summary(end_d)
            except GarminPersonalApiError:
                return None

        cycle = summarize_menstrual_cycle(self.gateway.call(_fetch_cycle))

        by_date: dict[str, dict[str, Any]] = {}
        cursor = start_d
        while cursor <= end_d:
            ds = cursor.isoformat()
            by_date[ds] = {"date": ds, "run_km": 0.0}
            cursor += timedelta(days=1)

        for r in daily_rows:
            ds = str(r.get("date") or "")
            if ds in by_date:
                by_date[ds].update(
                    {
                        "resting_hr_bpm": r.get("resting_hr_bpm"),
                        "avg_stress": r.get("avg_stress"),
                        "body_battery_high": r.get("body_battery_high"),
                        "body_battery_low": r.get("body_battery_low"),
                        "steps": r.get("steps"),
                    }
                )
        for h in hrv_rows:
            ds = str(h.get("date") or "")
            if ds in by_date:
                by_date[ds]["hrv_night_ms"] = h.get("last_night_avg_ms")
                by_date[ds]["hrv_status"] = h.get("status")
        for s in sleep_rows:
            ds = str(s.get("date") or "")
            if ds in by_date:
                by_date[ds]["sleep_hours"] = s.get("sleep_hours")
                by_date[ds]["sleep_score"] = s.get("sleep_score")
        for act in runs:
            ds = str(act.get("start_time_local") or "")[:10]
            if ds in by_date:
                by_date[ds]["run_km"] = round(
                    float(by_date[ds].get("run_km") or 0.0) + float(act.get("distance_km") or 0.0),
                    2,
                )

        out: dict[str, Any] = {
            "window": {"start_date": start_d.isoformat(), "end_date": end_d.isoformat(), "days": days},
            "data_sources": _merge_sources(
                {
                    "garmin": ["daily[]", "menstrual_cycle"],
                    "computed": ["total_run_km", "run_sessions", "daily[].run_km"],
                }
            ),
            "total_run_km": round(sum(float(a.get("distance_km") or 0.0) for a in runs), 2),
            "run_sessions": len(runs),
            "daily": list(by_date.values()),
        }
        if cycle.get("available"):
            out["menstrual_cycle"] = cycle
        return out

    def analyze_local_fit(
        self,
        file_path: str,
        *,
        max_hr: int | None = None,
        segment: dict[str, float | None] | None = None,
    ) -> dict[str, Any]:
        fit_bytes = load_fit_bytes_from_path(file_path)
        zones = default_hr_zones(max_hr) if (max_hr and max_hr >= 120) else None
        return {
            "file_path": file_path,
            "data_sources": _merge_sources(FIT_SOURCES),
            "fit_stream_analysis": parse_fit_stream(fit_bytes, hr_zones=zones, segment=segment),
        }
