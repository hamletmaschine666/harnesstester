"""A slash command: a spec that plans actions, never acts (design §5.7)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from harnesstester.tui.core.actions import Action, Ask, Notify
from harnesstester.tui.core.display import hint
from harnesstester.tui.core.pending import ConfirmDiscard
from harnesstester.tui.core.state import Session, is_dirty

type Args = tuple[str, ...]
type Planner = Callable[[Session, Args], tuple[Action, ...]]
type Completer = Callable[[Session, Args], tuple[str, ...]]

NO_DRAFT = "no draft yet: /new to set one up, /open to load one"


def nothing(session: Session, args: Args) -> tuple[str, ...]:
    return ()


@dataclass(frozen=True, slots=True)
class Command:
    name: str
    usage: str
    summary: str
    plan: Planner
    complete: Completer = nothing


def say(text: str) -> tuple[Action, ...]:
    return (Notify(hint(text)),)


def needs_draft(plan: Planner) -> Planner:
    """``plan`` only when there is a draft; a hint otherwise."""

    def guarded(session: Session, args: Args) -> tuple[Action, ...]:
        return say(NO_DRAFT) if session.draft.is_empty else plan(session, args)

    return guarded


def keep_or_discard(session: Session, then: tuple[Action, ...]) -> tuple[Action, ...]:
    """``then`` replaces the draft: ask first when that would lose unsaved changes."""
    return (Ask(ConfirmDiscard(then)),) if is_dirty(session) else then
