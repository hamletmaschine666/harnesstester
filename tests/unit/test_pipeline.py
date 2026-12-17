from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import ClassVar

import pytest
from pydantic import BaseModel

from harnesstester.config.yaml_io import load_yaml
from harnesstester.domain import layout
from harnesstester.domain.records import RunRecord, Score, ScoreStatus, TrialRecord, TrialStatus
from harnesstester.errors import ExitCode
from harnesstester.evaluators.base import Evaluator, EvaluatorServices, TrialContext
from harnesstester.evaluators.registry import register, unregister
from harnesstester.executors.fake import FakeExecutor
from harnesstester.loading.experiment import LoadedExperiment, load_experiment
from harnesstester.run.pipeline import RunResult, evaluate_run, run_evaluation, run_experiment
from harnesstester.run.plan import plan_evaluation
from harnesstester.run.services import EvaluationRequest, RunRequest, Services
from harnesstester.storage.files import FileStore
from harnesstester.storage.jsonio import read_model, read_models
from tests.conftest import FIXTURES
from tests.unit.fakes import fake_services

SERVICES = Services(fake_services())

MakeConfig = Callable[..., Path]
FAKE = [{"type": "fake"}]


def _run(
    make_config: MakeConfig, executor: FakeExecutor | None = None, **overrides: object
) -> tuple[LoadedExperiment, RunResult]:
    overrides.setdefault("evaluators", FAKE)
    loaded = load_experiment(make_config(**overrides), harnesses=None)
    request = RunRequest(now=datetime(2026, 12, 3, 14, 5, tzinfo=UTC))
    return loaded, run_experiment(loaded, request, executor or FakeExecutor(), SERVICES)


def test_ac_m0_5_layout_and_records_validate(make_config: MakeConfig, workdir: Path) -> None:
    _, result = _run(make_config)
    run_dir = result.run_dir
    assert run_dir == workdir / "results" / "exp" / "2026-12-03T14-05-00Z"
    assert result.exit_code == ExitCode.OK
    assert (run_dir / layout.RESOLVED_CONFIG).is_file()
    assert (run_dir / layout.RUN_LOG).is_file()
    run = read_model(RunRecord, run_dir / layout.RUN_RECORD)
    assert len(run.trials) == 6
    assert set(run.trials.values()) == {TrialStatus.SUCCEEDED}
    assert run.finished_at is not None

    for trial_id in run.trials:
        tdir = run_dir / "trials" / trial_id
        record = read_model(TrialRecord, tdir / "trial.json")
        assert record.trial_id == trial_id
        assert (run_dir / record.paths.workspace).is_dir()
        assert (run_dir / record.paths.trajectory).is_file()
        assert (run_dir / record.paths.logs).is_dir()
        scores = read_models(Score, tdir / "scores" / "fake.json")
        assert {s.metric for s in scores} == {"fake_value", "fake_label"}
        assert all(s.trial_id == trial_id and s.evaluator == "fake" for s in scores)
        assert (tdir / "artifacts" / "fake" / "fake.txt").is_file()


def test_failing_evaluator_gives_error_score_and_run_continues(make_config: MakeConfig) -> None:
    bad = "opencode__anthropic-model-a__r2"
    evs = [{"type": "fake", "settings": {"fail_trials": [bad]}}, {"type": "fake", "name": "f2"}]
    _, result = _run(make_config, evaluators=evs)
    assert result.exit_code == ExitCode.TRIALS_FAILED
    assert result.record.evaluator_errors == 1
    store = FileStore(result.run_dir)
    failed = store.read_scores(bad)
    assert failed["fake"][0].status == ScoreStatus.ERROR
    assert "fake failure" in (failed["fake"][0].message or "")
    assert failed["f2"][0].status == ScoreStatus.OK  # next evaluator still ran
    other = store.read_scores("goose__openai-model-b__r1")
    assert other["fake"][0].status == ScoreStatus.OK


def test_not_implemented_evaluator_is_error_score(make_config: MakeConfig) -> None:
    class Unfinished(Evaluator):
        type: ClassVar[str] = "unfinished_test"
        version: ClassVar[str] = "0"

        def evaluate(self, ctx: TrialContext, settings: BaseModel) -> list[Score]:
            raise NotImplementedError("not implemented yet")

    register(Unfinished)
    try:
        _, result = _run(make_config, evaluators=[{"type": "unfinished_test"}], repeats=1)
    finally:
        unregister("unfinished_test")
    scores = FileStore(result.run_dir).read_scores("goose__openai-model-b__r1")
    assert scores["unfinished_test"][0].status == ScoreStatus.ERROR
    assert "not implemented" in (scores["unfinished_test"][0].message or "")
    assert result.exit_code == ExitCode.TRIALS_FAILED


def test_failed_trial_recorded_and_skipped_by_evaluators(make_config: MakeConfig) -> None:
    bad = "goose__openai-model-b__r3"
    _, result = _run(make_config, FakeExecutor({bad: TrialStatus.AGENT_FAILED}))
    assert result.exit_code == ExitCode.TRIALS_FAILED
    assert result.record.trials[bad] == TrialStatus.AGENT_FAILED
    store = FileStore(result.run_dir)
    assert store.read_trial(bad).status == TrialStatus.AGENT_FAILED
    assert store.read_scores(bad)["fake"][0].status == ScoreStatus.SKIPPED
    assert len(store.list_trials()) == 6


