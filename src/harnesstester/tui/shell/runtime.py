"""The loop (design §5.8): read an action, update, perform the effects, feed results back.

This is the only code that sequences I/O. Effects run depth first: the consequences of one
effect (say, a validation that leads to a question) happen before the next effect.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from harnesstester.tui.core.actions import Action, Failed, Started
from harnesstester.tui.core.effects import Effect, Show
from harnesstester.tui.core.prompts import prompt_for
from harnesstester.tui.core.state import Session
from harnesstester.tui.core.update import update
from harnesstester.tui.shell.io import Io

log = logging.getLogger("harnesstester.tui")

type Perform = Callable[[Effect], tuple[Action, ...]]


def read_action(io: Io, session: Session) -> Action:
    spec = prompt_for(session)
    return io.read_line(session) if spec is None else io.ask(spec)


def safely(perform: Perform, effect: Effect) -> tuple[Action, ...]:
    """A failing performer becomes a ``Failed`` result; the shell stays up.

    A failure to show something is only logged: reporting it would need another ``Show``.
    """
    try:
        return perform(effect)
    except KeyboardInterrupt:
        failure = "interrupted"
    except Exception as exc:  # the shell must survive any adapter error
        log.debug("performer for %s failed", type(effect).__name__, exc_info=True)
        failure = f"{type(exc).__name__}: {exc}"
    return () if isinstance(effect, Show) else (Failed(failure),)


def drain(session: Session, effects: tuple[Effect, ...], perform: Perform) -> Session:
    stack = list(reversed(effects))
    while stack:
        produced: list[Effect] = []
        for action in safely(perform, stack.pop()):
            session, more = update(session, action)
            produced.extend(more)
        stack.extend(reversed(produced))
    return session


def step(session: Session, action: Action, perform: Perform) -> Session:
    session, effects = update(session, action)
    return drain(session, effects, perform)


def run_loop(session: Session, io: Io, perform: Perform) -> Session:
    session = step(session, Started(), perform)
    while not session.done:
        session = step(session, read_action(io, session), perform)
    return session
