"""One small renderer per view type (design §5.9)."""

from __future__ import annotations

from collections.abc import Callable
from types import MappingProxyType
from typing import cast

from rich.console import Group, RenderableType
from rich.markdown import Markdown
from rich.panel import Panel
from rich.syntax import Syntax
from rich.table import Table
from rich.text import Text

from harnesstester.config.yaml_io import dump_yaml
from harnesstester.tui.core.display import (
    DiffView,
    DraftView,
    HelpView,
    IssuesView,
    Message,
    PlanView,
    RunsView,
    StatusView,
    SummaryView,
    TextBlock,
    Tone,
    View,
)
from harnesstester.tui.core.estimate import summary_line
from harnesstester.tui.core.facts import Facts
from harnesstester.tui.core.frozen import thaw
from harnesstester.tui.core.issues import Issue, Severity

STYLE = MappingProxyType(
    {
        Tone.INFO: ("", ""),
        Tone.OK: ("green", "✓ "),
        Tone.WARN: ("yellow", "⚠ "),
        Tone.ERROR: ("red", "✗ "),
        Tone.HINT: ("dim", ""),
    }
)


def mark(*, up: bool) -> Text:
    return Text("✓", style="green") if up else Text("✗", style="red")


def message(view: Message) -> RenderableType:
    style, prefix = STYLE[view.tone]
    return Text(prefix + view.text, style=style)


def draft(view: DraftView) -> RenderableType:
    title = view.path or "unsaved draft"
    if view.dirty and view.path:
        title += " (unsaved changes)"
    body = Syntax(dump_yaml(thaw(view.document)).rstrip(), "yaml", background_color="default")
    return Panel(body, title=title, title_align="left")


def diff(view: DiffView) -> RenderableType:
    if not view.lines:
        return Text(f"the draft equals {view.path}", style="dim")
    return Syntax("\n".join(view.lines), "diff", background_color="default")


def issue_line(issue: Issue) -> Text:
    error = issue.severity is Severity.ERROR
    prefix, style = ("✗ ", "red") if error else ("⚠ ", "yellow")
    text = Text(prefix, style=style)
    text.append(f"{issue.path or '<root>'}: ", style="bold")
    text.append(issue.message)
    return text


def issues(view: IssuesView) -> RenderableType:
    if not view.issues:
        return Text("✓ valid", style="green")
    return Group(*(issue_line(i) for i in view.issues))


def plan(view: PlanView) -> RenderableType:
    table = Table(box=None, header_style="bold")
    table.add_column("trial", no_wrap=True)
    for name in ("harness", "model", "repeat"):
        table.add_column(name)
    for trial in view.trials:
        table.add_row(trial.trial_id, trial.harness, trial.model, str(trial.repeat))
    judges = Text(f"judges: {', '.join(view.judges)}" if view.judges else "no judges", style="dim")
    return Group(table, judges, Text(summary_line(view.estimate)))


def summary(view: SummaryView) -> RenderableType:
    errors = sum(1 for i in view.issues if i.severity is Severity.ERROR)
    warnings = len(view.issues) - errors
    state = Text("✓ valid", style="green") if not errors else Text(f"✗ {errors} error(s)", "red")
    if warnings:
        state.append(f"   ⚠ {warnings} warning(s)", style="yellow")
    body = Group(Text(summary_line(view.estimate)), state, *(issue_line(i) for i in view.issues))
    return Panel(body, title=f"Summary: {view.name}", title_align="left")


def key_marks(facts: Facts) -> Text:
    text = Text("keys: ")
    for provider in sorted(set(facts.keys_present) | {"anthropic", "openai"}):
        text.append(f"{provider} ")
        text.append_text(mark(up=provider in facts.keys_present))
        text.append("  ")
    return text


def service_line(facts: Facts) -> Text:
    line = Text()
    for name, up in (
        ("Docker", facts.services.docker),
        ("SonarQube", facts.services.sonar),
        ("MongoDB", facts.services.mongo),
    ):
        line.append(f"{name} ")
        line.append_text(mark(up=up))
        line.append("   ")
    return line.append_text(key_marks(facts))


def status(view: StatusView) -> RenderableType:
    facts = view.facts
    last = facts.runs[0] if facts.runs else None
    counts = (
        f"{len(facts.profiles)} profiles · {len(facts.tasks)} tasks · "
        f"{len(facts.experiments)} experiments · {len(facts.models)} priced models"
    )
    if last is not None:
        counts += f" · last run: {last.experiment} ({last.status})"
    machine = f"{facts.machine.cpus} CPUs · {facts.machine.memory_gb:g} GB RAM"
    body = Group(service_line(facts), Text(counts), Text(machine, style="dim"))
    return Panel(body, title=f"harnesstester {facts.version}", title_align="left")


def runs(view: RunsView) -> RenderableType:
    table = Table("", "experiment", "run", "status", "trials", "failed", "eval errors", box=None)
    for run in view.runs:
        table.add_row(
            ">" if run.path == view.selected else "",
            run.experiment,
            run.run_id,
            run.status,
            str(run.trials),
            str(run.failed),
            str(run.evaluator_errors),
        )
    return table


def help_table(view: HelpView) -> RenderableType:
    table = Table(box=None, show_header=False)
    for usage, text in view.entries:
        table.add_row(Text(usage, style="bold"), text)
    note = "Tab completes · ↑ history · Esc goes back in a picker · Ctrl-C leaves it"
    return Group(table, Text(note, style="dim"))


def text_block(view: TextBlock) -> RenderableType:
    body: RenderableType = Markdown(view.text) if view.markdown else Text(view.text)
    return Panel(body, title=view.title, title_align="left")


type Renderer = Callable[[View], RenderableType]


def _entry[V](kind: type[V], render_view: Callable[[V], RenderableType]) -> tuple[type, Renderer]:
    return kind, cast("Renderer", render_view)


RENDERERS: MappingProxyType[type, Renderer] = MappingProxyType(
    dict(
        (
            _entry(Message, message),
            _entry(DraftView, draft),
            _entry(DiffView, diff),
            _entry(IssuesView, issues),
            _entry(PlanView, plan),
            _entry(SummaryView, summary),
            _entry(StatusView, status),
            _entry(RunsView, runs),
            _entry(HelpView, help_table),
            _entry(TextBlock, text_block),
        )
    )
)


def render(view: View) -> RenderableType:
    return RENDERERS[type(view)](view)
