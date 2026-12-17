"""Types shared by the rule modules."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from harnesstester.tui.core.facts import Facts
from harnesstester.tui.core.frozen import JsonValue
from harnesstester.tui.core.model import Draft


@dataclass(frozen=True, slots=True)
class Suggestion:
    key: str
    value: JsonValue
    reason: str


type Rule = Callable[[Draft, Facts], Suggestion | None]


def strings(suggestion: Suggestion | None) -> tuple[str, ...]:
    """The value as a tuple of strings (one string becomes a 1-tuple)."""
    if suggestion is None:
        return ()
    value = suggestion.value
    if isinstance(value, tuple):
        return tuple(str(v) for v in value)
    return () if value is None else (str(value),)
