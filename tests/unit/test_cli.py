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


@pytest.mark.parametrize(
    "args",
    [["evaluate", "results/x/y"], ["report", "results/x/y"], ["list"]],
)
def test_stub_commands(args: list[str]) -> None:
    result = runner.invoke(app, args)
    assert result.exit_code == 1
    assert "not implemented yet (milestone M1)" in result.stderr


def test_run_infra_error_exit_3(make_config: MakeConfig, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(self: HarborExecutor) -> None:
        raise InfraError("Docker is not available")

    monkeypatch.setattr(HarborExecutor, "preflight", fail)
    result = runner.invoke(app, ["run", "--yes", str(make_config())])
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
    result = runner.invoke(app, ["run", "--yes", "--executor", "fake", str(path)])
    assert result.exit_code == 0, result.output
    assert "Trials: 6 (0 failed)" in result.stdout
    assert len(list((workdir / "results" / "exp").iterdir())) == 1


def test_run_only_unknown_agent(make_config: MakeConfig) -> None:
    result = runner.invoke(app, ["run", "--executor", "fake", "--only", "x__y", str(make_config())])
    assert result.exit_code == 1
    assert "matches no agent" in result.stderr


def test_run_unknown_executor(make_config: MakeConfig) -> None:
    result = runner.invoke(app, ["run", "--executor", "nope", str(make_config())])
    assert result.exit_code == 1
