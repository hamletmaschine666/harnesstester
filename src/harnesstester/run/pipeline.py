"""Run pipeline: create run folder, execute trials, evaluate, persist (component "Run pipeline").

A failing trial or evaluator never aborts the run (NFR-6): failed trials keep their failure
status, failing evaluators leave an error score (FR-EVAL-5), and the exit code becomes 2.
"""

from __future__ import annotations

import logging
import subprocess
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ValidationError

from harnesstester import __version__, evaluators
from harnesstester.config.expand import expand
from harnesstester.config.models import AgentSpec
from harnesstester.config.yaml_io import load_yaml, write_yaml
from harnesstester.domain import layout
from harnesstester.domain.records import (
    RunRecord,
    Score,
    ScoreStatus,
    TrialRecord,
    TrialStatus,
    finished,
    utcnow,
    with_evaluator_errors,
    with_trials,
)
from harnesstester.errors import ExitCode
from harnesstester.evaluators.base import Evaluator, TrialContext
from harnesstester.executors.base import Executor, RunContext
from harnesstester.judges.client import scripted_judge_from_env
from harnesstester.loading.experiment import LoadedExperiment, load_experiment
from harnesstester.profiles.models import ToolchainProfile
from harnesstester.secrets_env import find_secrets, mask_tree, merged_environ, secret_values
from harnesstester.storage.base import ResultSink
from harnesstester.storage.files import FileStore, create_run_dir

log = logging.getLogger("harnesstester.run")


@dataclass(frozen=True)
class RunResult:
    run_dir: Path
    record: RunRecord
    trials: list[TrialRecord]
    exit_code: ExitCode


@dataclass(frozen=True)
class EvaluationSummary:
    scores_written: int = 0
    errors: int = 0
    skipped_existing: int = 0

    def __add__(self, other: EvaluationSummary) -> EvaluationSummary:
        return EvaluationSummary(
            self.scores_written + other.scores_written,
            self.errors + other.errors,
            self.skipped_existing + other.skipped_existing,
        )


def git_commit() -> str | None:
    """Commit of the tool's source checkout, best effort (NFR-1)."""
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=Path(__file__).parent,
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() or None


