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


SOURCE_TIERS = ("garmin", "computed", "derived")
DATA_SOURCES_RULE = (
    "按字段路径标注来源，路径越具体越优先（a[] 表示列表中每一项）。"
    "garmin=佳明原样数据；computed=对佳明原始数据的精确计算（可复核，不是估算）；"
    "derived=本工具推算的佳明未开放指标（与佳明手表数值不同，向用户引用时必须注明“推算”，"
    "不得说成佳明/手表给出的数）。公式与参数见 " + METRICS_DOC
)


def data_sources(
    *,
    garmin: list[str] | tuple[str, ...] = (),
    computed: list[str] | tuple[str, ...] = (),
    derived: list[str] | tuple[str, ...] = (),
) -> dict[str, Any]:
    """Field-path → source map attached to every tool response so agents never mix tiers."""
    return {"rule": DATA_SOURCES_RULE, "garmin": list(garmin), "computed": list(computed), "derived": list(derived)}


def source_of(path: str, sources: dict[str, Any]) -> str | None:
    """Resolve a field path (e.g. `activities[].paused_seconds`) to its tier via the longest declared prefix."""
    best: tuple[int, str] | None = None
    for tier in SOURCE_TIERS:
        for declared in sources.get(tier, []):
            if path == declared or path.startswith(declared + ".") or path.startswith(declared + "[]"):
                if best is None or len(declared) > best[0]:
                    best = (len(declared), tier)
    return best[1] if best else None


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
