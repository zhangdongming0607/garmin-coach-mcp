"""Deterministic unit conversions and human-readable running formatters."""

from __future__ import annotations

import math


def safe_round(value: float | int | None, digits: int = 1) -> float | None:
    """Round finite numbers deterministically; return None for missing/non-finite inputs."""
    if value is None:
        return None
    fval = float(value)
    if not math.isfinite(fval):
        return None
    return round(fval, digits)


def meters_to_km(meters: float | int | None, digits: int = 2) -> float | None:
    """Convert meters to kilometers."""
    if meters is None:
        return None
    fval = float(meters)
    if not math.isfinite(fval) or fval < 0:
        return None
    return round(fval / 1000.0, digits)


def speed_to_pace_sec_per_km(speed_mps: float | int | None) -> float | None:
    """Convert speed in m/s to pace in seconds per kilometer."""
    if speed_mps is None:
        return None
    spd = float(speed_mps)
    if not math.isfinite(spd) or spd <= 0.1:
        return None
    return 1000.0 / spd


def pace_sec_to_str(sec_per_km: float | int | None) -> str | None:
    """Format seconds per kilometer as mm'ss\"/km (e.g. 330 -> 5'30\")."""
    if sec_per_km is None:
        return None
    val = float(sec_per_km)
    if not math.isfinite(val) or val <= 0:
        return None
    total_sec = int(round(val))
    minutes, seconds = divmod(total_sec, 60)
    return f"{minutes}'{seconds:02d}\""


def speed_to_pace_str(speed_mps: float | int | None) -> str | None:
    """Convert speed in m/s directly to mm'ss\" pace string."""
    return pace_sec_to_str(speed_to_pace_sec_per_km(speed_mps))


def format_duration_hms(seconds: float | int | None) -> str | None:
    """Format duration in seconds as H:MM:SS or MM:SS."""
    if seconds is None:
        return None
    val = float(seconds)
    if not math.isfinite(val) or val < 0:
        return None
    total = int(round(val))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"
