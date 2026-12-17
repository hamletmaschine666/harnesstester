"""Coverage reports: JaCoCo XML and Cobertura XML (FR-EV-BUILD-3)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from harnesstester.parsers.xml import ReportParseError, load


@dataclass(frozen=True)
class CoverageSummary:
    line_rate: float
    branch_rate: float | None
    """None when the report has no branch data."""


def parse_jacoco(path: Path) -> CoverageSummary:
    root = load(path)
    if root.tag != "report":
        raise ReportParseError(f"{path.name}: not a JaCoCo report (root <{root.tag}>)")
    rates: dict[str, float | None] = {"LINE": None, "BRANCH": None}
    for counter in root.findall("counter"):  # report-level counters only
        kind = counter.get("type", "")
        if kind in rates:
            missed = int(counter.get("missed", "0"))
            covered = int(counter.get("covered", "0"))
            total = missed + covered
            rates[kind] = covered / total if total else None
    return CoverageSummary(line_rate=rates["LINE"] or 0.0, branch_rate=rates["BRANCH"])


def parse_cobertura(path: Path) -> CoverageSummary:
    root = load(path)
    if root.tag != "coverage":
        raise ReportParseError(f"{path.name}: not a Cobertura report (root <{root.tag}>)")
    line = float(root.get("line-rate", "0") or 0)
    branch_attr = root.get("branch-rate")
    has_branches = branch_attr is not None and root.get("branches-valid") != "0"
    branch = float(branch_attr) if has_branches and branch_attr is not None else None
    return CoverageSummary(line_rate=line, branch_rate=branch)


def parse_coverage(path: Path, fmt: Literal["jacoco", "cobertura"]) -> CoverageSummary:
    return parse_jacoco(path) if fmt == "jacoco" else parse_cobertura(path)
