"""What a handler returns: the new session, effects to perform, and actions to run next."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import cast

from harnesstester.tui.core.actions import Action, Notify
from harnesstester.tui.core.display import View
from harnesstester.tui.core.effects import Effect, Show
from harnesstester.tui.core.state import Session


@dataclass(frozen=True, slots=True)
class Outcome:
    session: Session
    effects: tuple[Effect, ...] = ()
    follow: tuple[Action, ...] = ()
    """Run through ``update`` after this outcome, in order."""


def show(session: Session, *views: View) -> Outcome:
    return Outcome(session, tuple(Show(v) for v in views))


def notify(*views: View) -> tuple[Action, ...]:
    return tuple(Notify(v) for v in views)


type Handler = Callable[[Session, object], Outcome]


def on[A](kind: type[A], handle: Callable[[Session, A], Outcome]) -> tuple[type, Handler]:
    """A registry entry: ``handle`` receives only actions of ``kind`` (see ``update``)."""

    def call(session: Session, action: object) -> Outcome:
        return handle(session, cast("A", action))

    return kind, call
