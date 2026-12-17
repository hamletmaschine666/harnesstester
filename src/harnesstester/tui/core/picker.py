"""The state of a picker and its transitions, kept pure so they can be tested without a
terminal. The shell only maps keys to these functions and draws ``views.picker.lines``."""

from __future__ import annotations

from dataclasses import dataclass, replace

from harnesstester.tui.core.prompt import Option, PromptKind, PromptSpec

CUSTOM = "\x00custom"
"""Value of the "other…" row that asks for a value not in the list."""


@dataclass(frozen=True, slots=True)
class PickerState:
    options: tuple[Option, ...]
    multi: bool
    cursor: int = 0
    chosen: tuple[str, ...] = ()
    """Selected values, in option order."""


def start(spec: PromptSpec) -> PickerState:
    options = (*spec.options, *((Option(CUSTOM, spec.custom),) if spec.custom else ()))
    extra = tuple(Option(v, v) for v in spec.default if v not in {o.value for o in options})
    options = (*extra, *options)
    values = [o.value for o in options]
    first = next((values.index(v) for v in spec.default if v in values), 0)
    multi = spec.kind is PromptKind.CHECKBOX
    chosen = tuple(v for v in values if v in spec.default) if multi else ()
    return PickerState(options, multi=multi, cursor=first, chosen=chosen)


def move(state: PickerState, step: int) -> PickerState:
    if not state.options:
        return state
    return replace(state, cursor=(state.cursor + step) % len(state.options))


def current(state: PickerState) -> str | None:
    return state.options[state.cursor].value if state.options else None


def toggle(state: PickerState) -> PickerState:
    value = current(state)
    if not state.multi or value is None or value == CUSTOM:
        return state
    picked = set(state.chosen) ^ {value}
    return replace(state, chosen=tuple(o.value for o in state.options if o.value in picked))


def add_custom(state: PickerState, value: str) -> PickerState:
    """Add a typed value as a chosen option just above the "other…" row."""
    if not value or value in {o.value for o in state.options}:
        return state
    at = len(state.options) - 1
    options = (*state.options[:at], Option(value, value), *state.options[at:])
    chosen = (*state.chosen, value) if state.multi else (value,)
    return replace(state, options=options, cursor=at, chosen=chosen)


def answer(state: PickerState) -> tuple[str, ...]:
    """The values Enter confirms: the checked ones, or the one under the cursor."""
    if state.multi:
        return state.chosen
    value = current(state)
    return (value,) if value is not None and value != CUSTOM else state.chosen[:1]
