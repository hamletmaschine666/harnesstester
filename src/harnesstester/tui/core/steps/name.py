"""Step: name (and the description, filled from the task when empty)."""

from __future__ import annotations

import re

from harnesstester.tui.core.facts import Facts
from harnesstester.tui.core.model import Draft
from harnesstester.tui.core.ops import Op, SetField
from harnesstester.tui.core.prompt import PromptKind, PromptSpec
from harnesstester.tui.core.steps.base import Interpretation, Step, first, note
from harnesstester.tui.core.suggest import lookup, strings

NAME_PATTERN = re.compile(r"^[a-z0-9-]+$")


def build_name(draft: Draft, facts: Facts) -> PromptSpec:
    hint = lookup("name", draft, facts)
    default = (draft.name,) if draft.name else strings(hint)
    return PromptSpec(PromptKind.TEXT, "Name", default=default, note=note(hint))


def interpret_name(values: tuple[str, ...], draft: Draft, facts: Facts) -> Interpretation:
    name = first(values)
    if not NAME_PATTERN.match(name):
        return f"name must use lowercase letters, digits and '-', not '{name}'"
    ops: list[Op] = [SetField("name", name)]
    description = lookup("description", draft, facts)
    if draft.description is None and description is not None:
        ops.append(SetField("description", first(strings(description))))
    return tuple(ops)


NAME = Step("name", "Name", build_name, interpret_name)
