"""One performer per effect type (design §5.8): thin adapters onto the existing code.

A performer does the I/O and returns its result as actions; it never changes the session.
"""

from __future__ import annotations

import difflib
from collections.abc import Callable, Iterable
from pathlib import Path
from types import MappingProxyType
from typing import cast

from ruamel.yaml.error import YAMLError

from harnesstester.config.yaml_io import YamlDocument, load_yaml
from harnesstester.errors import ConfigError, ExitCode, FieldError, InfraError
from harnesstester.loading.experiment import load_experiment, read_document, validate_experiment
from harnesstester.report.write import write_report
from harnesstester.run.pipeline import evaluate_run, run_experiment
from harnesstester.run.services import EvaluationRequest, RunRequest
from harnesstester.tui.core.actions import (
    Action,
    EvaluationFinished,
    FactsGathered,
    Failed,
    Loaded,
    Notify,
    RunFinished,
    Saved,
    Validated,
)
from harnesstester.tui.core.display import DiffView, TextBlock, ok
from harnesstester.tui.core.document import fingerprint, from_document
from harnesstester.tui.core.effects import (
    Diff,
    Effect,
    EvaluateRun,
    GatherFacts,
    LoadExperiment,
    Persist,
    RunExperiment,
    SaveDraft,
    Show,
    Validate,
    WriteReport,
)
from harnesstester.tui.core.frozen import FrozenDict, freeze_map
from harnesstester.tui.core.issues import Issue, Severity
from harnesstester.tui.shell import yamlfile
from harnesstester.tui.shell.context import Context
from harnesstester.tui.shell.gather import gather_facts, short
from harnesstester.tui.shell.persist import Remembered, read_state, write_state
from harnesstester.tui.views.render import render

type Performer = Callable[[Effect, Context], tuple[Action, ...]]


def to_issues(errors: Iterable[FieldError], severity: Severity) -> tuple[Issue, ...]:
    return tuple(Issue(e.path, e.message, severity) for e in errors)


def config_failure(exc: ConfigError) -> Failed:
    return Failed("\n".join(e.format() for e in exc.errors))


# --- simple ones ---------------------------------------------------------------------------


def show(effect: Show, ctx: Context) -> tuple[Action, ...]:
    ctx.io.show(render(effect.view))
    return ()


def gather(effect: GatherFacts, ctx: Context) -> tuple[Action, ...]:
    facts = gather_facts(ctx.sources, read_state(ctx.state_file), ctx.clock())
    return (FactsGathered(facts, effect.purpose),)


def persist(effect: Persist, ctx: Context) -> tuple[Action, ...]:
    write_state(ctx.state_file, Remembered(effect.recent_models, effect.last_draft))
    return ()


# --- drafts and files ----------------------------------------------------------------------


def check_document(path: Path, document: FrozenDict, ctx: Context) -> tuple[Issue, ...]:
    doc = YamlDocument(yamlfile.plain(document))
    try:
        source = read_document(path, doc, profiles_dir=ctx.sources.profiles_dir)
    except ConfigError as exc:
        return to_issues(exc.errors, Severity.ERROR)
    check = validate_experiment(source, ctx.harnesses)
    if check.loaded is None:
        return to_issues(check.errors, Severity.ERROR)
    return to_issues(check.loaded.warnings, Severity.WARNING)


def validate(effect: Validate, ctx: Context) -> tuple[Action, ...]:
    issues = check_document(Path(effect.path), effect.document, ctx)
    return (Validated(issues, effect.fingerprint, effect.purpose, effect.step, effect.then),)


def save(effect: SaveDraft, ctx: Context) -> tuple[Action, ...]:
    try:
        changed = yamlfile.save(Path(effect.path), effect.document)
    except OSError as exc:
        return (Failed(f"cannot write {effect.path}: {exc}"),)
    return (Saved(effect.path, effect.fingerprint, changed, effect.then),)


def read_mapping(path: Path) -> FrozenDict | str:
    """The file's top-level mapping, or why it cannot be read."""
    try:
        data = load_yaml(path).data
    except (OSError, YAMLError) as exc:
        return f"cannot read {path}: {exc}"
    return freeze_map(data) if isinstance(data, dict) else f"{path} is not a YAML mapping"


