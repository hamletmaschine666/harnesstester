from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from harnesstester.containers import ContainerResult
from harnesstester.domain.records import Score, ScoreStatus
from harnesstester.evaluators.base import TrialContext
from harnesstester.evaluators.sonarqube import METRICS, SonarqubeEvaluator, project_key
from harnesstester.loading.settings import resolve_settings
from tests.unit.fakes import Call, FakeRunner, make_ctx

TOKEN = "sqa_secret_token_value"


class FakeSonar:
    def __init__(self, status: str = "SUCCESS", measures: dict[str, str] | None = None) -> None:
        self.status = status
        self.measures_map = measures if measures is not None else {m: "1" for m in METRICS}
        self.up = 0
        self.keys: list[str] = []

    def ensure_up(self) -> None:
        self.up += 1

    def token(self) -> str:
        return TOKEN

    def scanner_endpoint(self, network: str | None) -> tuple[str | None, str]:
        return "harnesstester_default", "http://sonarqube:9000"

    def wait_for_task(self, task_id: str, timeout_s: float = 600) -> dict[str, Any]:
        assert task_id == "task-1"
        return {"id": task_id, "status": self.status, "errorMessage": "boom"}

    def measures(self, component: str, metrics: list[str]) -> dict[str, Any]:
        self.keys.append(component)
        items = [{"metric": k, "value": v} for k, v in self.measures_map.items()]
        return {"component": {"key": component, "measures": items}}


def scanner_ok(build_exit: int = 0) -> Any:
    def script(call: Call, host: Path | None) -> ContainerResult:
        assert host is not None
        if call.cmd[0] == "sonar-scanner":
            (host / ".scannerwork").mkdir()
            (host / ".scannerwork" / "report-task.txt").write_text("ceTaskId=task-1\n")
            return ContainerResult(0, f"token is {TOKEN}\nEXECUTION SUCCESS")
        return ContainerResult(build_exit, "mvn output")

    return script


def evaluate(
    tmp_path: Path, runner: FakeRunner, sonar: FakeSonar, **settings: Any
) -> tuple[TrialContext, dict[str, Score]]:
    ctx = make_ctx(tmp_path, "sonarqube", runner, sonar=sonar)
    assert isinstance(ctx, TrialContext)
    resolved = resolve_settings(SonarqubeEvaluator, ctx.profile, settings)
    scores = SonarqubeEvaluator().evaluate(ctx, resolved)
    assert not (ctx.run_dir / ".scratch" / "t__m__r1" / "sonarqube").exists()
    return ctx, {s.metric: s for s in scores}


def test_build_scan_and_measures(tmp_path: Path) -> None:
    runner, sonar = (
        FakeRunner(scanner_ok()),
        FakeSonar(measures={**dict.fromkeys(METRICS, "3"), "sqale_rating": "2.0"}),
    )
    ctx, scores = evaluate(tmp_path, runner, sonar)
    build, scan = runner.calls
    assert build.image == "maven:3.9-eclipse-temurin-21"
    assert build.cmd == ["mvn", "-B", "-q", "-DskipTests", "compile"]
    assert scan.image.startswith("sonarsource/sonar-scanner-cli:")
    assert scan.network == "harnesstester_default"
    assert scan.env == {"SONAR_HOST_URL": "http://sonarqube:9000", "SONAR_TOKEN": TOKEN}
    assert TOKEN not in " ".join(scan.cmd)  # never on the command line
    assert "-Dsonar.java.binaries=target/classes" in scan.cmd
    assert "-Dsonar.projectKey=exp__r__t__m__r1" in scan.cmd
    assert any(a.startswith("-Dsonar.exclusions=") and ".opencode/**" in a for a in scan.cmd)
    assert sonar.keys == ["exp__r__t__m__r1"]
    assert scores["code_smells"].value == 3.0
    assert scores["sqale_rating"].label == "B"
    log = (ctx.artifacts_dir / "scanner.log").read_text()
    assert TOKEN not in log and "***" in log
    assert (ctx.artifacts_dir / "measures.json").is_file()


def test_build_failure_gives_error_scores_without_scanning(tmp_path: Path) -> None:
    """AC-M1-2: a non-compiling workspace -> sonarqube error scores."""
    runner, sonar = FakeRunner(scanner_ok(build_exit=1)), FakeSonar()
    _, scores = evaluate(tmp_path, runner, sonar)
    assert len(runner.calls) == 1
    assert sonar.up == 0
    assert set(scores) == set(METRICS)
    assert all(s.status is ScoreStatus.ERROR for s in scores.values())
    assert "build failed" in (scores["bugs"].message or "")


def test_no_build_when_not_needed(tmp_path: Path) -> None:
    runner = FakeRunner(scanner_ok())
    evaluate(tmp_path, runner, FakeSonar(), needs_build=False)
    assert [c.cmd[0] for c in runner.calls] == ["sonar-scanner"]


def test_missing_measure_is_skipped(tmp_path: Path) -> None:
    _, scores = evaluate(tmp_path, FakeRunner(scanner_ok()), FakeSonar(measures={"ncloc": "10"}))
    assert scores["ncloc"].value == 10.0
    assert scores["cognitive_complexity"].status is ScoreStatus.SKIPPED


def test_failed_analysis_raises(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="FAILED"):
        evaluate(tmp_path, FakeRunner(scanner_ok()), FakeSonar(status="FAILED"))


def test_scanner_failure_raises(tmp_path: Path) -> None:
    def script(call: Call, host: Path | None) -> ContainerResult:
        return ContainerResult(2 if call.cmd[0] == "sonar-scanner" else 0, "err")

    with pytest.raises(RuntimeError, match="sonar-scanner failed"):
        evaluate(tmp_path, FakeRunner(script), FakeSonar())


def test_project_key_is_sanitised() -> None:
    assert project_key("my exp", "2026-12-10T20:00:00Z", "a__b/c__r1") == (
        "my_exp__2026-12-10T20:00:00Z__a__b_c__r1"
    )
