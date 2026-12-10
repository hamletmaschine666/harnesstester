"""JUnit XML (Surefire, Vitest junit reporter, pytest --junitxml)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree.ElementTree import Element

from harnesstester.parsers.xml import load


@dataclass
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


def _count_cases(suite: Element, summary: JUnitSummary) -> None:
    for case in suite.iter("testcase"):
        summary.tests += 1
        name = f"{case.get('classname', '')}.{case.get('name', '')}".strip(".")
        if case.find("failure") is not None:
            summary.failures += 1
            summary.failed_cases.append(name)
        elif case.find("error") is not None:
            summary.errors += 1
            summary.failed_cases.append(name)
        elif case.find("skipped") is not None:
            summary.skipped += 1


def parse_junit(paths: Iterable[Path]) -> JUnitSummary:
    """Sum all test cases over all files. Counting test cases is robust against tools that
    omit or miscount the suite-level attributes."""
    summary = JUnitSummary()
    for path in paths:
        root = load(path)
        summary.files += 1
        for suite in _leaf_suites(root):
            _count_cases(suite, summary)
    return summary
