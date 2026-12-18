"""Handlers for the results of effects."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from types import MappingProxyType

from harnesstester.tui.core.actions import (
    Ask,
    EvaluationFinished,
    FactsGathered,
    Failed,
    Loaded,
    RunFinished,
    Saved,
    StartWizard,
    Validated,
)
from harnesstester.tui.core.display import (
    IssuesView,
    StatusView,
    SummaryView,
    error,
    hint,
    info,
    ok,
)
from harnesstester.tui.core.document import fingerprint, from_document
from harnesstester.tui.core.effects import GatherFacts, Purpose
from harnesstester.tui.core.estimate import estimate
from harnesstester.tui.core.handlers import wizard
from harnesstester.tui.core.handlers.planning import persist_effect
from harnesstester.tui.core.issues import Issue, errors, step_for
from harnesstester.tui.core.outcome import Handler, Outcome, on, show
from harnesstester.tui.core.pending import ConfirmSave
from harnesstester.tui.core.plans import validate
from harnesstester.tui.core.state import Session, current_fingerprint


def facts_gathered(session: Session, action: FactsGathered) -> Outcome:
    updated = replace(session, facts=action.facts)
    if action.purpose is Purpose.REPORT:
        return show(updated, StatusView(action.facts))
    return Outcome(updated)


def validated(session: Session, action: Validated) -> Outcome:
    if action.fingerprint != current_fingerprint(session):
        return Outcome(session)  # the draft moved on; a newer validation follows
    stored = replace(session, issues=action.issues, validated=action.fingerprint)
    return _BY_PURPOSE[action.purpose](stored, action)


def _quiet(session: Session, action: Validated) -> Outcome:
    found = errors(action.issues)
    return show(session, IssuesView(found)) if found else Outcome(session)


def _report(session: Session, action: Validated) -> Outcome:
    return show(session, IssuesView(action.issues))


def _owned(issues: tuple[Issue, ...], step: str | None) -> tuple[Issue, ...]:
    return tuple(i for i in errors(issues) if step_for(i) == step)


def _step(session: Session, action: Validated) -> Outcome:
    owned = _owned(action.issues, action.step)
    if not owned or action.step is None:
        return Outcome(session)
    return show(wizard.send_back(session, action.step), IssuesView(owned))


def _final(session: Session, action: Validated) -> Outcome:
    name = session.draft.name or "draft"
    summary = show(
        session, SummaryView(name, estimate(session.draft, session.facts), action.issues)
    )
    found = errors(action.issues)
    if not found:
        return replace(summary, follow=(Ask(ConfirmSave()),))
    owner = next((s for s in map(step_for, found) if s is not None), None)
    if owner is None:
        return summary
    fix = (*summary.effects, *show(session, hint(f"back to step '{owner}' to fix it")).effects)
    return Outcome(session, fix, (StartWizard((owner,)),))


def _gate(session: Session, action: Validated) -> Outcome:
    found = errors(action.issues)
    if found:
        return show(session, IssuesView(action.issues))
    return Outcome(session, follow=action.then)


_BY_PURPOSE: MappingProxyType[Purpose, Callable[[Session, Validated], Outcome]] = MappingProxyType(
    {
        Purpose.QUIET: _quiet,
        Purpose.REPORT: _report,
        Purpose.STEP: _step,
        Purpose.FINAL: _final,
        Purpose.GATE: _gate,
    }
)


def saved(session: Session, action: Saved) -> Outcome:
    draft = replace(session.draft, source_path=action.path)
    updated = replace(session, draft=draft, saved=action.fingerprint)
    note = ok(f"wrote {action.path}") if action.changed else info(f"{action.path} is up to date")
    shown = show(updated, note)
    return Outcome(updated, (*shown.effects, persist_effect(updated)), action.then)


def loaded(session: Session, action: Loaded) -> Outcome:
    draft = from_document(action.data, source_path=action.path)
    fresh = replace(
        session,
        draft=draft,
        saved=fingerprint(draft),
        issues=(),
        validated=None,
        wizard=None,
        pending=None,
    )
    opened = show(fresh, ok(f"opened {action.path}"), hint("/show, /edit, /set, /run"))
    return replace(opened, follow=action.then or validate(fresh, Purpose.QUIET))


def failed(session: Session, action: Failed) -> Outcome:
    return show(replace(session, running=False), error(action.message))


def run_finished(session: Session, action: RunFinished) -> Outcome:
    done = replace(session, running=False, selected_run=action.run_dir or session.selected_run)
    note = ok(action.message) if action.ok else error(action.message)
    follow_up = hint("/report for the results, /evaluate to re-evaluate")
    return Outcome(done, (*show(done, note, follow_up).effects, GatherFacts()))


def evaluation_finished(session: Session, action: EvaluationFinished) -> Outcome:
    note = ok(action.message) if action.ok else error(action.message)
    return Outcome(session, (*show(session, note).effects, GatherFacts()))


HANDLERS: tuple[tuple[type, Handler], ...] = (
    on(FactsGathered, facts_gathered),
    on(Validated, validated),
    on(Saved, saved),
    on(Loaded, loaded),
    on(Failed, failed),
    on(RunFinished, run_finished),
    on(EvaluationFinished, evaluation_finished),
)
