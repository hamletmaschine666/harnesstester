"""Run pipeline: create run folder, execute trials, evaluate, persist (component "Run pipeline").

A failing trial or evaluator never aborts the run (NFR-6): failed trials keep their failure
status, failing evaluators leave an error score (FR-EVAL-5), and the exit code becomes 2.
"""

from __future__ import annotations

import logging
import subprocess
from collections.abc import Collection, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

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
from harnesstester.loading.experiment import LoadedExperiment, load_experiment
from harnesstester.profiles.models import ToolchainProfile
from harnesstester.run.plan import EvalJob, EvaluationPlan, plan_evaluation, unknown_names
from harnesstester.run.services import EvaluationRequest, RunRequest, Services
from harnesstester.secrets_env import find_secrets, mask_tree, secret_values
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


def scrub_secrets(
    run_dir: Path, env_names: Sequence[str], environ: Mapping[str, str]
) -> list[Path]:
    """Mask known secret values in the run tree, then verify none remain (NFR-3, AC-M1-5)."""
    values = secret_values(env_names, environ)
    mask_tree(run_dir, values)
    leaks = find_secrets(run_dir, values)
    for path in leaks:
        log.error("secret value still present in %s", path)
    return leaks


def _agent_env_names(loaded: LoadedExperiment) -> list[str]:
    return [n for a in loaded.config.agents for n in a.env]


def run_experiment(
    loaded: LoadedExperiment, request: RunRequest, executor: Executor, services: Services
) -> RunResult:
    """Create a run folder, execute all trials, then evaluate them unless the request says not.

    Raises ``InfraError`` (exit 3) from the preflight checks, before anything is written.
    """
    config = loaded.config
    executor.preflight()
    if request.evaluate:
        preflight_evaluators(loaded, services)
    run_id = layout.new_run_id(request.now or utcnow())
    run_dir, run_id = create_run_dir(config.results_dir, config.name, run_id)
    sinks: list[ResultSink] = [FileStore(run_dir), *services.sinks]

    with run_log(run_dir):
        write_yaml(loaded.resolved_dict(), run_dir / layout.RESOLVED_CONFIG)
        write_yaml(loaded.profile.model_dump(mode="json"), run_dir / layout.RESOLVED_PROFILE)
        trials = expand(config, only=request.only)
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
        _write_run(sinks, record)

        ctx = RunContext(
            run_id=run_id,
            config=config,
            profile=loaded.profile,
            concurrency=request.concurrency or config.concurrency,
        )
        records = executor.run(trials, run_dir, ctx)
        for rec in records:
            for sink in sinks:
                sink.write_trial(rec)
            log.info("trial %s: %s", rec.trial_id, rec.status)
        record = with_trials(record, records, harness_versions(executor, config.agents, records))
        _write_run(sinks, record)

        summary = EvaluationSummary()
        if request.evaluate:
            plan = plan_evaluation(records, config.evaluators)
            summary = run_evaluation(loaded, run_dir, plan, _with_sinks(services, sinks))
        record = finished(record, summary.errors, utcnow())
        _write_run(sinks, record)
        leaks = scrub_secrets(run_dir, _agent_env_names(loaded), services.environ)

    failed = any(r.status.failed for r in records) or summary.errors > 0 or bool(leaks)
    return RunResult(
        run_dir=run_dir,
        record=record,
        trials=records,
        exit_code=ExitCode.TRIALS_FAILED if failed else ExitCode.OK,
    )


def _with_sinks(services: Services, sinks: Sequence[ResultSink]) -> Services:
    return Services(services.evaluators, tuple(sinks), services.environ)


def _write_run(sinks: Sequence[ResultSink], record: RunRecord) -> None:
    for sink in sinks:
        sink.write_run(record)


def preflight_evaluators(
    loaded: LoadedExperiment, services: Services, only: Collection[str] | None = None
) -> None:
    """Let evaluators check their services (e.g. SonarQube) before any agent runs."""
    for spec in loaded.config.evaluators:
        name = spec.instance_name
        if only is None or name in only:
            evaluators.get(spec.type)(name).preflight(loaded.settings[name], services.evaluators)


