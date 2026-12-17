"""A wizard step: three pure functions over the draft and the facts (design §5.6)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from harnesstester.tui.core.facts import Facts
from harnesstester.tui.core.model import Draft
from harnesstester.tui.core.ops import Op
from harnesstester.tui.core.prompt import PromptSpec
from harnesstester.tui.core.suggest import Suggestion

type Interpretation = tuple[Op, ...] | str
"""The ops an answer stands for, or an error message (the step is asked again)."""


def always(draft: Draft, facts: Facts) -> bool:
    return True


@dataclass(frozen=True, slots=True)
class Step:
    name: str
    title: str
    build: Callable[[Draft, Facts], PromptSpec]
    interpret: Callable[[tuple[str, ...], Draft, Facts], Interpretation]
    applies: Callable[[Draft, Facts], bool] = always


def note(suggestion: Suggestion | None) -> str:
    return "" if suggestion is None else suggestion.reason


def first(values: tuple[str, ...]) -> str:
    return values[0].strip() if values else ""


def count(values: tuple[str, ...], what: str) -> int | str:
    text = first(values)
    if not text.isdigit() or int(text) < 1:
        return f"{what} must be a whole number >= 1, not '{text}'"
    return int(text)
