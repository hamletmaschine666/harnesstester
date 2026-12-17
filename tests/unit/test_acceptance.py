from __future__ import annotations

import shutil
from pathlib import Path

from harnesstester.containers import ContainerResult
from harnesstester.domain.records import Score, ScoreStatus
from harnesstester.evaluators.acceptance import AcceptanceEvaluator
from harnesstester.evaluators.base import TrialContext
from harnesstester.loading.settings import resolve_settings
from tests.conftest import FIXTURES
from tests.unit.fakes import Call, FakeRunner, make_ctx

RUN_TOML_IMAGE = (
    'image = "acc:1"\ncommand = ["sh", "/acceptance/run.sh", "out.json"]\n'
    'result_file = "out.json"\nresult_format = "json"\n'
)


def _task(tmp_path: Path, run_toml: str | None) -> Path:
    task = tmp_path / "task"
    task.mkdir()
    if run_toml is not None:
        (task / "acceptance").mkdir()
        (task / "acceptance" / "run.toml").write_text(run_toml)
        (task / "acceptance" / "Dockerfile").write_text("FROM scratch\n")
    return task


def _run(tmp_path: Path, runner: FakeRunner, run_toml: str | None) -> dict[str, Score]:
    task = _task(tmp_path, run_toml)
    ctx = make_ctx(tmp_path, "acceptance", runner, task_dir=task)
    assert isinstance(ctx, TrialContext)
    settings = resolve_settings(AcceptanceEvaluator, ctx.profile, {})
    return {s.metric: s for s in AcceptanceEvaluator().evaluate(ctx, settings)}


def _writes(result: str) -> FakeRunner:
    def script(call: Call, host: Path | None) -> ContainerResult:
        if call.cmd[0] == "sh" and host is not None:
            (host / "out.json").write_text(result)
        return ContainerResult(0, "ok")

    return FakeRunner(script)


def test_ac_m1_7_no_acceptance_folder_is_skipped(tmp_path: Path) -> None:
    runner = FakeRunner()
    scores = _run(tmp_path, runner, None)
    assert list(scores) == ["acceptance_pass_rate"]
    assert scores["acceptance_pass_rate"].status == ScoreStatus.SKIPPED
    assert runner.calls == []


def test_build_then_black_box_run(tmp_path: Path) -> None:
    runner = _writes('{"passed": 2, "total": 3}')
    scores = _run(tmp_path, runner, RUN_TOML_IMAGE)
    assert scores["acceptance_passed"].value == 2
    assert scores["acceptance_total"].value == 3
    assert scores["acceptance_pass_rate"].value == 2 / 3
    build, test = runner.calls
    assert build.image == "maven:3.9-eclipse-temurin-21"
    assert build.cmd == ["mvn", "-B", "-q", "-DskipTests", "package"]
    assert test.image == "acc:1"
    assert test.env["APP_CMD"] == "java -jar target/app.jar"
    acc = next(m for m in test.mounts if m.target == "/acceptance")
    assert acc.read_only


def test_dockerfile_image_is_built(tmp_path: Path) -> None:
    run_toml = RUN_TOML_IMAGE.replace('image = "acc:1"', 'dockerfile = "Dockerfile"')
    runner = _writes('{"passed": 1, "total": 1}')
    scores = _run(tmp_path, runner, run_toml)
    assert scores["acceptance_pass_rate"].value == 1.0
    [(_context, dockerfile, tag)] = runner.builds
    assert dockerfile == "Dockerfile" and tag.startswith("harnesstester-acceptance-task:")
    assert runner.calls[1].image == tag


def test_build_failure_is_error(tmp_path: Path) -> None:
    runner = FakeRunner(lambda c, h: ContainerResult(1, "COMPILATION ERROR"))
    scores = _run(tmp_path, runner, RUN_TOML_IMAGE)
    assert {s.status for s in scores.values()} == {ScoreStatus.ERROR}
    assert len(runner.calls) == 1


def test_missing_result_file_is_error(tmp_path: Path) -> None:
    scores = _run(tmp_path, FakeRunner(), RUN_TOML_IMAGE)
    assert "was not written" in (scores["acceptance_pass_rate"].message or "")


def test_junit_result_format(tmp_path: Path) -> None:
    run_toml = RUN_TOML_IMAGE.replace('"json"', '"junit"').replace("out.json", "out.xml")

    def script(call: Call, host: Path | None) -> ContainerResult:
        if call.cmd[0] == "sh" and host is not None:
            shutil.copy(FIXTURES / "reports" / "junit-nested-vitest.xml", host / "out.xml")
        return ContainerResult(0, "")

    scores = _run(tmp_path, FakeRunner(script), run_toml)
    assert (scores["acceptance_passed"].value, scores["acceptance_total"].value) == (2, 3)
