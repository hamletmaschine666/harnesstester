"""Handlers for plans made by commands and questions."""

from __future__ import annotations

from dataclasses import replace

from harnesstester.tui.core.actions import (
    Apply,
    Ask,
    Notify,
    Perform,
    Quit,
    Replace,
    SelectRun,
    StartRun,
    StartWizard,
)
from harnesstester.tui.core.agents import models_of
from harnesstester.tui.core.display import error, info
from harnesstester.tui.core.effects import Persist, Purpose, RunExperiment
from harnesstester.tui.core.handlers import wizard
from harnesstester.tui.core.ops import apply_all
from harnesstester.tui.core.outcome import Handler, Outcome, on, show
from harnesstester.tui.core.plans import validate
from harnesstester.tui.core.state import Session, current_fingerprint, document

RECENT_MODELS = 10


def apply(session: Session, action: Apply) -> Outcome:
    changed = replace(session, draft=apply_all(session.draft, action.ops))
    return Outcome(changed, follow=validate(changed, Purpose.QUIET))


def replace_draft(session: Session, action: Replace) -> Outcome:
    fresh = replace(
        session, draft=action.draft, saved=action.saved, issues=(), validated=None, wizard=None
    )
    return Outcome(fresh)


def notify(session: Session, action: Notify) -> Outcome:
    return show(session, action.view)


def ask(session: Session, action: Ask) -> Outcome:
    return Outcome(replace(session, pending=action.pending))


def perform(session: Session, action: Perform) -> Outcome:
    return Outcome(session, action.effects)


def start_run(session: Session, action: StartRun) -> Outcome:
    if session.running:
        return show(session, error("a run is already in progress"))
    if current_fingerprint(session) != action.fingerprint:
        return show(session, error("the draft changed after you confirmed: /run again"))
    effect = RunExperiment(action.path, action.fingerprint, action.only)
    return Outcome(replace(session, running=True), (effect,))


def select_run(session: Session, action: SelectRun) -> Outcome:
    run = session.facts.run(action.path)
    label = f"{run.experiment}/{run.run_id}" if run is not None else action.path
    return show(replace(session, selected_run=action.path), info(f"selected run {label}"))


def persist_effect(session: Session) -> Persist:
    recent = (*models_of(session.draft), *session.facts.recent_models)
    keep = tuple(dict.fromkeys(recent))[:RECENT_MODELS]
    last = None if session.draft.is_empty else document(session)
    return Persist(keep, last or session.facts.last_draft)


def quit_shell(session: Session, action: Quit) -> Outcome:
    return Outcome(replace(session, done=True), (persist_effect(session),))


HANDLERS: tuple[tuple[type, Handler], ...] = (
    on(Apply, apply),
    on(Replace, replace_draft),
    on(Notify, notify),
    on(StartWizard, wizard.start),
    on(Ask, ask),
    on(Perform, perform),
    on(StartRun, start_run),
    on(SelectRun, select_run),
    on(Quit, quit_shell),
)
