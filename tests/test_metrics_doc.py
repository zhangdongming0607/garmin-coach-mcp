"""docs/METRICS.md must stay in lock-step with the code constants it documents."""

from __future__ import annotations

import ast
import importlib
from pathlib import Path
import re
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs" / "METRICS.md"
PKG = ROOT / "src" / "garmin_coach_mcp"

DOCUMENTED_MODULES = {
    "training_load": "garmin_coach_mcp.domain.training_load",
    "fitness": "garmin_coach_mcp.domain.fitness",
    "readiness": "garmin_coach_mcp.domain.readiness",
    "recovery_time": "garmin_coach_mcp.domain.recovery_time",
    "physiology": "garmin_coach_mcp.domain.physiology",
    "fit_analysis": "garmin_coach_mcp.domain.fit_analysis",
    "service": "garmin_coach_mcp.service",
}

# Module-level constants that are not tunable metric parameters.
NOT_PARAMETERS = {
    "TRIMP_PROVENANCE",
    "FIT_ANALYSIS_PROVENANCE",
    "ZONE_NAMES",
    "MAX_FIT_UNCOMPRESSED_BYTES",
    "MAX_LAPS_RETURNED",
    "RUNNING_TYPE_KEYS",
    "ACTIVITY_PAGE_SIZE",
    "MAX_ACTIVITY_PAGES",
    "ACTIVITY_COMPUTED_FIELDS",
    "ANCHOR_SOURCE_TIER",
    "FIT_SOURCES",
    "READINESS_SOURCES",
}

ROW = re.compile(r'^\|\s*`(\w+)\.([A-Z][A-Z0-9_]*)(?:\["(\w+)"\])?`\s*\|\s*`([^`]+)`\s*\|', re.M)


def _doc_rows() -> list[tuple[str, str, str | None, str]]:
    return ROW.findall(DOC.read_text(encoding="utf-8"))


def _module_constants(module_path: str) -> dict[str, Any]:
    """Top-level UPPER_CASE constants *defined* in a module (imports excluded)."""
    mod = importlib.import_module(module_path)
    tree = ast.parse(Path(mod.__file__).read_text(encoding="utf-8"))
    names: list[str] = []
    for node in tree.body:
        targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
        names += [t.id for t in targets if isinstance(t, ast.Name) and re.fullmatch(r"[A-Z][A-Z0-9_]*", t.id)]
    return {n: getattr(mod, n) for n in names if n not in NOT_PARAMETERS}


def test_doc_has_parameter_rows() -> None:
    assert len(_doc_rows()) >= 80


@pytest.mark.parametrize("module, name, key, literal", _doc_rows())
def test_documented_default_matches_code(module: str, name: str, key: str, literal: str) -> None:
    assert module in DOCUMENTED_MODULES, f"未知模块 {module}"
    value = getattr(importlib.import_module(DOCUMENTED_MODULES[module]), name)
    if key:
        value = value[key]
    assert ast.literal_eval(literal) == value, f"{module}.{name}{f'[{key!r}]' if key else ''}: 文档 {literal} ≠ 代码 {value!r}"


def test_every_code_parameter_is_documented() -> None:
    documented = {(m, n, k or None) for m, n, k, _ in _doc_rows()}
    missing = []
    for short, path in DOCUMENTED_MODULES.items():
        for name, value in _module_constants(path).items():
            if isinstance(value, dict):
                missing += [f"{short}.{name}[{k!r}]" for k in value if (short, name, k) not in documented]
            elif (short, name, None) not in documented:
                missing.append(f"{short}.{name}")
    assert not missing, f"以下参数未写进 docs/METRICS.md：{missing}"


def test_provenance_doc_anchors_exist() -> None:
    doc = DOC.read_text(encoding="utf-8")
    anchors = set(re.findall(r'<a id="([\w-]+)"></a>', doc))
    used = set()
    for py in PKG.rglob("*.py"):
        used |= set(re.findall(r'doc_anchor="([\w-]+)"', py.read_text(encoding="utf-8")))
    assert used, "代码里应有 doc_anchor 引用"
    assert used <= anchors, f"文档缺少锚点：{sorted(used - anchors)}"
    internal_links = set(re.findall(r"\]\(#([\w-]+)\)", doc))
    assert internal_links <= anchors, f"文档内链接指向不存在的锚点：{sorted(internal_links - anchors)}"
