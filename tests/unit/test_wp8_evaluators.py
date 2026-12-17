"""command, trajectory_stats and arch_rules evaluators."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from harnesstester.containers import ContainerResult
from harnesstester.domain.records import Score, ScoreStatus
from harnesstester.evaluators.arch_rules import (
    ArchRulesEvaluator,
    add_archunit_dependency,
    parse_rule_reports,
)
from harnesstester.evaluators.base import Evaluator, TrialContext
from harnesstester.evaluators.command import CommandEvaluator, parse_scores_output
from harnesstester.evaluators.trajectory_stats import TrajectoryStatsEvaluator, trajectory_figures
from harnesstester.loading.settings import resolve_settings
from tests.conftest import FIXTURES, REPO_ROOT
from tests.unit.fakes import Call, FakeRunner, make_ctx

REPORTS = FIXTURES / "reports"
LOC_SCRIPT = REPO_ROOT / "scripts" / "loc_by_package.py"


def run_eval(ev: Evaluator, ctx: object, **settings: Any) -> dict[str, Score]:
    assert isinstance(ctx, TrialContext)
    resolved = resolve_settings(type(ev), ctx.profile, settings)
    return {s.metric: s for s in ev.evaluate(ctx, resolved)}


# --- command ---------------------------------------------------------------------------------
def test_command_in_image(tmp_path: Path) -> None:
    def script(call: Call, host: Path | None) -> ContainerResult:
        return ContainerResult(0, 'some log\n[{"metric": "loc_total", "value": 42}]')

    runner = FakeRunner(script)
    ctx = make_ctx(tmp_path, "loc", runner)
    scores = run_eval(
        CommandEvaluator("loc"), ctx, image="python:3.12-slim", script=str(LOC_SCRIPT)
    )
    assert scores["loc_total"].value == 42
    assert scores["loc_total"].evaluator == "loc"
    call = runner.calls[0]
    assert call.cmd == ["python", "/script/loc_by_package.py", "/workspace"]
    assert {(m.target, m.read_only) for m in call.mounts} == {
        ("/workspace", True),
        ("/script/loc_by_package.py", True),
    }


def test_command_on_host_with_real_loc_script(tmp_path: Path) -> None:
    files = {
        "pom.xml": "<project/>",
        "src/main/java/com/acme/domain/Order.java": "package x;\n\nclass Order {\n}\n",
        "src/main/java/com/acme/Main.java": "class Main {}\n",
        "src/test/java/com/acme/MainTest.java": "class MainTest {}\n",
        "target/generated/Gen.java": "class Gen {}\n",
    }
    ctx = make_ctx(tmp_path, "loc", files=files)
    scores = run_eval(CommandEvaluator("loc"), ctx, script=str(LOC_SCRIPT))
    assert scores["loc_total"].value == 4.0
    assert scores["loc_packages"].value == 2.0
    assert scores["loc.com.acme.domain"].value == 3.0
    assert scores["loc.com.acme"].value == 1.0


def test_command_bad_output(tmp_path: Path) -> None:
    def script(call: Call, host: Path | None) -> ContainerResult:
        return ContainerResult(0, "not json")

    ctx = make_ctx(tmp_path, "c", FakeRunner(script))
    with pytest.raises(ValueError, match="JSON list"):
        run_eval(CommandEvaluator("c"), ctx, image="img", command=["x"])


def test_command_rejects_fields_it_does_not_own(tmp_path: Path) -> None:
    def script(call: Call, host: Path | None) -> ContainerResult:
        return ContainerResult(0, '[{"metric": "m", "value": 1, "trial_id": "other"}]')

    ctx = make_ctx(tmp_path, "c", FakeRunner(script))
    with pytest.raises(ValueError, match="trial_id"):
        run_eval(CommandEvaluator("c"), ctx, image="img", command=["x"])


def test_command_failure(tmp_path: Path) -> None:
    ctx = make_ctx(tmp_path, "c", FakeRunner(lambda c, h: ContainerResult(3, "boom")))
    with pytest.raises(RuntimeError, match="exit code 3"):
        run_eval(CommandEvaluator("c"), ctx, image="img", command=["x"])


def test_parse_scores_output() -> None:
    assert parse_scores_output('[{"metric": "a", "value": 1}]') == [{"metric": "a", "value": 1}]
    assert parse_scores_output("noise\n[]\n") == []
    with pytest.raises(ValueError):
        parse_scores_output('{"metric": "a"}')


def test_loc_script_runs_standalone(tmp_path: Path) -> None:
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "main.py").write_text("print(1)\n\nprint(2)\n")
    (tmp_path / "app" / "test_main.py").write_text("x = 1\n")
    out = subprocess.run(
        [sys.executable, str(LOC_SCRIPT), str(tmp_path)], capture_output=True, text=True, check=True
    ).stdout
    assert json.loads(out)[0] == {"metric": "loc_total", "value": 2}


# --- trajectory_stats ------------------------------------------------------------------------
def test_trajectory_stats_from_atif(tmp_path: Path) -> None:
    ctx = make_ctx(tmp_path, "trajectory_stats")
    assert isinstance(ctx, TrialContext)
    shutil.copy(FIXTURES / "normalised_trial_sample" / "trajectory.json", ctx.trajectory)
    trial = ctx.trial.model_copy(
        update={
            "started_at": datetime(2026, 1, 1, 10, 0, tzinfo=UTC),
            "finished_at": datetime(2026, 1, 1, 10, 5, tzinfo=UTC),
        }
    )
    ctx = TrialContext(**{**ctx.__dict__, "trial": trial})
    scores = run_eval(TrajectoryStatsEvaluator(), ctx)
    assert scores["steps"].value == 2
    assert scores["agent_steps"].value == 1
    assert scores["tool_calls"].value == 1
    assert scores["prompt_tokens"].value == 1200
    assert scores["completion_tokens"].value == 340
    assert scores["cost_usd"].value == 0.02
    assert scores["cached_tokens"].status is ScoreStatus.SKIPPED
    assert scores["wall_time_s"].value == 300


def test_trajectory_stats_without_trajectory_uses_trial_record(tmp_path: Path) -> None:
    ctx = make_ctx(tmp_path, "trajectory_stats")
    assert isinstance(ctx, TrialContext)
    trial = ctx.trial.model_copy(update={"tokens_in": 10, "tokens_out": 5, "duration_s": 12.5})
    ctx = TrialContext(**{**ctx.__dict__, "trial": trial})
    scores = run_eval(TrajectoryStatsEvaluator(), ctx)
    assert scores["steps"].status is ScoreStatus.SKIPPED
    assert scores["prompt_tokens"].value == 10
    assert scores["wall_time_s"].value == 12.5
    assert scores["cost_usd"].status is ScoreStatus.SKIPPED


def test_trajectory_figures_per_step_metrics_and_subagents() -> None:
    traj = {
        "steps": [
            {"source": "agent", "tool_calls": [{}, {}], "metrics": {"prompt_tokens": 5}},
            {"source": "agent", "metrics": {"prompt_tokens": 7}},
        ],
        "subagent_trajectories": [{"steps": [{"source": "agent", "tool_calls": [{}]}]}],
    }
    f = trajectory_figures(traj)
    assert f["steps"] == 3 and f["tool_calls"] == 3 and f["prompt_tokens"] == 12
    assert f["cost_usd"] is None


# --- arch_rules ------------------------------------------------------------------------------
POM = """<?xml version="1.0" encoding="UTF-8"?>
<project xmlns="http://maven.apache.org/POM/4.0.0"
         xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
         xsi:schemaLocation="http://maven.apache.org/POM/4.0.0 https://maven.apache.org/xsd/maven-4.0.0.xsd">
  <modelVersion>4.0.0</modelVersion>
  <groupId>app</groupId><artifactId>app</artifactId><version>1</version>
  <dependencyManagement><dependencies/></dependencyManagement>