@contextmanager
def run_log(run_dir: Path) -> Iterator[None]:
    """Attach a per-run log file to the package logger for the duration of a run (NFR-5)."""
    handler = logging.FileHandler(run_dir / layout.RUN_LOG, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    handler.setLevel(logging.DEBUG)
    root = logging.getLogger("harnesstester")
    previous = root.level
    root.addHandler(handler)
    if root.level == logging.NOTSET or root.level > logging.INFO:
        root.setLevel(logging.INFO)
    try:
        yield
    finally:
        root.removeHandler(handler)
        root.setLevel(previous)
        handler.close()


def harness_versions(
    executor: Executor, agents: Sequence[AgentSpec], records: Sequence[TrialRecord]
) -> dict[str, dict[str, str | None]]:
    """Pinned and installed harness CLI versions per harness (FR-RUN-10)."""
    out: dict[str, dict[str, str | None]] = {}
    for agent in agents:
        installed = sorted(
            {
                r.harness_version
                for r in records
                if r.agent.harness == agent.harness and r.harness_version
            }
        )
        out[agent.harness] = {
            "pinned": executor.pinned_version(agent.harness, agent.args),
            "installed": ", ".join(installed) or None,
        }
    return out


def scrub_secrets(run_dir: Path, env_names: Sequence[str]) -> list[Path]:
    """Mask known secret values in the run tree, then verify none remain (NFR-3, AC-M1-5)."""
    environ = merged_environ()
    values = secret_values(env_names, environ)
    mask_tree(run_dir, values)
    leaks = find_secrets(run_dir, values)
    for path in leaks:
        log.error("secret value still present in %s", path)
    return leaks


def run_experiment(
    loaded: LoadedExperiment,
    executor: Executor,
    *,
    evaluate: bool = True,
    only: str | None = None,
    concurrency: int | None = None,
    sinks: Sequence[ResultSink] = (),
    now: datetime | None = None,
) -> RunResult:
    config = loaded.config
    executor.preflight()  # raises InfraError before anything is written (exit code 3)
    if evaluate:
        preflight_evaluators(loaded)
    run_dir, run_id = create_run_dir(
        config.results_dir, config.name, layout.new_run_id(now or utcnow())
    )
    store = FileStore(run_dir)
    all_sinks: list[ResultSink] = [store, *sinks]

    with run_log(run_dir):
        write_yaml(loaded.resolved_dict(), run_dir / layout.RESOLVED_CONFIG)
        write_yaml(loaded.profile.model_dump(mode="json"), run_dir / layout.RESOLVED_PROFILE)
        trials = expand(config, only=only)
        log.info("run %s: %d trials, executor %s", run_id, len(trials), executor.name)
        record = RunRecord(
            run_id=run_id,
            experiment=config.name,
            profile=loaded.profile.name,
            tool_version=__version__,
            git_commit=git_commit(),
            harbor_version=executor.version(),
            executor=executor.name,
            started_at=utcnow(),
            trials={t.trial_id: TrialStatus.PENDING for t in trials},
        )
        _write_run(all_sinks, record)

        ctx = RunContext(
            run_id=run_id,
            config=config,
            profile=loaded.profile,
            concurrency=concurrency or config.concurrency,
        )
        records = executor.run(trials, run_dir, ctx)
        for rec in records:
            for sink in all_sinks:
                sink.write_trial(rec)
            log.info("trial %s: %s", rec.trial_id, rec.status)
        record = with_trials(record, records, harness_versions(executor, config.agents, records))
        _write_run(all_sinks, record)

        summary = EvaluationSummary()
        if evaluate:
            summary = evaluate_trials(loaded, run_dir, records, sinks=all_sinks)
        record = finished(record, summary.errors, utcnow())
        _write_run(all_sinks, record)
        leaks = scrub_secrets(run_dir, [n for a in config.agents for n in a.env])

    failed = any(r.status.failed for r in records) or summary.errors > 0 or bool(leaks)
    return RunResult(
        run_dir=run_dir,
        record=record,
        trials=records,
        exit_code=ExitCode.TRIALS_FAILED if failed else ExitCode.OK,
    )


def _write_run(sinks: Sequence[ResultSink], record: RunRecord) -> None:
    for sink in sinks:
        sink.write_run(record)


def preflight_evaluators(
    loaded: LoadedExperiment, only_evaluators: Sequence[str] | None = None
) -> None:
    """Let evaluators check their services (e.g. SonarQube) before any agent runs."""
    for spec in loaded.config.evaluators:
        name = spec.instance_name
        if only_evaluators is None or name in only_evaluators:
            evaluators.get(spec.type)(name).preflight(loaded.settings[name])


def evaluate_trials(
    loaded: LoadedExperiment,
    run_dir: Path,
    trials: Sequence[TrialRecord],
    *,
    only_evaluators: Sequence[str] | None = None,
    force: bool = True,
    sinks: Sequence[ResultSink] | None = None,
    judge_client: Any = None,
) -> EvaluationSummary:
    """Run the configured evaluators, in config order, on each trial (FR-EVAL-7 building block).

    With ``force=False`` an evaluator is skipped on trials that already have its scores file.
    """
    run_dir = run_dir.resolve()
    if judge_client is None:
        judge_client = scripted_judge_from_env()
    store = FileStore(run_dir)
    out_sinks: Sequence[ResultSink] = sinks if sinks is not None else [store]
    summary = EvaluationSummary()
    for trial in trials:
        for spec in loaded.config.evaluators:
            name = spec.instance_name
            if only_evaluators is not None and name not in only_evaluators:
                continue
            if not force and store.has_scores(trial.trial_id, name):
                summary += EvaluationSummary(skipped_existing=1)
                continue
            evaluator = evaluators.get(spec.type)(name)
            ctx = TrialContext(
                trial=trial,
                run_dir=run_dir,
                task_dir=loaded.config.task,
                profile=loaded.profile,
                evaluator_name=name,
                judge_client=judge_client,
            )
            scores = _evaluate_one(evaluator, ctx, loaded.settings[name])
            errors = sum(1 for s in scores if s.status == ScoreStatus.ERROR)
            summary += EvaluationSummary(scores_written=len(scores), errors=errors)
            for sink in out_sinks:
                sink.write_scores(trial.trial_id, name, scores)
            log.info(
                "evaluator %s on %s: %d scores%s",
                name,
                trial.trial_id,
                len(scores),
                f", {errors} error(s)" if errors else "",
            )
    return summary


def _evaluate_one(evaluator: Evaluator, ctx: TrialContext, settings: BaseModel) -> list[Score]:
    if evaluator.requires_workspace and not ctx.workspace.is_dir():
        return [
            evaluator.status_score(
                ctx.trial_id,
                ScoreStatus.SKIPPED,
                f"no workspace (trial status {ctx.trial.status})",
            )
        ]
    try:
        scores = evaluator.evaluate(ctx, settings)
        checked = [Score.model_validate(s.model_dump()) for s in scores]
    except Exception as exc:  # any evaluator failure becomes an error score (FR-EVAL-5)
        log.warning("evaluator %s failed on %s: %s", evaluator.name, ctx.trial_id, exc)
        message = f"{type(exc).__name__}: {exc}"
        if isinstance(exc, ValidationError):
            message = f"evaluator returned an invalid score: {exc}"
        return [evaluator.status_score(ctx.trial_id, ScoreStatus.ERROR, message)]
    if not checked:
        return [evaluator.status_score(ctx.trial_id, ScoreStatus.SKIPPED, "no scores produced")]
    return checked


def load_run(run_dir: Path, config: Path | None = None) -> LoadedExperiment:
    """The experiment of a run folder: its own resolved config and profile snapshot (NFR-1).

    With ``config`` the evaluator list comes from that (newer) experiment file instead; the
    profile stays the run's snapshot, so the trials are judged with the toolchain they ran with.
    """
    run_dir = run_dir.resolve()
    profile_file = run_dir / layout.RESOLVED_PROFILE
    profile = (
        ToolchainProfile.model_validate(load_yaml(profile_file).data)
        if profile_file.is_file()
        else None
    )
    path = config if config is not None else run_dir / layout.RESOLVED_CONFIG
    return load_experiment(path, harnesses=None, profile=profile)


@dataclass(frozen=True)
class EvaluateResult:
    summary: EvaluationSummary
    record: RunRecord
    exit_code: ExitCode


def evaluate_run(
    run_dir: Path,
    *,
    config: Path | None = None,
    only_evaluators: Sequence[str] | None = None,
    only_trials: Sequence[str] | None = None,
    force: bool = False,
    sinks: Sequence[ResultSink] = (),
    now: datetime | None = None,
) -> EvaluateResult:
    """Re-run evaluators on an existing run without running agents (FR-EVAL-7, AC-M1-3).

    Raises ``ValueError`` for unknown evaluator names or trial IDs, ``ConfigError`` for an
    invalid config and ``InfraError`` when a service an evaluator needs is down.
    """
    run_dir = run_dir.resolve()
    loaded = load_run(run_dir, config)
    names = [e.instance_name for e in loaded.config.evaluators]
    unknown = sorted(set(only_evaluators or ()) - set(names))
    if unknown:
        raise ValueError(f"unknown evaluator(s) {unknown}; the config has {names}")
    store = FileStore(run_dir)
    trials = store.list_trials()
    if only_trials:
        missing = sorted(set(only_trials) - {t.trial_id for t in trials})
        if missing:
            raise ValueError(f"unknown trial(s) {missing}")
        trials = [t for t in trials if t.trial_id in only_trials]
    preflight_evaluators(loaded, only_evaluators)

    all_sinks: list[ResultSink] = [store, *sinks]
    record = store.read_run()
    with run_log(run_dir):
        log.info(
            "evaluate %s: %d trials, evaluators %s",
            record.run_id,
            len(trials),
            list(only_evaluators or names),
        )
        _write_run(sinks, record)
        summary = evaluate_trials(
            loaded, run_dir, trials, only_evaluators=only_evaluators, force=force, sinks=all_sinks
        )
        if config is not None and summary.scores_written:
            # keep the config these scores came from next to the original (M1 plan §10 Q8)
            stamp = (now or utcnow()).strftime("%Y%m%dT%H%M%SZ")
            write_yaml(loaded.resolved_dict(), run_dir / f"experiment.resolved.eval-{stamp}.yaml")
        record = with_evaluator_errors(record, count_error_scores(store))
        _write_run(all_sinks, record)
        leaks = scrub_secrets(run_dir, [n for a in loaded.config.agents for n in a.env])
    failed = summary.errors > 0 or bool(leaks)
    return EvaluateResult(summary, record, ExitCode.TRIALS_FAILED if failed else ExitCode.OK)


def count_error_scores(store: FileStore) -> int:
    return sum(
        1
        for t in store.list_trials()
        for scores in store.read_scores(t.trial_id).values()
        for s in scores
        if s.status == ScoreStatus.ERROR
    )


def sync_run(run_dir: Path, sinks: Sequence[ResultSink]) -> tuple[int, int]:
    """Push a run's JSON documents to other sinks again; returns (trials, scores) pushed."""
    store = FileStore(run_dir.resolve())
    _write_run(sinks, store.read_run())
    n_trials = n_scores = 0
    for trial in store.list_trials():
        for sink in sinks:
            sink.write_trial(trial)
        n_trials += 1
        for evaluator, scores in store.read_scores(trial.trial_id).items():
            for sink in sinks:
                sink.write_scores(trial.trial_id, evaluator, scores)
            n_scores += len(scores)
    return n_trials, n_scores
