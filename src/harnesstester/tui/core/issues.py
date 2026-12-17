"""Validation findings, and which wizard step owns each one."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class Severity(StrEnum):
    ERROR = "error"
    WARNING = "warning"


@dataclass(frozen=True, slots=True)
class Issue:
    path: str
    """Dotted field path as the loader reports it, e.g. ``agents.0.harness``."""
    message: str
    severity: Severity = Severity.ERROR


_STEP_OF_FIELD = {
    "name": "name",
    "description": "name",
    "results_dir": "name",
    "task": "task",
    "profile": "profile",
    "repeats": "repeats",
    "concurrency": "concurrency",
    "timeout_minutes": "concurrency",
    "evaluators": "evaluators",
}


def step_for(issue: Issue) -> str | None:
    """The wizard step to jump to for an issue, ``None`` when no step owns it."""
    parts = issue.path.split(".")
    if parts[0] == "agents":
        return "harnesses" if parts[-1] == "harness" else "models"
    if parts[0] == "evaluators" and "judges" in parts:
        return "judges"
    return _STEP_OF_FIELD.get(parts[0])


def errors(issues: tuple[Issue, ...]) -> tuple[Issue, ...]:
    return tuple(i for i in issues if i.severity is Severity.ERROR)
