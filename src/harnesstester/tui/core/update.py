"""``update(session, action) -> (session, effects)``: the only way the session changes.

Dispatch is a registry by action type (ADR 0001 R6). A handler may name follow-up actions;
they are folded in order, so a plan such as "validate, then ask" stays a list of values.
"""

from __future__ import annotations

from types import MappingProxyType

from harnesstester.tui.core.actions import Action
from harnesstester.tui.core.effects import Effect
from harnesstester.tui.core.handlers import input as input_handlers
from harnesstester.tui.core.handlers import planning, results
from harnesstester.tui.core.outcome import Handler
from harnesstester.tui.core.state import Session

HANDLERS: MappingProxyType[type, Handler] = MappingProxyType(
    dict((*input_handlers.HANDLERS, *planning.HANDLERS, *results.HANDLERS))
)


def update(session: Session, action: Action) -> tuple[Session, tuple[Effect, ...]]:
    outcome = HANDLERS[type(action)](session, action)
    session, effects = outcome.session, outcome.effects
    for follow in outcome.follow:
        session, more = update(session, follow)
        effects = (*effects, *more)
    return session, effects
