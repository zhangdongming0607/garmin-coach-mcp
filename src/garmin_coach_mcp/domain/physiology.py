"""Resolve the athlete's physiological anchors (max HR, resting HR, sex, zones) from Garmin data."""

from __future__ import annotations

import statistics
from typing import Any

from .fit_analysis import parse_garmin_hr_zones

DEFAULT_MAX_HR = 190
DEFAULT_REST_HR = 55
MIN_PLAUSIBLE_MAX_HR = 120
MIN_PLAUSIBLE_REST_HR = 25
REST_HR_WINDOW_DAYS = 14
MIN_REST_HR_SAMPLES = 3


def _running_zone_entry(zones_raw: Any) -> dict[str, Any]:
    if isinstance(zones_raw, list):
        dicts = [x for x in zones_raw if isinstance(x, dict)]
        for d in dicts:
            if str(d.get("sport") or "").upper() == "RUNNING":
                return d
        return dicts[0] if dicts else {}
    return zones_raw if isinstance(zones_raw, dict) else {}


def _extract_sex(profile_raw: Any) -> tuple[str, str]:
    if isinstance(profile_raw, dict):
        for container in (profile_raw.get("userData"), profile_raw):
            if isinstance(container, dict):
                g = container.get("gender")
                if isinstance(g, str) and g:
                    return ("female" if g.strip().lower().startswith("f") else "male"), "garmin_profile"
    return "male", "default"


def resolve_physiology(
    *,
    zones_raw: Any,
    profile_raw: Any,
    daily_rows: list[dict[str, Any]],
    activities: list[dict[str, Any]],
) -> dict[str, Any]:
    """Pick max HR / resting HR / sex with explicit, reported fallbacks."""
    entry = _running_zone_entry(zones_raw)

    max_hr_source = "garmin_hr_zones"
    max_hr = entry.get("maxHeartRateUsed")
    if not isinstance(max_hr, (int, float)) or max_hr < MIN_PLAUSIBLE_MAX_HR:
        observed = [a.get("max_hr") for a in activities if isinstance(a.get("max_hr"), (int, float))]
        if observed:
            max_hr = max(observed)
            max_hr_source = "observed_activity_max"
        else:
            max_hr = DEFAULT_MAX_HR
            max_hr_source = "default"

    rhr_vals = [
        float(r["resting_hr_bpm"])
        for r in daily_rows[-REST_HR_WINDOW_DAYS:]
        if isinstance(r.get("resting_hr_bpm"), (int, float)) and r["resting_hr_bpm"] > MIN_PLAUSIBLE_REST_HR
    ]
    if len(rhr_vals) >= MIN_REST_HR_SAMPLES:
        rest_hr = statistics.median(rhr_vals)
        rest_hr_source = "median_daily_rhr_14d"
    elif isinstance(entry.get("restingHeartRateUsed"), (int, float)):
        rest_hr = float(entry["restingHeartRateUsed"])
        rest_hr_source = "garmin_hr_zones"
    else:
        rest_hr = DEFAULT_REST_HR
        rest_hr_source = "default"

    zones = parse_garmin_hr_zones(zones_raw, fallback_max_hr=int(max_hr))
    sex, sex_source = _extract_sex(profile_raw)
    return {
        "max_hr": float(max_hr),
        "max_hr_source": max_hr_source,
        "rest_hr": float(rest_hr),
        "rest_hr_source": rest_hr_source,
        "lactate_threshold_hr": entry.get("lactateThresholdHeartRateUsed"),
        "sex": sex,
        "sex_source": sex_source,
        "zones": zones,
        "zone_floors": [float(z.low_bpm) for z in zones] if len(zones) == 5 else [],
        "zone_method": entry.get("trainingMethod"),
        "zones_source": "garmin_hr_zones" if isinstance(entry.get("zone1Floor"), (int, float)) else "default_pct_max_hr",
    }


# Which provenance tier each anchor-selection outcome belongs to.
ANCHOR_SOURCE_TIER = {
    "garmin_hr_zones": "garmin",
    "garmin_profile": "garmin",
    "observed_activity_max": "computed",
    "median_daily_rhr_14d": "computed",
    "default": "derived",
    "default_pct_max_hr": "derived",
}
