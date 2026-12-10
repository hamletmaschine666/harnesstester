"""``harnesstester`` command-line interface (spec section 3.1)."""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Annotated, NoReturn

import typer

from harnesstester import __version__
from harnesstester.config.expand import expand, judges_per_trial
from harnesstester.config.loader import LoadedExperiment, load_experiment
from harnesstester.errors import ConfigError, ExitCode, InfraError
from harnesstester.executors.base import Executor
from harnesstester.executors.fake import FakeExecutor
from harnesstester.executors.harbor import HarborExecutor

app = typer.Typer(
    name="harnesstester",
    help="Run one coding task across agent harnesses x models via Harbor and score the results.",
    no_args_is_help=True,
    add_completion=False,
)

EXECUTORS: dict[str, type[Executor]] = {"harbor": HarborExecutor, "fake": FakeExecutor}
CONFIRM_ENV = "HARNESSTESTER_CONFIRM_TRIALS"
DEFAULT_CONFIRM_TRIALS = 6
"""Ask before running more trials than this unless --yes (NFR-7)."""

ExperimentArg = Annotated[
    Path,
    typer.Argument(help="Experiment config (YAML).", exists=True, dir_okay=False, readable=True),
]
RunDirArg = Annotated[Path, typer.Argument(help="Run folder, e.g. results/<experiment>/<run-id>.")]
ProfilesDirOpt = Annotated[
    Path | None,
    typer.Option(
        "--profiles-dir",
        help="Profiles folder. Default: $HARNESSTESTER_PROFILES_DIR, else the nearest "
        "profiles/ above the config file.",
        file_okay=False,
    ),
]


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"harnesstester {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    verbose: Annotated[bool, typer.Option("--verbose", "-v", help="Debug logging.")] = False,
    version: Annotated[
        bool,
        typer.Option("--version", callback=_version_callback, is_eager=True, help="Show version."),
    ] = False,
) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )


def _exit(code: ExitCode) -> NoReturn:
    raise typer.Exit(int(code))


def _load(
    path: Path, profiles_dir: Path | None, executor: type[Executor] = HarborExecutor
) -> LoadedExperiment:
    try:
        loaded = load_experiment(
            path, profiles_dir=profiles_dir, harnesses=executor.SUPPORTED_HARNESSES
        )
    except ConfigError as exc:
        for err in exc.errors:
            typer.echo(err.format(), err=True)
        typer.echo(f"{len(exc.errors)} error(s) in {path}", err=True)
        _exit(ExitCode.VALIDATION_ERROR)
    for warning in loaded.warnings:
        typer.echo(f"warning: {warning.format()}", err=True)
    return loaded


def _not_implemented(command: str) -> NoReturn:
    typer.echo(f"'{command}' is not implemented yet (milestone M1).", err=True)
    _exit(ExitCode.VALIDATION_ERROR)


def _print_plan(loaded: LoadedExperiment, only: str | None = None) -> None:
    config = loaded.config
    trials = expand(config, only=only)
    judges = judges_per_trial(config)
    rows = [("trial_id", "harness", "model", "repeat")] + [
        (t.trial_id, t.agent.harness, t.agent.model, str(t.repeat)) for t in trials
    ]
    widths = [max(len(r[i]) for r in rows) for i in range(4)]
    for i, row in enumerate(rows):
        typer.echo("  ".join(cell.ljust(w) for cell, w in zip(row, widths, strict=True)).rstrip())
        if i == 0:
            typer.echo("  ".join("-" * w for w in widths))
    typer.echo("")
    typer.echo(f"Experiment:  {config.name} (profile {loaded.profile.name})")
    typer.echo(f"Agents:      {len({t.agent.slug for t in trials})} x repeats {config.repeats}")
    typer.echo(f"Trials:      {len(trials)}")
    typer.echo(f"Judge calls: {len(trials) * judges} ({len(trials)} trials x {judges} judges)")


