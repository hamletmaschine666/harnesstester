"""Views rendered to a recording console (design §7)."""

from __future__ import annotations

from io import StringIO

from rich.console import Console

from harnesstester.tui.core.display import (
    DiffView,
    DraftView,
    HelpView,
    IssuesView,
    PlanView,
    RunsView,
    StatusView,
    SummaryView,
    TextBlock,
    View,
    error,
    hint,
    info,
    ok,
    warn,
)
from harnesstester.tui.core.document import to_document
from harnesstester.tui.core.estimate import estimate, judges, trials
from harnesstester.tui.core.frozen import freeze_map
from harnesstester.tui.core.issues import Issue, Severity
from harnesstester.tui.core.picker import start
from harnesstester.tui.core.prompt import Option, PromptKind, PromptSpec
from harnesstester.tui.views.picker import lines
from harnesstester.tui.views.render import render

from .factories import make_draft, make_facts

FACTS = make_facts()
DRAFT = make_draft()
ISSUES = (Issue("repeats", "too many"), Issue("", "odd", Severity.WARNING))


def text(view: View) -> str:
    console = Console(file=StringIO(), record=True, width=100, color_system=None)
    console.print(render(view))
    return console.export_text()


def test_messages() -> None:
    assert text(ok("done")).strip() == "✓ done"
    assert text(error("bad")).strip() == "✗ bad"
    assert text(warn("hm")).strip() == "⚠ hm"
    assert text(info("x")).strip() == text(hint("x")).strip() == "x"


def test_draft_and_diff() -> None:
    shown = text(DraftView(freeze_map(to_document(DRAFT)), "experiments/a.yaml", dirty=True))
    assert "experiments/a.yaml (unsaved changes)" in shown and "repeats: 2" in shown
    assert "unsaved draft" in text(DraftView(freeze_map({}), None, dirty=True))
    assert "+repeats: 3" in text(DiffView("a.yaml", ("-repeats: 2", "+repeats: 3")))
    assert "equals a.yaml" in text(DiffView("a.yaml", ()))


def test_issues_plan_summary() -> None:
    assert "✓ valid" in text(IssuesView(()))
    shown = text(IssuesView(ISSUES))
    assert "✗ repeats: too many" in shown and "⚠ <root>: odd" in shown
    plan = text(PlanView(trials(DRAFT), judges(DRAFT), estimate(DRAFT, FACTS)))
    assert "goose__anthropic-claude-sonnet-5-5__r2" in plan and "4 trials" in plan
    assert "no judges" in text(PlanView((), (), estimate(DRAFT, FACTS)))
    summary = text(SummaryView("x", estimate(DRAFT, FACTS), ISSUES))
    assert "Summary: x" in summary and "1 error(s)" in summary and "1 warning(s)" in summary
    assert "✓ valid" in text(SummaryView("x", estimate(DRAFT, FACTS), ()))


def test_status_runs_help_text() -> None:
    status = text(StatusView(FACTS))
    assert "harnesstester 9.9" in status and "Docker ✓" in status and "openai ✗" in status
    assert "last run: stock-events-1 (finished)" in status and "8 CPUs" in status
    assert "last run" not in text(StatusView(make_facts(runs=())))
    runs = text(RunsView(FACTS.runs, FACTS.runs[0].path))
    assert "> stock-events-1" in runs.replace("  ", " ")
    assert "/new [--resume]" in text(HelpView((("/new [--resume]", "wizard"),)))
    assert "# T" not in text(TextBlock("r", "# T\nbody", markdown=True))
    assert "plain" in text(TextBlock("r", "plain"))


def test_picker_lines() -> None:
    spec = PromptSpec(
        PromptKind.CHECKBOX,
        "Pick",
        (Option("a", "A", "first"), Option("b", "B")),
        ("a",),
        "why",
        "other…",
    )
    drawn = "".join(t for _, t in lines(spec, start(spec)))
    assert (
        drawn.startswith("Pick   (why)\n")
        and "[x] A" in drawn
        and "first" in drawn
        and "[ ] B" in drawn
    )
    assert "space toggles" in drawn and "other…" in drawn
    single = PromptSpec(PromptKind.SELECT, "One", (Option("a", "A"),))
    assert "enter picks" in "".join(t for _, t in lines(single, start(single)))
