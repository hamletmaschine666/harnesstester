"""JUnit XML (Surefire, Vitest junit reporter, pytest --junitxml)."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree.ElementTree import Element

from harnesstester.parsers.xml import load


@dataclass(frozen=True)
class JUnitSummary:
    tests: int = 0
    failures: int = 0
    errors: int = 0
    skipped: int = 0
    failed_cases: list[str] = field(default_factory=list)
    files: int = 0

    @property
    def run(self) -> int:
        """Tests that actually ran (not skipped)."""
        return max(self.tests - self.skipped, 0)

    @property
    def failed(self) -> int:
        return self.failures + self.errors

    @property
    def pass_rate(self) -> float | None:
        return None if self.run == 0 else (self.run - self.failed) / self.run


def _leaf_suites(root: Element) -> list[Element]:
    if root.tag == "testsuite":
        return [root]
    return [s for s in root.iter("testsuite") if s.find("testsuite") is None]


OUTCOMES = ("failure", "error", "skipped")
"""Child elements of ``<testcase>`` in precedence order; none of them means passed."""


def _case_outcome(case: Element) -> tuple[str, str]:
    """(outcome, "classname.name") of one test case."""
    name = f"{case.get('classname', '')}.{case.get('name', '')}".strip(".")
    outcome = next((kind for kind in OUTCOMES if case.find(kind) is not None), "passed")
    return outcome, name


def summarise(roots: Sequence[Element]) -> JUnitSummary:
    """Sum all test cases over all documents. Counting test cases is robust against tools that
    omit or miscount the suite-level attributes."""
    outcomes = [
        _case_outcome(case)
        for root in roots
        for suite in _leaf_suites(root)
        for case in suite.iter("testcase")
    ]
    kinds = Counter(kind for kind, _ in outcomes)
    return JUnitSummary(
        tests=len(outcomes),
        failures=kinds["failure"],
        errors=kinds["error"],
        skipped=kinds["skipped"],
        failed_cases=[name for kind, name in outcomes if kind in ("failure", "error")],
        files=len(roots),
    )


def parse_junit(paths: Iterable[Path]) -> JUnitSummary:
    return summarise([load(path) for path in paths])
