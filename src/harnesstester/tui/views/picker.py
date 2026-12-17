"""Picker lines as (style, text) fragments, the formatted-text shape prompt_toolkit draws."""

from __future__ import annotations

from harnesstester.tui.core.picker import CUSTOM, PickerState
from harnesstester.tui.core.prompt import PromptSpec

type Fragments = list[tuple[str, str]]

POINTER = "\u276f"
"""Heavy right-pointing angle: the cursor row."""

HELP_MULTI = "↑↓ move · space toggles · enter accepts · esc back"
HELP_SINGLE = "↑↓ move · enter picks · esc back"


def _box(state: PickerState, value: str) -> str:
    if value == CUSTOM:
        return "    "
    if state.multi:
        return "[x] " if value in state.chosen else "[ ] "
    return ""


def lines(spec: PromptSpec, state: PickerState) -> Fragments:
    out: Fragments = [("bold", spec.title)]
    if spec.note:
        out.append(("fg:ansibrightblack", f"   ({spec.note})"))
    out.append(("", "\n"))
    width = max((len(o.label) for o in state.options), default=0)
    for index, option in enumerate(state.options):
        here = index == state.cursor
        out.append(("fg:ansicyan bold" if here else "", f"  {POINTER} " if here else "    "))
        out.append(("", _box(state, option.value)))
        out.append(("bold" if here else "", option.label.ljust(width)))
        if option.detail:
            out.append(("fg:ansibrightblack", f"  {option.detail}"))
        out.append(("", "\n"))
    out.append(("fg:ansibrightblack", HELP_MULTI if state.multi else HELP_SINGLE))
    return out
