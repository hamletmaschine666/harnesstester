"""Steps: repeats and concurrency."""

from __future__ import annotations

from harnesstester.tui.core.facts import Facts
from harnesstester.tui.core.model import Draft
from harnesstester.tui.core.ops import SetField
from harnesstester.tui.core.prompt import PromptKind, PromptSpec
from harnesstester.tui.core.steps.base import Interpretation, Step, count, note
from harnesstester.tui.core.suggest import lookup, strings


def _number_prompt(
    field: str, title: str, current: int | None, draft: Draft, facts: Facts
) -> PromptSpec:
    hint = lookup(field, draft, facts)
    default = (str(current),) if current is not None else strings(hint)
    return PromptSpec(PromptKind.TEXT, title, default=default, note=note(hint))


def build_repeats(draft: Draft, facts: Facts) -> PromptSpec:
    return _number_prompt("repeats", "Repeats", draft.repeats, draft, facts)


def interpret_repeats(values: tuple[str, ...], draft: Draft, facts: Facts) -> Interpretation:
    value = count(values, "repeats")
    return value if isinstance(value, str) else (SetField("repeats", value),)


def build_concurrency(draft: Draft, facts: Facts) -> PromptSpec:
    return _number_prompt("concurrency", "Concurrency", draft.concurrency, draft, facts)


def interpret_concurrency(values: tuple[str, ...], draft: Draft, facts: Facts) -> Interpretation:
    value = count(values, "concurrency")
    return value if isinstance(value, str) else (SetField("concurrency", value),)


REPEATS = Step("repeats", "Repeats", build_repeats, interpret_repeats)
CONCURRENCY = Step("concurrency", "Concurrency", build_concurrency, interpret_concurrency)
