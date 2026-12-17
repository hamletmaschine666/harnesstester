"""Tab completion, derived from the command registry and the facts."""

from __future__ import annotations

from dataclasses import dataclass

from harnesstester.tui.core.commands import BY_NAME, COMMANDS
from harnesstester.tui.core.state import Session


@dataclass(frozen=True, slots=True)
class Completion:
    text: str
    start: int
    """Where the replacement starts, relative to the cursor (<= 0)."""
    meta: str = ""


def complete(session: Session, text: str) -> tuple[Completion, ...]:
    """Completions for the text left of the cursor."""
    if not text.startswith("/"):
        return ()
    if " " not in text:
        return tuple(
            Completion(f"/{c.name}", -len(text), c.summary)
            for c in COMMANDS
            if c.name.startswith(text[1:])
        )
    words = text.split(" ")
    command = BY_NAME.get(words[0][1:])
    if command is None:
        return ()
    args, last = tuple(w for w in words[1:-1] if w), words[-1]
    return tuple(
        Completion(value, -len(last))
        for value in command.complete(session, args)
        if value.startswith(last) and value != last
    )