def load(effect: LoadExperiment, ctx: Context) -> tuple[Action, ...]:
    path = Path(effect.path)
    data = read_mapping(path)
    if isinstance(data, str):
        return (Failed(data),)
    return (Loaded(short(path, ctx.sources.cwd), data, effect.then),)


def diff(effect: Diff, ctx: Context) -> tuple[Action, ...]:
    path = Path(effect.path)
    before = (yamlfile.current_text(path) or "").splitlines()
    after = yamlfile.render(path, effect.document).splitlines()
    lines = difflib.unified_diff(before, after, effect.path, "draft", lineterm="")
    return (Notify(DiffView(effect.path, tuple(lines))),)


# --- runs ----------------------------------------------------------------------------------


def file_matches(path: Path, expected: str) -> bool:
    data = read_mapping(path)
    return not isinstance(data, str) and fingerprint(from_document(data)) == expected


def run(effect: RunExperiment, ctx: Context) -> tuple[Action, ...]:
    path = Path(effect.path)
    if not file_matches(path, effect.fingerprint):
        return (Failed(f"{effect.path} changed since you confirmed: /open it, then /run"),)
    try:
        loaded = load_experiment(
            path, profiles_dir=ctx.sources.profiles_dir, harnesses=ctx.harnesses
        )
        result = run_experiment(
            loaded, RunRequest(only=effect.only), ctx.executor(), ctx.services()
        )
    except ConfigError as exc:
        return (config_failure(exc),)
    except InfraError as exc:
        return (Failed(f"infrastructure error: {exc}"),)
    except KeyboardInterrupt:
        return (RunFinished(None, "run interrupted", ok=False),)
    failed = sum(1 for t in result.trials if t.status.failed)
    run_dir = short(result.run_dir, ctx.sources.cwd)
    message = (
        f"{run_dir}: {len(result.trials)} trials, {failed} failed, "
        f"{result.record.evaluator_errors} evaluator errors"
    )
    return (RunFinished(run_dir, message, ok=result.exit_code is ExitCode.OK),)


def evaluate(effect: EvaluateRun, ctx: Context) -> tuple[Action, ...]:
    request = EvaluationRequest(
        Path(effect.run_dir), only_evaluators=effect.evaluators, force=effect.force
    )
    try:
        result = evaluate_run(request, ctx.services())
    except ConfigError as exc:
        return (config_failure(exc),)
    except (ValueError, InfraError) as exc:
        return (Failed(str(exc)),)
    except KeyboardInterrupt:
        return (Failed("evaluation interrupted"),)
    s = result.summary
    message = (
        f"{effect.run_dir}: {s.scores_written} scores written, {s.errors} errors, "
        f"{s.skipped_existing} skipped (already scored)"
    )
    return (EvaluationFinished(effect.run_dir, message, ok=result.exit_code is ExitCode.OK),)


def report(effect: WriteReport, ctx: Context) -> tuple[Action, ...]:
    try:
        path = write_report(Path(effect.run_dir), effect.fmt)
    except (OSError, ValueError) as exc:
        return (Failed(f"cannot write the report: {exc}"),)
    where = short(path, ctx.sources.cwd)
    if effect.fmt != "md":
        return (Notify(ok(f"wrote {where}")),)
    text = path.read_text(encoding="utf-8")
    return (Notify(TextBlock(where, text, markdown=True)), Notify(ok(f"wrote {where}")))


# --- registry ------------------------------------------------------------------------------


def _entry[E](
    kind: type[E], perform: Callable[[E, Context], tuple[Action, ...]]
) -> tuple[type, Performer]:
    return kind, cast("Performer", perform)


PERFORMERS: MappingProxyType[type, Performer] = MappingProxyType(
    dict(
        (
            _entry(Show, show),
            _entry(GatherFacts, gather),
            _entry(Validate, validate),
            _entry(SaveDraft, save),
            _entry(LoadExperiment, load),
            _entry(Diff, diff),
            _entry(RunExperiment, run),
            _entry(EvaluateRun, evaluate),
            _entry(WriteReport, report),
            _entry(Persist, persist),
        )
    )
)


def perform(effect: Effect, ctx: Context) -> tuple[Action, ...]:
    return PERFORMERS[type(effect)](effect, ctx)
