from __future__ import annotations

import shutil
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest

from harnesstester.config.expand import expand
from harnesstester.domain.records import TrialStatus
from harnesstester.executors.base import RunContext
from harnesstester.executors.harbor import HarborExecutor, ProcessResult, classify
from harnesstester.loading.experiment import LoadedExperiment, load_experiment
from tests.conftest import FIXTURES

MakeConfig = Callable[..., Path]
CAPTURED_JOB = FIXTURES / "harbor_trial_sample" / "job"
SECRET = "sk-ant-unit-test-SECRET-0123456789"


class FakeProcess:
    """Stands in for `harbor run`: copies the captured job into the expected job folder."""

    def __init__(self, mutate: Callable[[Path], None] | None = None, copy: bool = True) -> None:
        self.calls: list[tuple[list[str], dict[str, str]]] = []
        self.mutate = mutate
        self.copy = copy

    def __call__(
        self, cmd: Sequence[str], env: Mapping[str, str], log_path: Path, timeout_s: float | None
    ) -> ProcessResult:
        self.calls.append((list(cmd), dict(env)))
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text("harbor output\n")
        if not self.copy:
            return ProcessResult(returncode=1)
        job_file = Path(cmd[cmd.index("-c") + 1])
        job_dir = job_file.parent / job_file.name.removesuffix(".job.yaml")
        shutil.copytree(CAPTURED_JOB, job_dir)
        if self.mutate is not None:
            self.mutate(next(p for p in job_dir.iterdir() if p.is_dir()))
        return ProcessResult(returncode=0)


@pytest.fixture
def loaded(make_config: MakeConfig) -> LoadedExperiment:
    return load_experiment(make_config(repeats=1, timeout_minutes=30))


def _ctx(loaded: LoadedExperiment) -> RunContext:
    return RunContext(run_id="r1", config=loaded.config, profile=loaded.profile, concurrency=2)


def _executor(process: FakeProcess, **env: str) -> HarborExecutor:
    environ = {"PATH": "/usr/bin", "ANTHROPIC_API_KEY": SECRET, "UNRELATED_TOKEN": "x" * 20, **env}
    return HarborExecutor(harbor_cmd=["harbor"], process=process, environ=environ)


def test_job_config_has_no_secret_values(loaded: LoadedExperiment, tmp_path: Path) -> None:
    trial = expand(loaded.config)[0]
    cfg = _executor(FakeProcess()).job_config(trial, tmp_path, _ctx(loaded))
    agent = cfg["agents"][0]
    assert agent["name"] == "opencode" and agent["model_name"] == "anthropic/model-a"
    assert agent["kwargs"]["version"] == "1.19.6"
    assert agent["override_timeout_sec"] == 1800.0
    assert cfg["job_name"] == trial.trial_id and cfg["n_samples"] == 1
    assert SECRET not in repr(cfg)


def test_args_override_version_pin(make_config: MakeConfig, tmp_path: Path) -> None:
    agents = [{"harness": "opencode", "model": "a/b", "args": {"version": "1.0.0", "x": 1}}]
    loaded = load_experiment(make_config(agents=agents, repeats=1))
    trial = expand(loaded.config)[0]
    kwargs = _executor(FakeProcess()).job_config(trial, tmp_path, _ctx(loaded))["agents"][0][
        "kwargs"
    ]
    assert kwargs == {"version": "1.0.0", "x": 1}


def test_oracle_gets_no_model_or_version(make_config: MakeConfig, tmp_path: Path) -> None:
    loaded = load_experiment(make_config(agents=[{"harness": "oracle", "model": "none"}]))
    trial = expand(loaded.config)[0]
    agent = _executor(FakeProcess()).job_config(trial, tmp_path, _ctx(loaded))["agents"][0]
    assert agent == {"name": "oracle"}


def test_child_env_forwards_only_named_variables(loaded: LoadedExperiment) -> None:
    trial = expand(loaded.config)[0]
    env, missing = _executor(FakeProcess()).child_env(trial)
    assert env["ANTHROPIC_API_KEY"] == SECRET
    assert "UNRELATED_TOKEN" not in env
    assert env["HARBOR_TELEMETRY"] == "0"
    assert missing == []


