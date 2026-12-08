"""High-level coach use cases shared between the MCP server and CLI."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from garmin_personal_api import GarminPersonalApiError

from .domain.fit_analysis import (
    default_hr_zones,
    load_fit_bytes_from_path,
    parse_fit_stream,
    parse_garmin_hr_zones,
)
from .domain.formatting import safe_round
from .domain.readiness import (
    evaluate_readiness,
    extract_daily_rhr_and_stress,
    extract_hrv_list,
    normalize_activity_summary,
    normalize_body_battery_list,
    normalize_hrv_day,
    normalize_sleep,
)
from .gateway import GarminPersonalGateway


def _parse_iso_date(raw: str | None) -> date:
    if not raw or not raw.strip():
        return date.today()
    return date.fromisoformat(raw.strip())


class GarminCoachService:
    """Orchestrates Garmin Personal API reads with deterministic domain math."""

    def __init__(self, gateway: GarminPersonalGateway | None = None) -> None:
        self.gateway = gateway or GarminPersonalGateway()

    def auth_status(self, *, verify_remote: bool = True) -> dict[str, Any]:
        return self.gateway.auth_diagnostics(verify_remote=verify_remote)

    def list_recent_runs(
        self,
        *,
        days: int = 14,
        limit: int = 10,
        include_all_sports: bool = False,
        end_date: date | None = None,
    ) -> dict[str, Any]:
        days = max(1, min(days, 180))
        limit = max(1, min(limit, 50))
        end_d = end_date or date.today()
        start_d = end_d - timedelta(days=days - 1)

        # Fetch slightly larger page when filtering to running so multi-sport accounts don't miss runs.
        fetch_limit = limit if include_all_sports else min(100, max(30, limit * 3))
        raw_list = self.gateway.call(
            lambda c: c.search_activities(
                start=0,
                limit=fetch_limit,
                start_date=start_d,
                end_date=end_d,
            )
        )
        items = raw_list if isinstance(raw_list, list) else []
        normalized = [normalize_activity_summary(x) for x in items if isinstance(x, dict)]
        if not include_all_sports:
            normalized = [x for x in normalized if x.get("is_running")]
        selected = normalized[:limit]

        total_km = round(sum(float(x.get("distance_km") or 0.0) for x in selected), 2)
        total_min = int(round(sum(float(x.get("moving_seconds") or 0) for x in selected) / 60.0))

        return {
            "window": {"start_date": start_d.isoformat(), "end_date": end_d.isoformat(), "days": days},
            "count": len(selected),
            "total_distance_km": total_km,
            "total_moving_minutes": total_min,
            "activities": selected,
        }

    def analyze_run(self, *, activity_id: int | None = None) -> dict[str, Any]:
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
            "summary": summary,
        }
        if fit_zip:
            result["fit_stream_analysis"] = parse_fit_stream(fit_zip, hr_zones=zones)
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

        return evaluate_readiness(
            target_date=end_d.isoformat(),
            sleep=sleep,
            today_hrv=today_hrv,
            hrv_history=hrv_history,
            daily_history=daily_history,
            body_battery_today=bb_today,
            recent_runs_7d=runs_7d,
        )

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
        runs_summary = self.list_recent_runs(days=days, limit=50, include_all_sports=False, end_date=end_d)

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
        for act in runs_summary.get("activities") or []:
            ds = str(act.get("start_time_local") or "")[:10]
            if ds in by_date:
                by_date[ds]["run_km"] = round(
                    float(by_date[ds].get("run_km") or 0.0) + float(act.get("distance_km") or 0.0),
                    2,
                )

        return {
            "window": {"start_date": start_d.isoformat(), "end_date": end_d.isoformat(), "days": days},
            "total_run_km": runs_summary["total_distance_km"],
            "run_sessions": runs_summary["count"],
            "daily": list(by_date.values()),
        }

    def get_runner_profile(self) -> dict[str, Any]:
        today = date.today()
        start_d = today - timedelta(days=27)

        def _fetch(client: Any) -> tuple[Any, Any, Any]:
            profile = client.get_user_profile_settings()
            try:
                zones = client.get_heart_rate_zones()
            except GarminPersonalApiError:
                zones = None
            try:
                vo2 = client.get_daily_vo2_max(start_d, today, sport="running")
            except GarminPersonalApiError:
                vo2 = None
            return profile, zones, vo2

        profile_raw, zones_raw, vo2_raw = self.gateway.call(_fetch)
        parsed_zones = parse_garmin_hr_zones(zones_raw)

        latest_vo2: float | None = None
        if isinstance(vo2_raw, list):
            for entry in reversed(vo2_raw):
                if not isinstance(entry, dict):
                    continue
                for bucket_key in ("running", "generic"):
                    bucket = entry.get(bucket_key)
                    if isinstance(bucket, dict):
                        val = bucket.get("vo2MaxPreciseValue") or bucket.get("vo2MaxValue")
                        if isinstance(val, (int, float)):
                            latest_vo2 = safe_round(val, 1)
                            break
                if latest_vo2 is not None:
                    break

        raw_zone_entry: dict[str, Any] = {}
        if isinstance(zones_raw, list):
            raw_zone_entry = next(
                (x for x in zones_raw if isinstance(x, dict) and str(x.get("sport") or "").upper() == "RUNNING"),
                zones_raw[0] if zones_raw and isinstance(zones_raw[0], dict) else {},
            )
        elif isinstance(zones_raw, dict):
            raw_zone_entry = zones_raw

        return {
            "region": self.gateway.config.region,
            "measurement_system": profile_raw.get("measurementSystem") if isinstance(profile_raw, dict) else None,
            "latest_running_vo2max": latest_vo2,
            "max_hr_bpm": raw_zone_entry.get("maxHeartRateUsed"),
            "lactate_threshold_hr_bpm": raw_zone_entry.get("lactateThresholdHeartRateUsed"),
            "resting_hr_configured_bpm": raw_zone_entry.get("restingHeartRateUsed"),
            "hr_zone_method": raw_zone_entry.get("trainingMethod"),
            "hr_zones": [
                {
                    "zone": z.zone,
                    "name": z.name,
                    "low_bpm": z.low_bpm,
                    "high_bpm": z.high_bpm if z.zone < 5 else None,
                }
                for z in parsed_zones
            ],
        }

    def analyze_local_fit(
        self,
        file_path: str,
        *,
        max_hr: int | None = None,
    ) -> dict[str, Any]:
        fit_bytes = load_fit_bytes_from_path(file_path)
        zones = default_hr_zones(max_hr) if (max_hr and max_hr >= 120) else None
        return {
            "file_path": file_path,
            "fit_stream_analysis": parse_fit_stream(fit_bytes, hr_zones=zones),
        }
