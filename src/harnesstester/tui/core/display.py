"""What to show, as data (design §5.9). ``views/`` turns these into rich renderables."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from harnesstester.tui.core.estimate import Estimate, PlannedTrial
from harnesstester.tui.core.facts import Facts, RunInfo
from harnesstester.tui.core.frozen import FrozenDict
from harnesstester.tui.core.issues import Issue


class Tone(StrEnum):
    INFO = "info"
    OK = "ok"
    WARN = "warn"
    ERROR = "error"
    HINT = "hint"


@dataclass(frozen=True, slots=True)
class Message:
    text: str
    tone: Tone = Tone.INFO


@dataclass(frozen=True, slots=True)
class DraftView:
    document: FrozenDict
    path: str | None
    dirty: bool


@dataclass(frozen=True, slots=True)
class DiffView:
    path: str
    lines: tuple[str, ...]
    """Unified diff lines, file -> draft; empty when they are equal."""


@dataclass(frozen=True, slots=True)
class IssuesView:
    issues: tuple[Issue, ...]


@dataclass(frozen=True, slots=True)
class PlanView:
    trials: tuple[PlannedTrial, ...]
    judges: tuple[str, ...]
    estimate: Estimate


@dataclass(frozen=True, slots=True)
class SummaryView:
    name: str
    estimate: Estimate
    issues: tuple[Issue, ...]


@dataclass(frozen=True, slots=True)
class StatusView:
    facts: Facts


@dataclass(frozen=True, slots=True)
class RunsView:
    runs: tuple[RunInfo, ...]
    selected: str | None


@dataclass(frozen=True, slots=True)
class HelpView:
    entries: tuple[tuple[str, str], ...]
    """(usage, summary) per command."""


@dataclass(frozen=True, slots=True)
class TextBlock:
    title: str
    text: str
    markdown: bool = False


type View = (
    Message
    | DraftView
    | DiffView
    | IssuesView
    | PlanView
    | SummaryView
    | StatusView
    | RunsView
    | HelpView
    | TextBlock
)


def info(text: str) -> Message:
    return Message(text, Tone.INFO)


def ok(text: str) -> Message:
    return Message(text, Tone.OK)


def warn(text: str) -> Message:
    return Message(text, Tone.WARN)


def error(text: str) -> Message:
    return Message(text, Tone.ERROR)


def hint(text: str) -> Message:
    return Message(text, Tone.HINT)
