"""Wizard navigation as a pure state machine over step names (design §5.6).

Steps whose ``applies`` is false are skipped in both directions. ``/edit <step>`` is a wizard
over one step; ``/new`` one over all of them.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from harnesstester.tui.core.facts import Facts
from harnesstester.tui.core.model import Draft
from harnesstester.tui.core.steps import STEPS, Step


@dataclass(frozen=True, slots=True)
class WizardState:
    names: tuple[str, ...]
    index: int = 0
    answered: tuple[str, ...] = ()
    """Steps answered so far, in order."""

    @property
    def finished(self) -> bool:
        return self.index >= len(self.names)


def current(state: WizardState) -> Step | None:
    return None if state.finished else STEPS[state.names[state.index]]


def _applies(state: WizardState, index: int, draft: Draft, facts: Facts) -> bool:
    return STEPS[state.names[index]].applies(draft, facts)


def _seek(state: WizardState, start: int, draft: Draft, facts: Facts) -> WizardState:
    """The first step at or after ``start`` that applies (or the end)."""
    index = start
    while index < len(state.names) and not _applies(state, index, draft, facts):
        index += 1
    return replace(state, index=index)


def start(names: tuple[str, ...], draft: Draft, facts: Facts) -> WizardState:
    return _seek(WizardState(names), 0, draft, facts)


def advance(state: WizardState, draft: Draft, facts: Facts) -> WizardState:
    """After the current step was answered (``draft`` already holds the answer)."""
    name = state.names[state.index]
    answered = (*(n for n in state.answered if n != name), name)
    return _seek(replace(state, answered=answered), state.index + 1, draft, facts)


def back(state: WizardState, draft: Draft, facts: Facts) -> WizardState | None:
    """The previous step that applies; ``None`` when there is none (leave the wizard)."""
    index = state.index - 1
    while index >= 0 and not _applies(state, index, draft, facts):
        index -= 1
    return replace(state, index=index) if index >= 0 else None


def jump(state: WizardState, name: str) -> WizardState:
    """Go to ``name``; a step outside this wizard is appended so it can be fixed."""
    if name in state.names:
        return replace(state, index=state.names.index(name))
    return replace(state, names=(*state.names, name), index=len(state.names))
