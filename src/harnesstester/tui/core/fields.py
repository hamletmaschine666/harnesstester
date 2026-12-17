"""Fields ``/set`` can change, and how their text values are parsed."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from harnesstester.tui.core.ops import SetField


class Kind(StrEnum):
    TEXT = "text"
    COUNT = "count"
    """A whole number >= 1."""
    OPTIONAL_COUNT = "optional count"
    """A whole number >= 1, or ``none`` to unset."""


@dataclass(frozen=True, slots=True)
class FieldSpec:
    name: str
    kind: Kind
    step: str
    """Wizard step that owns the field."""
    help: str


FIELDS: tuple[FieldSpec, ...] = (
    FieldSpec("name", Kind.TEXT, "name", "experiment name: lowercase letters, digits, '-'"),
    FieldSpec("description", Kind.TEXT, "name", "one line for reports"),
    FieldSpec("task", Kind.TEXT, "task", "task folder, relative to the experiment file"),
    FieldSpec("profile", Kind.TEXT, "profile", "toolchain profile name"),
    FieldSpec("repeats", Kind.COUNT, "repeats", "trials per agent"),
    FieldSpec("concurrency", Kind.COUNT, "concurrency", "trials at the same time"),
    FieldSpec(
        "timeout_minutes", Kind.OPTIONAL_COUNT, "concurrency", "agent timeout ('none' unsets)"
    ),
    FieldSpec("results_dir", Kind.TEXT, "name", "results folder (default: results)"),
)
BY_NAME = {spec.name: spec for spec in FIELDS}


def parse_set(field: str, text: str) -> SetField | str:
    """The op for ``/set <field> <text>``, or an error message."""
    spec = BY_NAME.get(field)
    if spec is None:
        return f"unknown field '{field}' (fields: {', '.join(BY_NAME)})"
    match spec.kind:
        case Kind.TEXT:
            return SetField(field, text) if text else f"{field} needs a value"
        case Kind.COUNT:
            return _count(field, text)
        case Kind.OPTIONAL_COUNT:
            return SetField(field, None) if text.lower() == "none" else _count(field, text)


def _count(field: str, text: str) -> SetField | str:
    if not text.isdigit() or int(text) < 1:
        return f"{field} must be a whole number >= 1, not '{text}'"
    return SetField(field, int(text))