def run_evaluation(
    loaded: LoadedExperiment, run_dir: Path, plan: EvaluationPlan, services: Services
) -> EvaluationSummary:
    """Run the planned jobs in order and send each job's scores to every sink.

    ``services.sinks`` are all sinks, the file store included.
    """
    run_dir = run_dir.resolve()
    summary = EvaluationSummary(skipped_existing=plan.skipped_existing)
    for job in plan.jobs:
        scores = _run_job(loaded, run_dir, job, services)
        for sink in services.sinks:
            sink.write_scores(job.trial, job.name, scores)
        errors = sum(1 for s in scores if s.status == ScoreStatus.ERROR)
        summary += EvaluationSummary(scores_written=len(scores), errors=errors)
        note = f", {errors} error(s)" if errors else ""
        log.info("evaluator %s on %s: %d scores%s", job.name, job.trial.trial_id, len(scores), note)
    return summary


def _run_job(
    loaded: LoadedExperiment, run_dir: Path, job: EvalJob, services: Services
) -> list[Score]:
    evaluator = evaluators.get(job.evaluator.type)(job.name)
    ctx = TrialContext(
        trial=job.trial,
        run_dir=run_dir,
        task_dir=loaded.config.task,
        profile=loaded.profile,
        evaluator_name=job.name,
        services=services.evaluators,
    )
    return _evaluate_one(evaluator, ctx, loaded.settings[job.name])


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


def select_trials(trials: Sequence[TrialRecord], only: Collection[str] | None) -> list[TrialRecord]:
    """``trials`` limited to ``only``; ``ValueError`` names trial IDs that do not exist."""
    if not only:
        return list(trials)
    missing = unknown_names(only, [t.trial_id for t in trials])
    if missing:
        raise ValueError(f"unknown trial(s) {missing}")
    return [t for t in trials if t.trial_id in only]


def scored_pairs(
    store: FileStore, trials: Sequence[TrialRecord], names: Sequence[str]
) -> set[tuple[str, str]]:
    """``(trial_id, evaluator)`` pairs that already have a scores file."""
    return {(t.trial_id, n) for t in trials for n in names if store.has_scores(t.trial_id, n)}


def evaluate_run(request: EvaluationRequest, services: Services) -> EvaluateResult:
    """Re-run evaluators on an existing run without running agents (FR-EVAL-7, AC-M1-3).

    Raises ``ValueError`` for unknown evaluator names or trial IDs, ``ConfigError`` for an
    invalid config and ``InfraError`` when a service an evaluator needs is down.
    """
    run_dir = request.run_dir.resolve()
    loaded = load_run(run_dir, request.config)
    names = [e.instance_name for e in loaded.config.evaluators]
    unknown = unknown_names(request.only_evaluators, names)
    if unknown:
        raise ValueError(f"unknown evaluator(s) {unknown}; the config has {names}")
    store = FileStore(run_dir)
    trials = select_trials(store.list_trials(), request.only_trials)
    preflight_evaluators(loaded, services, request.only_evaluators)
    scored = set() if request.force else scored_pairs(store, trials, names)
    plan = plan_evaluation(trials, loaded.config.evaluators, request.only_evaluators, scored)

    record = store.read_run()
    with run_log(run_dir):
        log.info(
            "evaluate %s: %d trials, evaluators %s",
            record.run_id,
            len(trials),
            list(request.only_evaluators or names),
        )
        _write_run(services.sinks, record)
        summary = run_evaluation(
            loaded, run_dir, plan, _with_sinks(services, [store, *services.sinks])
        )
        if request.config is not None and summary.scores_written:
            # keep the config these scores came from next to the original (M1 plan §10 Q8)
            stamp = (request.now or utcnow()).strftime("%Y%m%dT%H%M%SZ")
            write_yaml(loaded.resolved_dict(), run_dir / f"experiment.resolved.eval-{stamp}.yaml")
        record = with_evaluator_errors(record, count_error_scores(store))
        for sink in [store, *services.sinks]:
            sink.write_run(record)
        leaks = scrub_secrets(run_dir, _agent_env_names(loaded), services.environ)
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
                sink.write_scores(trial, evaluator, scores)
            n_scores += len(scores)
    return n_trials, n_scores
