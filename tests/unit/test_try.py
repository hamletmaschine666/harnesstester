"""``harnesstester try``: the one-command end-to-end check (fake executor, fake evaluators)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from harnesstester.cli import TRY_MODEL, app
from harnesstester.config.yaml_io import load_yaml, write_yaml
from harnesstester.domain.layout import RESOLVED_CONFIG
from harnesstester.loading.experiment import load_experiment
from harnesstester.loading.overrides import (
    key_variable,
    missing_keys,
    oracle_agent,
    single_agent,
    with_agents,
)
from tests.conftest import REPO_ROOT, base_config

runner = CliRunner()
FAKE = ["--executor", "fake", "--no-mongo"]


def _acceptance(passed: float, total: float = 1.0) -> dict[str, Any]:
    """A fake evaluator posing as acceptance, so the verdict has something to read."""
    metrics = [
        {"metric": "acceptance_passed", "value": passed},
        {"metric": "acceptance_total", "value": total},
    ]
    return {"type": "fake", "name": "acceptance", "settings": {"metrics": metrics}}


@pytest.fixture
def project(workdir: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(workdir)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("HARNESSTESTER_ENV_FILE", str(workdir / "no.env"))
    return workdir


def _experiment(project: Path, passed: float = 1.0) -> Path:
    config = base_config(name="hello-world", repeats=1, evaluators=[_acceptance(passed)])
    path = project / "experiments" / "hello-world.yaml"
    write_yaml(config, path)
    return path


def _resolved(project: Path) -> dict[str, Any]:
    (run_dir,) = (project / "results" / "hello-world").iterdir()
    data: dict[str, Any] = load_yaml(run_dir / RESOLVED_CONFIG).data
    return data


def test_key_helpers() -> None:
    assert key_variable("anthropic/claude-x") == "ANTHROPIC_API_KEY"
    assert key_variable("local/thing") is None
    assert single_agent("opencode", "openai/gpt-x")["env"] == ["OPENAI_API_KEY"]
    assert single_agent("goose", "local/thing")["env"] == []
    assert oracle_agent() == {"harness": "oracle", "model": "reference"}
    agents = [single_agent("a", "openai/x"), single_agent("b", "openai/y")]
    assert missing_keys(agents, {}) == ["OPENAI_API_KEY"]
    assert missing_keys(agents, {"OPENAI_API_KEY": ""}) == ["OPENAI_API_KEY"]
    assert missing_keys(agents, {"OPENAI_API_KEY": "set"}) == []
    assert with_agents({"name": "n", "agents": []}, agents)["agents"][1]["harness"] == "b"


def test_checked_in_experiment_uses_a_small_model() -> None:
    loaded = load_experiment(REPO_ROOT / "experiments" / "hello-world.yaml")
    (agent,) = loaded.config.agents
    assert agent.model == TRY_MODEL and agent.env == ["ANTHROPIC_API_KEY"]
    assert loaded.config.repeats == 1
    assert {e.type for e in loaded.config.evaluators} == {"acceptance", "trajectory_stats"}
    assert loaded.warnings == []  # the instruction carries the profile's contract lines


def test_agents_override_is_validated(project: Path) -> None:
    path = _experiment(project)
    loaded = load_experiment(path, agents=[single_agent("opencode", "openai/gpt-x")])
    assert [a.slug for a in loaded.config.agents] == ["opencode__openai-gpt-x"]


def test_missing_key_exits_1_with_a_hint(project: Path) -> None:
    _experiment(project)
    result = runner.invoke(app, ["try", *FAKE])
    assert result.exit_code == 1
    assert "ANTHROPIC_API_KEY is not set" in result.stderr
    assert "--oracle" in result.stderr
    assert not (project / "results").exists()


def test_missing_experiment_exits_1(project: Path) -> None:
    result = runner.invoke(app, ["try", "--oracle", *FAKE])
    assert result.exit_code == 1
    assert "hello-world.yaml not found" in result.stderr


def test_oracle_needs_no_key_and_passes(project: Path) -> None:
    _experiment(project)
    result = runner.invoke(app, ["try", "--oracle", *FAKE])
    assert result.exit_code == 0, result.output
    assert "PASS  oracle x reference" in result.stdout
    assert "acceptance: 1/1 cases passed" in result.stdout
    assert "Report:" in result.stdout
    assert _resolved(project)["agents"] == [
        {"harness": "oracle", "model": "reference", "args": {}, "env": [], "label": None}
    ]


def test_model_override_with_key(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _experiment(project)
    monkeypatch.setenv("OPENAI_API_KEY", "not-a-real-key")
    result = runner.invoke(app, ["try", "--model", "openai/gpt-x", "--harness", "goose", *FAKE])
    assert result.exit_code == 0, result.output
    (agent,) = _resolved(project)["agents"]
    assert (agent["harness"], agent["model"], agent["env"]) == (
        "goose",
        "openai/gpt-x",
        ["OPENAI_API_KEY"],
    )
    stored = [p.read_bytes() for p in (project / "results").rglob("*") if p.is_file()]
    assert stored and not any(b"not-a-real-key" in data for data in stored)  # FR-RUN-8


def test_failed_acceptance_exits_2(project: Path) -> None:
    _experiment(project, passed=0.0)
    result = runner.invoke(app, ["try", "--oracle", *FAKE])
    assert result.exit_code == 2, result.output
    assert "FAIL  oracle x reference" in result.stdout
    assert "acceptance: 0/1 cases passed" in result.stdout


def test_unknown_harness_is_a_validation_error(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _experiment(project)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-real-key")
    result = runner.invoke(app, ["try", "--harness", "nope", "--no-mongo"])  # Harbor checks
    assert result.exit_code == 1
    assert "harness 'nope' is not supported" in result.stderr
