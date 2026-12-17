"""The wizard inside the session: start, answer a step, go back, leave."""

from __future__ import annotations

from dataclasses import replace

from harnesstester.tui.core import wizard
from harnesstester.tui.core.actions import StartWizard
from harnesstester.tui.core.display import error, hint
from harnesstester.tui.core.effects import Purpose
from harnesstester.tui.core.ops import apply_all
from harnesstester.tui.core.outcome import Outcome, show
from harnesstester.tui.core.plans import validate
from harnesstester.tui.core.state import Session

LEFT = "left the wizard; the draft is kept (/show, /edit, /save, /new --resume)"


def start(session: Session, action: StartWizard) -> Outcome:
    state = wizard.start(action.steps, session.draft, session.facts)
    return _continue(replace(session, wizard=state, pending=None))


def answer(session: Session, values: tuple[str, ...]) -> Outcome:
    state = session.wizard
    step = wizard.current(state) if state is not None else None
    if state is None or step is None:
        return Outcome(session)
    result = step.interpret(values, session.draft, session.facts)
    if isinstance(result, str):
        return show(session, error(result))
    draft = apply_all(session.draft, result)
    moved = replace(session, draft=draft, wizard=wizard.advance(state, draft, session.facts))
    if moved.wizard is not None and moved.wizard.finished:
        return _continue(moved)
    return Outcome(moved, follow=validate(moved, Purpose.STEP, step=step.name))


def back(session: Session) -> Outcome:
    state = session.wizard
    previous = wizard.back(state, session.draft, session.facts) if state is not None else None
    if previous is None:
        return show(replace(session, wizard=None), hint(LEFT))
    return Outcome(replace(session, wizard=previous))


def leave(session: Session) -> Outcome:
    return show(replace(session, wizard=None), hint(LEFT))


def send_back(session: Session, step: str) -> Session:
    """Return the wizard to ``step`` (it owns an error)."""
    state = session.wizard
    if state is None:
        return session
    return replace(session, wizard=wizard.jump(state, step))


def _continue(session: Session) -> Outcome:
    """Finish when no step is left: validate everything, then summary and save (FINAL)."""
    if session.wizard is None or not session.wizard.finished:
        return Outcome(session)
    done = replace(session, wizard=None)
    return Outcome(done, follow=validate(done, Purpose.FINAL))
