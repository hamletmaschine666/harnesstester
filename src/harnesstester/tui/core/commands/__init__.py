"""The command registry. Help and Tab completion are derived from it: a new command is one
``Command`` in one of the topic modules."""

from __future__ import annotations

import difflib
import shlex
from types import MappingProxyType

from harnesstester.tui.core.actions import Action, Notify, Perform, Quit
from harnesstester.tui.core.commands import draft, files, runs
from harnesstester.tui.core.commands.base import Args, Command
from harnesstester.tui.core.display import HelpView, error
from harnesstester.tui.core.effects import GatherFacts, Purpose
from harnesstester.tui.core.state import Session


def plan_status(session: Session, args: Args) -> tuple[Action, ...]:
    return (Perform((GatherFacts(Purpose.REPORT),)),)


def plan_help(session: Session, args: Args) -> tuple[Action, ...]:
    return (Notify(HelpView(tuple((c.usage, c.summary) for c in COMMANDS))),)


def plan_quit(session: Session, args: Args) -> tuple[Action, ...]:
    return (Quit(),)


COMMANDS: tuple[Command, ...] = (
    *draft.COMMANDS,
    *files.COMMANDS,
    *runs.COMMANDS,
    Command(
        "status", "/status", "Docker, services, keys and versions (gathered again)", plan_status
    ),
    Command("help", "/help", "this list", plan_help),
    Command("quit", "/quit", "leave (the draft is kept for /new --resume)", plan_quit),
)
BY_NAME = MappingProxyType({c.name: c for c in COMMANDS})


def unknown(name: str) -> str:
    close = difflib.get_close_matches(name, list(BY_NAME), n=1)
    guess = f"; did you mean /{close[0]}?" if close else "; /help lists the commands"
    return f"unknown command /{name}{guess}"


def dispatch(session: Session, text: str) -> tuple[Action, ...]:
    """The actions for a typed line that starts with ``/``."""
    try:
        words = shlex.split(text)
    except ValueError as exc:
        return (Notify(error(f"cannot read the line: {exc}")),)
    name, args = words[0].removeprefix("/"), tuple(words[1:])
    command = BY_NAME.get(name)
    if command is None:
        return (Notify(error(unknown(name))),)
    return command.plan(session, args)
