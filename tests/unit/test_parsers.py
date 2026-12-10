from __future__ import annotations

from pathlib import Path

import pytest

from harnesstester.parsers.coverage import parse_cobertura, parse_coverage, parse_jacoco
from harnesstester.parsers.junit import parse_junit
from harnesstester.parsers.xml import ReportParseError
from tests.conftest import FIXTURES

REPORTS = FIXTURES / "reports"


def test_surefire_report() -> None:
    s = parse_junit([REPORTS / "surefire-TEST-app.MainTest.xml"])
    assert (s.tests, s.failed, s.skipped, s.run, s.pass_rate) == (2, 0, 0, 2, 1.0)


def test_nested_vitest_report() -> None:
    s = parse_junit([REPORTS / "junit-nested-vitest.xml"])
    assert (s.tests, s.failures, s.skipped, s.run) == (4, 1, 1, 3)
    assert s.pass_rate == pytest.approx(2 / 3)
    assert s.failed_cases == ["src/add.test.ts.broken"]


def test_several_files_are_summed() -> None:
    files = [REPORTS / "surefire-TEST-app.MainTest.xml", REPORTS / "junit-nested-vitest.xml"]
    s = parse_junit(files)
    assert s.tests == 6 and s.files == 2


def test_no_files_means_no_tests() -> None:
    s = parse_junit([])
    assert s.run == 0 and s.pass_rate is None


def test_jacoco_report_level_counters() -> None:
    cov = parse_jacoco(REPORTS / "jacoco.xml")
    assert cov.line_rate == pytest.approx(1 / 6)
    assert cov.branch_rate == 0.0


def test_cobertura() -> None:
    cov = parse_cobertura(REPORTS / "cobertura-coveragepy.xml")
    assert (cov.line_rate, cov.branch_rate) == (0.75, 0.75)
    assert parse_cobertura(REPORTS / "cobertura-nobranches.xml").branch_rate is None


def test_wrong_format_and_garbage(tmp_path: Path) -> None:
    with pytest.raises(ReportParseError):
        parse_coverage(REPORTS / "jacoco.xml", "cobertura")
    bad = tmp_path / "bad.xml"
    bad.write_text("<not closed")
    with pytest.raises(ReportParseError):
        parse_junit([bad])


def test_entity_expansion_is_refused(tmp_path: Path) -> None:
    bomb = tmp_path / "bomb.xml"
    bomb.write_text(
        '<?xml version="1.0"?><!DOCTYPE l [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;">]>'
        "<testsuite>&b;</testsuite>"
    )
    with pytest.raises(ReportParseError):
        parse_junit([bomb])


def test_real_vitest_reports() -> None:
    """Captured from a real smoke-typescript-npm run (vitest junit + v8 cobertura)."""
    s = parse_junit([REPORTS / "vitest-junit.xml"])
    assert (s.run, s.failed) == (2, 0)
    cov = parse_cobertura(REPORTS / "vitest-cobertura.xml")
    assert cov.line_rate == 1.0
    assert cov.branch_rate is None