def test_run_normalises_captured_trial(loaded: LoadedExperiment, tmp_path: Path) -> None:
    process = FakeProcess()
    trials = expand(loaded.config, only="opencode__anthropic-model-a")
    [record] = _executor(process).run(trials, tmp_path, _ctx(loaded))
    tdir = tmp_path / "trials" / trials[0].trial_id
    assert record.status == TrialStatus.SUCCEEDED, record.message
    assert (tdir / "workspace" / "pom.xml").is_file()
    assert (tdir / "logs" / "verifier" / "reward.txt").is_file()
    assert not (tdir / "logs" / "verifier" / "workspace").exists()
    assert (tdir / "logs" / "trial.log").is_file()
    assert record.reward == {"reward": 1.0}
    assert record.harness_version == "1.0.0"
    assert record.duration_s is not None and record.duration_s > 0
    assert record.paths.harbor_trial_dir is not None
    assert (tmp_path / record.paths.harbor_trial_dir / "result.json").is_file()
    cmd, env = process.calls[0]
    assert cmd[:2] == ["harbor", "run"] and "-y" in cmd
    assert env["ANTHROPIC_API_KEY"] == SECRET


def test_secrets_in_harbor_logs_are_masked(loaded: LoadedExperiment, tmp_path: Path) -> None:
    def leak(trial_dir: Path) -> None:
        (trial_dir / "trial.log").write_text(f"key={SECRET}\n")

    trials = expand(loaded.config, only="opencode__anthropic-model-a")
    _executor(FakeProcess(mutate=leak)).run(trials, tmp_path, _ctx(loaded))
    for path in tmp_path.rglob("*"):
        if path.is_file():
            assert SECRET not in path.read_text(errors="ignore"), path


def test_missing_env_is_infra_error_without_harbor(
    loaded: LoadedExperiment, tmp_path: Path
) -> None:
    process = FakeProcess()
    trials = expand(loaded.config, only="goose__openai-model-b")
    [record] = _executor(process).run(trials, tmp_path, _ctx(loaded))
    assert record.status == TrialStatus.INFRA_ERROR
    assert "OPENAI_API_KEY" in (record.message or "")
    assert process.calls == []


def test_no_harbor_output_is_infra_error(loaded: LoadedExperiment, tmp_path: Path) -> None:
    trials = expand(loaded.config, only="opencode__anthropic-model-a")
    [record] = _executor(FakeProcess(copy=False)).run(trials, tmp_path, _ctx(loaded))
    assert record.status == TrialStatus.INFRA_ERROR
    assert "exited with code 1" in (record.message or "")


def _result(**kw: Any) -> dict[str, Any]:
    base: dict[str, Any] = {"verifier_result": {"rewards": {"reward": 1.0}}, "exception_info": None}
    base.update(kw)
    return base


def _exc(name: str) -> dict[str, Any]:
    return {"exception_type": name, "exception_message": "m"}


@pytest.mark.parametrize(
    ("result", "has_ws", "status"),
    [
        (_result(), True, TrialStatus.SUCCEEDED),
        (_result(), False, TrialStatus.VERIFIER_FAILED),
        (_result(verifier_result={"rewards": {"reward": 0.0}}), True, TrialStatus.VERIFIER_FAILED),
        (_result(exception_info=_exc("AgentTimeoutError")), True, TrialStatus.TIMEOUT),
        (_result(exception_info=_exc("VerifierTimeoutError")), True, TrialStatus.VERIFIER_FAILED),
        (
            _result(exception_info=_exc("RewardFileNotFoundError")),
            True,
            TrialStatus.VERIFIER_FAILED,
        ),
        (
            _result(exception_info=_exc("EnvironmentStartTimeoutError")),
            True,
            TrialStatus.INFRA_ERROR,
        ),
        (_result(exception_info=_exc("DockerBuildError")), True, TrialStatus.INFRA_ERROR),
        (_result(exception_info=_exc("AgentSetupTimeoutError")), True, TrialStatus.AGENT_FAILED),
        (_result(exception_info=_exc("NonZeroAgentExitCodeError")), True, TrialStatus.AGENT_FAILED),
        (None, True, TrialStatus.INFRA_ERROR),
    ],
)
def test_classify(
    result: dict[str, Any] | None, has_ws: bool, status: TrialStatus, tmp_path: Path
) -> None:
    ws = tmp_path / "ws"
    if has_ws:
        ws.mkdir()
        (ws / "f").write_text("x")
    assert classify(result, ws)[0] == status
