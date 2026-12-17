"""``harnesstester`` command-line interface (spec section 3.1)."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Annotated, NoReturn

import typer

from harnesstester import __version__
from harnesstester.compose import EXECUTORS, HostEnvironment, MongoMode
from harnesstester.compose import profiles_dir as resolve_profiles_dir
from harnesstester.compose import services as build_services
from harnesstester.config.expand import expand, judges_per_trial
from harnesstester.errors import ConfigError, ExitCode, InfraError
from harnesstester.executors.harbor_defaults import SUPPORTED_HARNESSES
from harnesstester.loading.experiment import LoadedExperiment, load_experiment

app = typer.Typer(
    name="harnesstester",
    help="Run one coding task across agent harnesses x models via Harbor and score the results.",
    add_completion=False,
)

CONFIRM_ENV = "HARNESSTESTER_CONFIRM_TRIALS"
DEFAULT_CONFIRM_TRIALS = 6
"""Ask before running more trials than this unless --yes (NFR-7)."""

ExperimentArg = Annotated[
    Path,
    typer.Argument(help="Experiment config (YAML).", exists=True, dir_okay=False, readable=True),
]
RunDirArg = Annotated[Path, typer.Argument(help="Run folder, e.g. results/<experiment>/<run-id>.")]
NoMongoOpt = Annotated[
    bool, typer.Option("--no-mongo", help="Write JSON files only, without MongoDB.")
]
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


@app.callback(invoke_without_command=True)
def main(
    ctx: typer.Context,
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
    if ctx.invoked_subcommand is not None:
        return
    host = HostEnvironment.capture()
    if not host.interactive:
        typer.echo(ctx.get_help())
        raise typer.Exit
    _start_shell(host, "harbor", MongoMode.USE)


def _start_shell(host: HostEnvironment, executor: str, mongo: MongoMode) -> None:
    from harnesstester.tui.shell.main import start

    if executor not in EXECUTORS:
        typer.echo(f"unknown executor '{executor}' (known: {', '.join(EXECUTORS)})", err=True)
        _exit(ExitCode.VALIDATION_ERROR)
    start(host, executor, mongo)


def _exit(code: ExitCode) -> NoReturn:
    raise typer.Exit(int(code))


def _load(
    path: Path,
    host: HostEnvironment,
    profiles_dir: Path | None,
    harnesses: frozenset[str] | None = SUPPORTED_HARNESSES,
) -> LoadedExperiment:
    pdir = resolve_profiles_dir(host, path, profiles_dir)
    try:
        loaded = load_experiment(path, profiles_dir=pdir, harnesses=harnesses)
    except ConfigError as exc:
        for err in exc.errors:
            typer.echo(err.format(), err=True)
        typer.echo(f"{len(exc.errors)} error(s) in {path}", err=True)
        _exit(ExitCode.VALIDATION_ERROR)
    for warning in loaded.warnings:
        typer.echo(f"warning: {warning.format()}", err=True)
    return loaded


def _require_run_dir(run_dir: Path) -> None:
    if not (run_dir / "run.json").is_file():
        typer.echo(f"{run_dir} is not a run folder (no run.json)", err=True)
        _exit(ExitCode.VALIDATION_ERROR)


def _mongo(no_mongo: bool) -> MongoMode:
    return MongoMode.OFF if no_mongo else MongoMode.USE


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
def shell(
    executor: Annotated[
        str, typer.Option(hidden=True, help="Executor backend (harbor|fake).")
    ] = "harbor",
    no_mongo: NoMongoOpt = False,
) -> None:
    """Interactive terminal: set up an experiment with suggested defaults, run it, see results.

    Also opens when harnesstester is started without a command in a terminal.
    """
    _start_shell(HostEnvironment.capture(), executor, _mongo(no_mongo))


@app.command()
def validate(experiment: ExperimentArg, profiles_dir: ProfilesDirOpt = None) -> None:
    """Load and validate a config; print errors with file and field."""
    loaded = _load(experiment, HostEnvironment.capture(), profiles_dir)
    trials = expand(loaded.config)
    typer.echo(
        f"OK: {loaded.config.name} - profile {loaded.profile.name}, "
        f"{len(loaded.config.agents)} agents, {len(trials)} trials, "
        f"{len(loaded.config.evaluators)} evaluators"
    )


@app.command()
def plan(experiment: ExperimentArg, profiles_dir: ProfilesDirOpt = None) -> None:
    """Print the expanded trial list without running anything."""
    _print_plan(_load(experiment, HostEnvironment.capture(), profiles_dir))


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
    no_mongo: NoMongoOpt = False,
    profiles_dir: ProfilesDirOpt = None,
) -> None:
    """Create a run folder, execute all trials, then run evaluators unless --no-eval."""
    from harnesstester.run.pipeline import run_experiment
    from harnesstester.run.services import RunRequest

    host = HostEnvironment.capture()
    factory = EXECUTORS.get(executor)
    if factory is None:
        typer.echo(f"unknown executor '{executor}' (known: {', '.join(EXECUTORS)})", err=True)
        _exit(ExitCode.VALIDATION_ERROR)
    backend = factory(host)
    loaded = _load(experiment, host, profiles_dir, backend.SUPPORTED_HARNESSES)
    if only is not None and not expand(loaded.config, only=only):
        slugs = ", ".join(a.slug for a in loaded.config.agents)
        typer.echo(f"--only '{only}' matches no agent (agents: {slugs})", err=True)
        _exit(ExitCode.VALIDATION_ERROR)
    if dry_run:
        _print_plan(loaded, only=only)
        return
    trials = expand(loaded.config, only=only)
    threshold = int(host.process.get(CONFIRM_ENV, DEFAULT_CONFIRM_TRIALS))
    if len(trials) > threshold and not yes:
        judges = judges_per_trial(loaded.config)
        typer.confirm(f"Run {len(trials)} trials ({len(trials) * judges} judge calls)?", abort=True)
    try:
        services = build_services(host, _mongo(no_mongo))  # MongoDB down: exit 3 first
        request = RunRequest(only=only, concurrency=concurrency, evaluate=not no_eval)
        result = run_experiment(loaded, request, backend, services)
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
    config: Annotated[
        Path | None,
        typer.Option(
            "--config",
            help="Take the evaluators from this (newer) experiment config instead of the run's.",
            exists=True,
            dir_okay=False,
        ),
    ] = None,
    no_mongo: NoMongoOpt = False,
) -> None:
    """Run evaluators on existing trials. Skips trials that already have scores unless --force."""
    from harnesstester.run.pipeline import evaluate_run
    from harnesstester.run.services import EvaluationRequest

    _require_run_dir(run_dir)
    request = EvaluationRequest(
        run_dir, config=config, only_evaluators=evaluator, only_trials=trial, force=force
    )
    try:
        services = build_services(HostEnvironment.capture(), _mongo(no_mongo))
        result = evaluate_run(request, services)
    except ConfigError as exc:
        for err in exc.errors:
            typer.echo(err.format(), err=True)
        _exit(ExitCode.VALIDATION_ERROR)
    except ValueError as exc:
        typer.echo(str(exc), err=True)
        _exit(ExitCode.VALIDATION_ERROR)
    except InfraError as exc:
        typer.echo(f"infrastructure error: {exc}", err=True)
        _exit(ExitCode.INFRA_ERROR)
    s = result.summary
    typer.echo(
        f"Scores written: {s.scores_written}, errors: {s.errors}, "
        f"skipped (already scored, use --force): {s.skipped_existing}"
    )
    _exit(result.exit_code)


@app.command()
def report(
    run_dir: RunDirArg,
    format: Annotated[str, typer.Option("--format", help="md or csv.")] = "md",
) -> None:
    """Write a comparison report into the run folder and print its path."""
    from harnesstester.report.write import write_report

    _require_run_dir(run_dir)
    try:
        path = write_report(run_dir, format)
    except ValueError as exc:
        typer.echo(str(exc), err=True)
        _exit(ExitCode.VALIDATION_ERROR)
    typer.echo(str(path))


@app.command("list")
def list_runs(
    results_dir: Annotated[Path, typer.Option(help="Results folder.")] = Path("results"),
) -> None:
    """List runs under results/ with status and trial counts."""
    from harnesstester.domain.records import RunRecord
    from harnesstester.storage.jsonio import read_model

    rows = [("experiment", "run_id", "profile", "status", "trials", "failed", "eval_errors")]
    for path in sorted(results_dir.glob("*/*/run.json")):
        try:
            r = read_model(RunRecord, path)
        except (OSError, ValueError):
            rows.append((path.parent.parent.name, path.parent.name, "?", "unreadable", "", "", ""))
            continue
        failed = sum(1 for status in r.trials.values() if status.failed)
        status = "finished" if r.finished_at else "incomplete"
        rows.append(
            (
                r.experiment,
                r.run_id,
                r.profile,
                status,
                str(len(r.trials)),
                str(failed),
                str(r.evaluator_errors),
            )
        )
    if len(rows) == 1:
        typer.echo(f"no runs under {results_dir}")
        return
    widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]
    for row in rows:
        typer.echo("  ".join(c.ljust(w) for c, w in zip(row, widths, strict=True)).rstrip())


@app.command()
def sync(run_dir: RunDirArg) -> None:
    """Push a run's JSON documents to MongoDB again (recovery; AC-M1-9 check)."""
    from harnesstester.run.pipeline import sync_run

    _require_run_dir(run_dir)
    try:
        services = build_services(HostEnvironment.capture(), MongoMode.USE)
        trials, scores = sync_run(run_dir, services.sinks)
    except InfraError as exc:
        typer.echo(f"infrastructure error: {exc}", err=True)
        _exit(ExitCode.INFRA_ERROR)
    typer.echo(f"Pushed {trials} trials and {scores} scores to MongoDB.")


@app.command()
def index(run_dir: RunDirArg) -> None:
    """Build <run-dir>/index.duckdb with trials and scores tables."""
    from harnesstester.storage.duckdb_index import build_index

    _require_run_dir(run_dir)
    typer.echo(str(build_index(run_dir)))