</project>
"""


def test_add_archunit_dependency(tmp_path: Path) -> None:
    pom = tmp_path / "pom.xml"
    pom.write_text(POM)
    add_archunit_dependency(pom)
    add_archunit_dependency(pom)  # idempotent
    text = pom.read_text()
    assert text.count("<artifactId>archunit-junit5</artifactId>") == 1
    assert "ns0:" not in text and 'xmlns="http://maven.apache.org/POM/4.0.0"' in text
    assert "<dependencyManagement><dependencies />" in text  # untouched
    assert text.index("archunit") > text.index("</dependencyManagement>")


def test_parse_real_archunit_report() -> None:
    rules = parse_rule_reports([REPORTS / "archunit-violations.xml"])
    assert rules == [
        ("no_package_cycles", 0, []),
        ("no_stdout_outside_main", 1, ["portfolio.domain.Bad", "Bad.java:2"]),
        ("domain_free_of_io", 2, ["portfolio.domain.Bad", "Bad.java:2"]),
    ]


def test_arch_rules_injects_and_scores(tmp_path: Path) -> None:
    task = tmp_path / "task"
    shutil.copytree(REPO_ROOT / "tasks" / "stock-events" / "arch_rules", task / "arch_rules")

    def script(call: Call, host: Path | None) -> ContainerResult:
        assert host is not None
        injected = host / "src/test/java/harnesstester/archrules/ArchitectureRulesTest.java"
        assert injected.is_file()
        assert "archunit-junit5" in (host / "pom.xml").read_text()
        reports = host / "target" / "surefire-reports"
        reports.mkdir(parents=True)
        shutil.copy(
            REPORTS / "archunit-violations.xml",
            reports / "TEST-harnesstester.archrules.ArchitectureRulesTest.xml",
        )
        return ContainerResult(1, "BUILD FAILURE")

    runner = FakeRunner(script)
    ctx = make_ctx(tmp_path, "arch_rules", runner, files={"pom.xml": POM}, task_dir=task)
    scores = run_eval(ArchRulesEvaluator(), ctx)
    assert scores["arch_rule.domain_free_of_io"].value == 1.0
    assert scores["arch_rule.domain_free_of_io"].evidence == ["portfolio.domain.Bad", "Bad.java:2"]
    assert scores["arch_rule.no_package_cycles"].value == 0.0
    assert scores["arch_violations_total"].value == 3.0
    assert "-Dtest=harnesstester.archrules.*Test" in runner.calls[0].cmd
    assert ctx.workspace.joinpath("pom.xml").read_text() == POM  # original untouched


def test_arch_rules_skips(tmp_path: Path) -> None:
    ctx = make_ctx(tmp_path / "a", "arch_rules", profile="typescript-npm")
    s = run_eval(ArchRulesEvaluator(), ctx)["arch_violations_total"]
    assert s.status is ScoreStatus.SKIPPED and "until M2" in (s.message or "")
    ctx = make_ctx(tmp_path / "b", "arch_rules", task_dir=tmp_path / "no-task")
    s = run_eval(ArchRulesEvaluator(), ctx)["arch_violations_total"]
    assert s.status is ScoreStatus.SKIPPED and "no ArchUnit rule classes" in (s.message or "")


def test_arch_rules_that_did_not_run(tmp_path: Path) -> None:
    task = tmp_path / "task"
    shutil.copytree(REPO_ROOT / "tasks" / "stock-events" / "arch_rules", task / "arch_rules")
    runner = FakeRunner(lambda c, h: ContainerResult(1, "COMPILATION ERROR"))
    ctx = make_ctx(tmp_path, "arch_rules", runner, files={"pom.xml": POM}, task_dir=task)
    with pytest.raises(RuntimeError, match="did not run"):
        run_eval(ArchRulesEvaluator(), ctx)
