"""Small plans shared by commands and questions: each returns the actions for one intent."""

from __future__ import annotations

from harnesstester.tui.core.actions import Action, Notify, Perform, StartRun
from harnesstester.tui.core.display import hint
from harnesstester.tui.core.effects import Purpose, SaveDraft, Validate
from harnesstester.tui.core.state import (
    Session,
    check_path,
    current_fingerprint,
    document,
    is_dirty,
    save_path,
)

NO_NAME = "the draft has no name yet: /set name <name>, or /save <file>"


def save(
    session: Session, path: str | None = None, then: tuple[Action, ...] = ()
) -> tuple[Action, ...]:
    target = path or save_path(session)
    if target is None:
        return (Notify(hint(NO_NAME)),)
    effect = SaveDraft(target, document(session), current_fingerprint(session), then)
    return (Perform((effect,)),)


def validate(
    session: Session, purpose: Purpose, *, step: str | None = None, then: tuple[Action, ...] = ()
) -> tuple[Action, ...]:
    effect = Validate(
        document(session), check_path(session), current_fingerprint(session), purpose, step, then
    )
    return (Perform((effect,)),)


def start_run(session: Session, fingerprint: str, only: str | None) -> tuple[Action, ...]:
    """Save first when needed, then run the file (the run reads the file, not the draft)."""
    path = save_path(session)
    if path is None:
        return (Notify(hint(NO_NAME)),)
    run = StartRun(path, fingerprint, only)
    return save(session, path, (run,)) if is_dirty(session) else (run,)
