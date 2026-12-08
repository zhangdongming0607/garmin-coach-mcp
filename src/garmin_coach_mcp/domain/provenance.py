"""Provenance labels so every number states whether Garmin measured it or we derived it.

Three tiers (see docs/METRICS.md):
- garmin:   value returned by Garmin's Personal API as-is (only unit conversion / formatting).
- computed: exact arithmetic on Garmin raw data (e.g. .fit per-second records); reproducible, not an estimate.
- derived:  model-based estimate of a metric Garmin does not expose; will differ from the watch.
"""

from __future__ import annotations

from typing import Any

METRICS_DOC = "docs/METRICS.md"
DERIVED_DISCLAIMER = "非佳明官方数值：由 garmin-coach-mcp 基于公开运动科学公式确定性推算，仅供参考。"


def _doc_ref(anchor: str | None) -> str:
    return f"{METRICS_DOC}#{anchor}" if anchor else METRICS_DOC


def garmin_source(field: str | None = None) -> dict[str, Any]:
    """Mark a value as coming directly from Garmin's official Personal API."""
    out: dict[str, Any] = {"source": "garmin"}
    if field:
        out["garmin_field"] = field
    return out


def computed_source(method: str, *, doc_anchor: str | None = None) -> dict[str, Any]:
    """Mark a value as exact arithmetic on Garmin raw data (no model assumptions)."""
    return {"source": "computed", "method": method, "doc": _doc_ref(doc_anchor)}


def derived_source(
    method: str,
    *,
    inputs: list[str] | None = None,
    note: str | None = None,
    doc_anchor: str | None = None,
) -> dict[str, Any]:
    """Mark a value as derived by our deterministic domain functions."""
    out: dict[str, Any] = {
        "source": "derived",
        "method": method,
        "disclaimer": DERIVED_DISCLAIMER,
        "doc": _doc_ref(doc_anchor),
    }
    if inputs:
        out["inputs"] = inputs
    if note:
        out["note"] = note
    return out
