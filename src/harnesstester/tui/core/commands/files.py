"""Commands on experiment files: /open /save."""

from __future__ import annotations

from harnesstester.tui.core.actions import Action, Ask, Perform
from harnesstester.tui.core.commands.base import Args, Command, keep_or_discard, needs_draft, say
from harnesstester.tui.core.effects import LoadExperiment
from harnesstester.tui.core.pending import PickExperiment
from harnesstester.tui.core.plans import save
from harnesstester.tui.core.state import Session


def plan_open(session: Session, args: Args) -> tuple[Action, ...]:
    if args:
        return keep_or_discard(session, (Perform((LoadExperiment(args[0]),)),))
    if not session.facts.experiments:
        return say(f"no experiments in {session.facts.experiments_dir}: /new sets one up")
    return keep_or_discard(session, (Ask(PickExperiment()),))


def complete_open(session: Session, args: Args) -> tuple[str, ...]:
    return () if args else tuple(e.path for e in session.facts.experiments)


def plan_save(session: Session, args: Args) -> tuple[Action, ...]:
    return save(session, args[0] if args else None)


COMMANDS = (
    Command("open", "/open [file]", "load an experiment into the draft", plan_open, complete_open),
    Command(
        "save",
        "/save [file]",
        "write the draft (comments in the file are kept)",
        needs_draft(plan_save),
    ),
)
