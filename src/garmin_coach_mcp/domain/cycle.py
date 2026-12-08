"""Compact menstrual-cycle context (Garmin official data, only when the user tracks it).

Cycle phase shifts resting HR / HRV / perceived effort, so readiness and trend analyses
should mention it.  The Personal API payload shape is not documented in detail, so we keep
only recognisable scalar fields (phase, day-in-cycle, lengths, predicted dates).
"""

from __future__ import annotations

import re
from typing import Any

from .provenance import garmin_source

_KEEP = re.compile(r"(phase|day.?in.?cycle|cycle.?day|cycle.?length|period.?length|predict|start.?date|fertil|ovulat)", re.I)
MAX_FIELDS = 12


def _collect(obj: Any, out: dict[str, Any], prefix: str = "", depth: int = 0) -> None:
    if len(out) >= MAX_FIELDS or depth > 2:
        return
    if isinstance(obj, dict):
        for k, v in obj.items():
            key = f"{prefix}{k}"
            if isinstance(v, (str, int, float, bool)) and _KEEP.search(str(k)):
                out[key] = v
                if len(out) >= MAX_FIELDS:
                    return
            elif isinstance(v, dict):
                _collect(v, out, f"{key}.", depth + 1)


def summarize_menstrual_cycle(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, (dict, list)) or not raw:
        return {"available": False}
    source = raw[0] if isinstance(raw, list) and raw and isinstance(raw[0], dict) else raw
    fields: dict[str, Any] = {}
    _collect(source, fields)
    if not fields:
        return {"available": False}
    return {
        "available": True,
        "fields": fields,
        "coach_note": "生理周期不同阶段会影响静息心率、HRV 与主观强度，解读恢复与表现时请一并考虑。",
        "provenance": garmin_source("menstrualcycle/summary"),
    }