def test_no_eval_writes_no_scores(make_config: MakeConfig) -> None:
    loaded = load_experiment(make_config(evaluators=FAKE), harnesses=None)
    result = run_experiment(loaded, RunRequest(evaluate=False), FakeExecutor(), SERVICES)
    assert all(FileStore(result.run_dir).read_scores(t.trial_id) == {} for t in result.trials)


def test_only_runs_one_agent(make_config: MakeConfig) -> None:
    loaded = load_experiment(make_config(evaluators=FAKE), harnesses=None)
    result = run_experiment(
        loaded, RunRequest(only="goose__openai-model-b"), FakeExecutor(), SERVICES
    )
    assert len(result.trials) == 3


def test_run_id_clash_gets_suffix(make_config: MakeConfig) -> None:
    _, first = _run(make_config)
    _, second = _run(make_config)
    assert second.run_dir.name == first.run_dir.name + "-2"


def test_secrets_never_written(make_config: MakeConfig, monkeypatch: pytest.MonkeyPatch) -> None:
    secret = "sk-test-SECRET-VALUE-123"
    monkeypatch.setenv("ANTHROPIC_API_KEY", secret)
    _, result = _run(make_config)
    for path in result.run_dir.rglob("*"):
        if path.is_file():
            assert secret not in path.read_text(encoding="utf-8", errors="ignore"), path
    resolved = load_yaml(result.run_dir / layout.RESOLVED_CONFIG).data
    assert resolved["agents"][0]["env"] == ["ANTHROPIC_API_KEY"]


def test_sample_dir_is_copied(make_config: MakeConfig) -> None:
    sample = FIXTURES / "normalised_trial_sample"
    _, result = _run(make_config, FakeExecutor(sample_dir=sample), repeats=1)
    tdir = result.run_dir / "trials" / "goose__openai-model-b__r1"
    assert (tdir / "workspace" / "pom.xml").is_file()
    assert json.loads((tdir / "trajectory.json").read_text())["schema_version"] == "ATIF-v1.2"


def test_evaluate_trials_skips_existing_unless_forced(make_config: MakeConfig) -> None:
    _, result = _run(make_config, repeats=1)
    out = evaluate_run(EvaluationRequest(result.run_dir), SERVICES)
    assert out.summary.skipped_existing == 2 and out.summary.scores_written == 0
    out = evaluate_run(EvaluationRequest(result.run_dir, force=True), SERVICES)
    assert out.summary.scores_written == 4


def test_run_evaluation_writes_planned_jobs_to_every_sink(make_config: MakeConfig) -> None:
    loaded, result = _run(make_config, repeats=1)
    plan = plan_evaluation(result.trials, loaded.config.evaluators)
    sink = FileStore(result.run_dir)
    summary = run_evaluation(loaded, result.run_dir, plan, Services(fake_services(), [sink]))
    assert (summary.scores_written, summary.errors, summary.skipped_existing) == (4, 0, 0)


def test_evaluator_preflight_fails_before_agents_run(make_config: MakeConfig) -> None:
    from harnesstester.errors import InfraError

    @register
    class NeedsService(Evaluator):
        type = "needs_service_test"
        version = "0"

        def preflight(self, settings: BaseModel, services: EvaluatorServices) -> None:
            raise InfraError("service down")

        def evaluate(self, ctx: TrialContext, settings: BaseModel) -> list[Score]:
            raise AssertionError("unreachable")

    try:
        loaded = load_experiment(
            make_config(evaluators=[{"type": "needs_service_test"}]), harnesses=None
        )
        executor = FakeExecutor()
        with pytest.raises(InfraError, match="service down"):
            run_experiment(loaded, RunRequest(), executor, SERVICES)
        assert not (loaded.config.results_dir / loaded.config.name).exists()
        run_experiment(loaded, RunRequest(evaluate=False), executor, SERVICES)  # --no-eval
    finally:
        unregister("needs_service_test")


def test_evaluate_run_with_newer_config(make_config: MakeConfig) -> None:
    loaded = load_experiment(make_config(evaluators=FAKE), harnesses=None)
    result = run_experiment(loaded, RunRequest(), FakeExecutor(), SERVICES)
    newer = make_config(
        filename="newer.yaml", evaluators=[*FAKE, {"type": "fake", "name": "second"}]
    )
    now = datetime(2026, 12, 11, 9, 0, tzinfo=UTC)
    request = EvaluationRequest(result.run_dir, config=newer, only_evaluators=["second"], now=now)
    out = evaluate_run(request, SERVICES)
    assert out.summary.scores_written == 12  # 6 trials x 2 fake scores, only the new evaluator
    assert out.summary.skipped_existing == 0
    assert (result.run_dir / "experiment.resolved.eval-20261211T090000Z.yaml").is_file()
    for trial in FileStore(result.run_dir).list_trials():
        assert FileStore(result.run_dir).has_scores(trial.trial_id, "second")
    with pytest.raises(ValueError, match="unknown evaluator"):
        evaluate_run(EvaluationRequest(result.run_dir, only_evaluators=["second"]), SERVICES)
