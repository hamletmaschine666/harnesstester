"""Handlers for what the user does: a line, an answer, Esc, Ctrl-C, Ctrl-D."""

from __future__ import annotations

from dataclasses import replace

from harnesstester.tui.core import commands
from harnesstester.tui.core.actions import (
    Answer,
    Back,
    EndOfInput,
    Interrupt,
    Line,
    Quit,
    Started,
)
from harnesstester.tui.core.display import StatusView, hint
from harnesstester.tui.core.handlers import wizard
from harnesstester.tui.core.outcome import Handler, Outcome, on, show
from harnesstester.tui.core.state import Session

WELCOME = "/new to set up an experiment, /open to edit one, /help for all commands"
NOT_A_COMMAND = "commands start with '/': try /new, /open, /runs or /help"


def started(session: Session, action: Started) -> Outcome:
    return show(session, StatusView(session.facts), hint(WELCOME))


def line(session: Session, action: Line) -> Outcome:
    text = action.text.strip()
    if not text:
        return Outcome(session)
    if not text.startswith("/"):
        return show(session, hint(NOT_A_COMMAND))
    return Outcome(session, follow=commands.dispatch(session, text))


def answer(session: Session, action: Answer) -> Outcome:
    if session.pending is not None:
        cleared = replace(session, pending=None)
        return Outcome(cleared, follow=session.pending.resolve(cleared, action.values))
    return wizard.answer(session, action.values)


def back(session: Session, action: Back) -> Outcome:
    if session.pending is not None:
        return Outcome(replace(session, pending=None))
    return wizard.back(session)


def interrupt(session: Session, action: Interrupt) -> Outcome:
    if session.pending is not None:
        return show(replace(session, pending=None), hint("cancelled"))
    if session.wizard is not None:
        return wizard.leave(session)
    return show(session, hint("/quit (or Ctrl-D) leaves the shell"))


def end_of_input(session: Session, action: EndOfInput) -> Outcome:
    return Outcome(session, follow=(Quit(),))


HANDLERS: tuple[tuple[type, Handler], ...] = (
    on(Started, started),
    on(Line, line),
    on(Answer, answer),
    on(Back, back),
    on(Interrupt, interrupt),
    on(EndOfInput, end_of_input),
)
