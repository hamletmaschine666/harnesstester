"""Descriptions of what to ask the user. The shell turns them into real pickers."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class PromptKind(StrEnum):
    SELECT = "select"
    """Pick one option."""
    CHECKBOX = "checkbox"
    """Pick any number of options; the answer is the full selection."""
    TEXT = "text"
    """Free text; an empty answer takes the default."""
    CONFIRM = "confirm"
    """Yes or no; the answer is ``("yes",)`` or ``("no",)``."""


YES = "yes"
NO = "no"


@dataclass(frozen=True, slots=True)
class Option:
    value: str
    label: str
    detail: str = ""


@dataclass(frozen=True, slots=True)
class PromptSpec:
    kind: PromptKind
    title: str
    options: tuple[Option, ...] = ()
    default: tuple[str, ...] = ()
    """Pre-selected option values, or the default text / ``yes`` / ``no``."""
    note: str = ""
    """Why the default was chosen, shown in grey."""
    custom: str = ""
    """When set, the picker lets the user add a value not in ``options`` (label of that entry)."""


def confirm(title: str, *, default_yes: bool, note: str = "") -> PromptSpec:
    return PromptSpec(PromptKind.CONFIRM, title, default=(YES if default_yes else NO,), note=note)


def is_yes(values: tuple[str, ...]) -> bool:
    return values[:1] == (YES,)
