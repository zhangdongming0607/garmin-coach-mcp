"""Deterministic activity filtering (distance / duration / pace / sport / keyword)."""

from __future__ import annotations

import re
from typing import Any

_PACE_RE = re.compile(r"^\s*(\d{1,2})\s*[:'′]\s*(\d{1,2})\s*\"?\s*$")


def parse_pace_to_sec(raw: str | None) -> float | None:
    """Parse '5:30' / 5'30\" style pace (per km) into seconds; None when empty or invalid."""
    if raw is None or not str(raw).strip():
        return None
    m = _PACE_RE.match(str(raw))
    if not m:
        raise ValueError(f"无法解析配速 {raw!r}，请使用 5:30 这样的格式（分:秒/公里）。")
    minutes, seconds = int(m.group(1)), int(m.group(2))
    if seconds >= 60:
        raise ValueError(f"配速秒数应小于 60：{raw!r}")
    return float(minutes * 60 + seconds)


def _pace_sec(act: dict[str, Any]) -> float | None:
    dist_km = act.get("distance_km")
    mv = act.get("moving_seconds")
    if isinstance(dist_km, (int, float)) and dist_km > 0 and isinstance(mv, (int, float)) and mv > 0:
        return float(mv) / float(dist_km)
    return None


def filter_activities(
    activities: list[dict[str, Any]],
    *,
    sport: str = "running",
    min_distance_km: float | None = None,
    max_distance_km: float | None = None,
    min_minutes: float | None = None,
    max_minutes: float | None = None,
    faster_than_pace: str | None = None,
    slower_than_pace: str | None = None,
    name_keyword: str | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Filter normalized activities; returns (matches, applied_filters).

    sport: "running" (all running sub-types), "all", or an exact Garmin typeKey such as
    "trail_running" / "cycling" / "lap_swimming".
    """
    fast_cap = parse_pace_to_sec(faster_than_pace)
    slow_floor = parse_pace_to_sec(slower_than_pace)
    sport_key = (sport or "running").strip().lower()
    keyword = (name_keyword or "").strip().lower()

    out: list[dict[str, Any]] = []
    for act in activities:
        if sport_key == "running":
            if not act.get("is_running"):
                continue
        elif sport_key != "all" and str(act.get("sport") or "").lower() != sport_key:
            continue
        dist = act.get("distance_km")
        dist_f = float(dist) if isinstance(dist, (int, float)) else None
        if min_distance_km is not None and (dist_f is None or dist_f < min_distance_km):
            continue
        if max_distance_km is not None and (dist_f is None or dist_f > max_distance_km):
            continue
        mv = act.get("moving_seconds")
        mins = float(mv) / 60.0 if isinstance(mv, (int, float)) else None
        if min_minutes is not None and (mins is None or mins < min_minutes):
            continue
        if max_minutes is not None and (mins is None or mins > max_minutes):
            continue
        if fast_cap is not None or slow_floor is not None:
            pace = _pace_sec(act)
            if pace is None:
                continue
            if fast_cap is not None and pace > fast_cap:
                continue
            if slow_floor is not None and pace < slow_floor:
                continue
        if keyword and keyword not in str(act.get("name") or "").lower():
            continue
        out.append(act)

    applied = {
        k: v
        for k, v in {
            "sport": sport_key,
            "min_distance_km": min_distance_km,
            "max_distance_km": max_distance_km,
            "min_minutes": min_minutes,
            "max_minutes": max_minutes,
            "faster_than_pace": faster_than_pace,
            "slower_than_pace": slower_than_pace,
            "name_keyword": name_keyword,
        }.items()
        if v not in (None, "")
    }
    return out, applied
