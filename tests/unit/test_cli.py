from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from typer.testing import CliRunner

from harnesstester import __version__
from harnesstester.cli import app
from harnesstester.errors import InfraError
from harnesstester.executors.harbor import HarborExecutor
from tests.conftest import EXAMPLE_CONFIG

MakeConfig = Callable[..., Path]
runner = CliRunner()


def test_version() -> None:
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert __version__ in result.output


@pytest.mark.parametrize("cmd", ["validate", "plan", "run", "evaluate", "report", "list"])
def test_help(cmd: str) -> None:
    assert runner.invoke(app, [cmd, "--help"]).exit_code == 0


def test_ac_m0_1_validate_example() -> None:
    result = runner.invoke(app, ["validate", str(EXAMPLE_CONFIG)])
    assert result.exit_code == 0, result.output
    assert "OK: stock-events-m1" in result.stdout
    assert "18 trials" in result.stdout


def test_ac_m0_2_validate_errors(make_config: MakeConfig) -> None:
    path = make_config(repeats=0, evaluators=[{"type": "no_such"}])
    result = runner.invoke(app, ["validate", str(path)])
    assert result.exit_code == 1
    assert ": repeats: " in result.stderr
    assert ": evaluators.0.type: unknown evaluator type 'no_such'" in result.stderr
    assert f"{path}:" in result.stderr


def test_ac_m0_6_unknown_profile(make_config: MakeConfig) -> None:
    result = runner.invoke(app, ["validate", str(make_config(profile="cobol-ant"))])
    assert result.exit_code == 1
    assert ": profile: unknown profile 'cobol-ant'" in result.stderr


def test_ac_m0_3_plan(make_config: MakeConfig) -> None:
    result = runner.invoke(app, ["plan", str(make_config())])
    assert result.exit_code == 0, result.output
    ids = [line.split()[0] for line in result.stdout.splitlines() if "__r" in line]
    assert len(ids) == 6
    assert ids[0] == "opencode__anthropic-model-a__r1"
    assert "Trials:      6" in result.stdout
    assert "Judge calls: 0" in result.stdout


def test_plan_example_judge_calls() -> None:
    result = runner.invoke(app, ["plan", str(EXAMPLE_CONFIG)])
    assert result.exit_code == 0
    assert "Judge calls: 36 (18 trials x 2 judges)" in result.stdout


@pytest.mark.parametrize("command", ["evaluate", "report", "sync", "index"])
def test_run_dir_commands_need_a_run_folder(command: str, tmp_path: Path) -> None:
    result = runner.invoke(app, [command, str(tmp_path)])
    assert result.exit_code == 1
    assert "not a run folder" in result.stderr


def test_list_without_runs(tmp_path: Path) -> None:
    result = runner.invoke(app, ["list", "--results-dir", str(tmp_path)])
    assert result.exit_code == 0
    assert "no runs" in result.stdout


def test_run_infra_error_exit_3(make_config: MakeConfig, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(self: HarborExecutor) -> None:
        raise InfraError("Docker is not available")

    monkeypatch.setattr(HarborExecutor, "preflight", fail)
    result = runner.invoke(app, ["run", "--yes", "--no-mongo", str(make_config())])
    assert result.exit_code == 3
    assert "Docker is not available" in result.stderr


def test_run_asks_for_confirmation(make_config: MakeConfig) -> None:
    path = make_config(repeats=4)
    result = runner.invoke(app, ["run", "--executor", "fake", str(path)], input="n\n")
    assert result.exit_code == 1
    assert "Run 8 trials" in result.output


def test_run_dry_run_prints_plan(make_config: MakeConfig) -> None:
    result = runner.invoke(app, ["run", "--dry-run", str(make_config())])
    assert result.exit_code == 0
    assert "Trials:      6" in result.stdout


def test_run_fake_executor(make_config: MakeConfig, workdir: Path) -> None:
    path = make_config(evaluators=[{"type": "fake"}])
    result = runner.invoke(app, ["run", "--yes", "--no-mongo", "--executor", "fake", str(path)])
    assert result.exit_code == 0, result.output
    assert "Trials: 6 (0 failed)" in result.stdout
    runs = list((workdir / "results" / "exp").iterdir())
    assert len(runs) == 1
    run_dir = runs[0]

    # evaluate: existing scores are kept unless --force
    again = runner.invoke(app, ["evaluate", "--no-mongo", str(run_dir)])
    assert again.exit_code == 0, again.output
    assert "skipped (already scored, use --force): 6" in again.stdout
    forced = runner.invoke(
        app,
        ["evaluate", "--no-mongo", "--force", "--trial", "goose__openai-model-b__r2", str(run_dir)],
    )
    assert forced.exit_code == 0, forced.output
    assert "Scores written: 2," in forced.stdout
    unknown = runner.invoke(app, ["evaluate", "--no-mongo", "--evaluator", "nope", str(run_dir)])
    assert unknown.exit_code == 1 and "unknown evaluator" in unknown.stderr

    md = runner.invoke(app, ["report", str(run_dir)])
    assert md.exit_code == 0, md.output
    assert (run_dir / "report.md").is_file() and (run_dir / "index.duckdb").is_file()
    csv = runner.invoke(app, ["report", "--format", "csv", str(run_dir)])
    assert csv.exit_code == 0 and (run_dir / "scores.csv").is_file()

    listed = runner.invoke(app, ["list", "--results-dir", str(workdir / "results")])
    assert listed.exit_code == 0
    assert "exp" in listed.stdout and "finished" in listed.stdout


def test_run_fails_fast_when_mongo_is_down(
    make_config: MakeConfig, monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    def down(*args: object, **kwargs: object) -> None:
        raise InfraError("MongoDB at mongodb://localhost:27017 is not reachable")

    monkeypatch.setattr("harnesstester.storage.mongo.open_mongo_sink", down)
    path = make_config(evaluators=[{"type": "fake"}])
    result = runner.invoke(app, ["run", "--yes", "--executor", "fake", str(path)])
    assert result.exit_code == 3
    assert "MongoDB" in result.stderr
    assert not (workdir / "results").exists()


def test_run_only_unknown_agent(make_config: MakeConfig) -> None:
    result = runner.invoke(app, ["run", "--executor", "fake", "--only", "x__y", str(make_config())])
    assert result.exit_code == 1
    assert "matches no agent" in result.stderr


def test_run_unknown_executor(make_config: MakeConfig) -> None:
    result = runner.invoke(app, ["run", "--executor", "nope", str(make_config())])
    assert result.exit_code == 1