@app.command()
def validate(experiment: ExperimentArg, profiles_dir: ProfilesDirOpt = None) -> None:
    """Load and validate a config; print errors with file and field."""
    loaded = _load(experiment, profiles_dir)
    trials = expand(loaded.config)
    typer.echo(
        f"OK: {loaded.config.name} - profile {loaded.profile.name}, "
        f"{len(loaded.config.agents)} agents, {len(trials)} trials, "
        f"{len(loaded.config.evaluators)} evaluators"
    )


@app.command()
def plan(experiment: ExperimentArg, profiles_dir: ProfilesDirOpt = None) -> None:
    """Print the expanded trial list without running anything."""
    _print_plan(_load(experiment, profiles_dir))


@app.command()
def run(
    experiment: ExperimentArg,
    concurrency: Annotated[
        int | None, typer.Option(min=1, help="Trials at the same time (default: config).")
    ] = None,
    only: Annotated[
        str | None, typer.Option(help="Run one agent spec only: <harness>__<model-slug>.")
    ] = None,
    no_eval: Annotated[bool, typer.Option("--no-eval", help="Skip evaluators.")] = False,
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Print the plan only.")] = False,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Do not ask for confirmation.")] = False,
    executor: Annotated[
        str, typer.Option(hidden=True, help="Executor backend (harbor|fake).")
    ] = "harbor",
    profiles_dir: ProfilesDirOpt = None,
) -> None:
    """Create a run folder, execute all trials, then run evaluators unless --no-eval."""
    from harnesstester.run.pipeline import run_experiment

    executor_cls = EXECUTORS.get(executor)
    if executor_cls is None:
        typer.echo(f"unknown executor '{executor}' (known: {', '.join(EXECUTORS)})", err=True)
        _exit(ExitCode.VALIDATION_ERROR)
    loaded = _load(experiment, profiles_dir, executor_cls)
    if only is not None and not expand(loaded.config, only=only):
        slugs = ", ".join(a.slug for a in loaded.config.agents)
        typer.echo(f"--only '{only}' matches no agent (agents: {slugs})", err=True)
        _exit(ExitCode.VALIDATION_ERROR)
    if dry_run:
        _print_plan(loaded, only=only)
        return
    trials = expand(loaded.config, only=only)
    threshold = int(os.environ.get(CONFIRM_ENV, DEFAULT_CONFIRM_TRIALS))
    if len(trials) > threshold and not yes:
        judges = judges_per_trial(loaded.config)
        typer.confirm(f"Run {len(trials)} trials ({len(trials) * judges} judge calls)?", abort=True)
    try:
        result = run_experiment(
            loaded, executor_cls(), evaluate=not no_eval, only=only, concurrency=concurrency
        )
    except InfraError as exc:
        typer.echo(f"infrastructure error: {exc}", err=True)
        _exit(ExitCode.INFRA_ERROR)
    failed = [t.trial_id for t in result.trials if t.status.failed]
    typer.echo(f"Run folder: {result.run_dir}")
    typer.echo(
        f"Trials: {len(result.trials)} ({len(failed)} failed), "
        f"evaluator errors: {result.record.evaluator_errors}"
    )
    _exit(result.exit_code)


@app.command()
def evaluate(
    run_dir: RunDirArg,
    evaluator: Annotated[
        list[str] | None, typer.Option("--evaluator", help="Evaluator name (repeatable).")
    ] = None,
    trial: Annotated[
        list[str] | None, typer.Option("--trial", help="Trial ID (repeatable).")
    ] = None,
    force: Annotated[bool, typer.Option("--force", help="Replace existing scores.")] = False,
) -> None:
    """Run evaluators on existing trials. Skips trials that already have scores unless --force."""
    _not_implemented("evaluate")


@app.command()
def report(
    run_dir: RunDirArg,
    format: Annotated[str, typer.Option("--format", help="md or csv.")] = "md",
) -> None:
    """Write a comparison report into the run folder and print its path."""
    _not_implemented("report")


@app.command("list")
def list_runs(
    results_dir: Annotated[Path, typer.Option(help="Results folder.")] = Path("results"),
) -> None:
    """List runs under results/ with status and trial counts."""
    _not_implemented("list")
