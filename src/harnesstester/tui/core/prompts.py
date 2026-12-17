"""What the shell asks next, derived from the session (no Ask effects for the wizard)."""

from __future__ import annotations

from harnesstester.tui.core import wizard
from harnesstester.tui.core.issues import errors
from harnesstester.tui.core.prompt import PromptSpec
from harnesstester.tui.core.state import Session, is_dirty, issues_are_current


def prompt_for(session: Session) -> PromptSpec | None:
    """The question to ask, or ``None`` to read a command line."""
    if session.pending is not None:
        return session.pending.prompt(session)
    step = wizard.current(session.wizard) if session.wizard is not None else None
    return step.build(session.draft, session.facts) if step is not None else None


def toolbar(session: Session) -> str:
    """One line under the prompt: draft, save state, validation state, facts age."""
    draft = session.draft
    if draft.is_empty:
        parts = ["no draft"]
    else:
        parts = [draft.name or "unnamed draft", "unsaved" if is_dirty(session) else "saved"]
        parts.append(_validity(session))
    if session.selected_run:
        parts.append(f"run: {session.selected_run.rstrip('/').rsplit('/', 2)[-2:][-1]}")
    if session.facts.gathered_at:
        parts.append(f"facts {session.facts.gathered_at}")
    return " · ".join(parts)


def _validity(session: Session) -> str:
    if not issues_are_current(session):
        return "not checked"
    found = errors(session.issues)
    return f"{len(found)} error{'s' * (len(found) != 1)}" if found else "valid"
