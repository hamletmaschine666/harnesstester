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
from harnesstester.config.loader import LoadedExperiment
from harnesstester.config.models import AgentSpec
from harnesstester.config.yaml_io import write_yaml
from harnesstester.errors import ExitCode
from harnesstester.evaluators.base import Evaluator, TrialContext
from harnesstester.executors.base import Executor, RunContext
from harnesstester.judges.client import scripted_judge_from_env
from harnesstester.run import layout
from harnesstester.run.records import (
    RunRecord,
    Score,
    ScoreStatus,
    TrialRecord,
    TrialStatus,
    utcnow,
)
from harnesstester.secrets_env import find_secrets, mask_tree, merged_environ, secret_values
from harnesstester.storage.base import ResultSink
from harnesstester.storage.files import FileStore

log = logging.getLogger("harnesstester.run")


@dataclass
class RunResult:
    run_dir: Path
    record: RunRecord
    trials: list[TrialRecord]
    exit_code: ExitCode


@dataclass
class EvaluationSummary:
    scores_written: int = 0
    errors: int = 0
    skipped_existing: int = 0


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
    run_dir, run_id = layout.create_run_dir(config.results_dir, config.name, layout.new_run_id(now))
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
        store.write_run(record)

        ctx = RunContext(
            run_id=run_id,
            config=config,
            profile=loaded.profile,
            concurrency=concurrency or config.concurrency,
        )
        records = executor.run(trials, run_dir, ctx)
        record.harness_versions = harness_versions(executor, config.agents, records)
        for rec in records:
            for sink in all_sinks:
                sink.write_trial(rec)
            record.trials[rec.trial_id] = rec.status
            log.info("trial %s: %s", rec.trial_id, rec.status)
        store.write_run(record)

        summary = EvaluationSummary()
        if evaluate:
            summary = evaluate_trials(loaded, run_dir, records, sinks=all_sinks)
        record.evaluator_errors = summary.errors
        record.finished_at = utcnow()
        store.write_run(record)
        leaks = scrub_secrets(run_dir, [n for a in config.agents for n in a.env])

    failed = any(r.status.failed for r in records) or summary.errors > 0 or bool(leaks)
    return RunResult(
        run_dir=run_dir,
        record=record,
        trials=records,
        exit_code=ExitCode.TRIALS_FAILED if failed else ExitCode.OK,
    )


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
                summary.skipped_existing += 1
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
            summary.errors += errors
            summary.scores_written += len(scores)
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
