"""Effects: what the core asks the shell to do, as data (design §5.8).

Each effect has exactly one performer in ``shell/performers.py``; its result comes back as
actions. ``then`` holds actions that ``update`` runs once the effect succeeded, which is how
steps are chained (validate, then confirm; save, then run) without the core waiting on I/O.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

from harnesstester.tui.core.display import View
from harnesstester.tui.core.frozen import FrozenDict

if TYPE_CHECKING:
    from harnesstester.tui.core.actions import Action


class Purpose(StrEnum):
    """Why facts are gathered or a draft is validated: decides what ``update`` does next."""

    QUIET = "quiet"
    """Store the result; show validation errors only."""
    REPORT = "report"
    """Store and show the result (``/validate``, ``/status``)."""
    STEP = "step"
    """After a wizard step: errors owned by that step send the wizard back to it."""
    FINAL = "final"
    """End of the wizard: summary, then ask to save."""
    GATE = "gate"
    """Run ``then`` only when there are no errors (``/run``, ``/plan``)."""


@dataclass(frozen=True, slots=True)
class Show:
    view: View


@dataclass(frozen=True, slots=True)
class GatherFacts:
    purpose: Purpose = Purpose.QUIET


@dataclass(frozen=True, slots=True)
class Validate:
    document: FrozenDict
    path: str
    """Where the draft lives or would be saved; relative paths resolve against its folder."""
    fingerprint: str
    purpose: Purpose
    step: str | None = None
    then: tuple[Action, ...] = ()


@dataclass(frozen=True, slots=True)
class SaveDraft:
    path: str
    document: FrozenDict
    fingerprint: str
    then: tuple[Action, ...] = ()


@dataclass(frozen=True, slots=True)
class LoadExperiment:
    path: str
    then: tuple[Action, ...] = ()


@dataclass(frozen=True, slots=True)
class Diff:
    path: str
    document: FrozenDict


@dataclass(frozen=True, slots=True)
class RunExperiment:
    path: str
    fingerprint: str
    """Fingerprint the user confirmed: the performer refuses when the file no longer matches."""
    only: str | None = None


@dataclass(frozen=True, slots=True)
class EvaluateRun:
    run_dir: str
    evaluators: tuple[str, ...]
    force: bool


@dataclass(frozen=True, slots=True)
class WriteReport:
    run_dir: str
    fmt: str


@dataclass(frozen=True, slots=True)
class Persist:
    recent_models: tuple[str, ...]
    last_draft: FrozenDict | None


type Effect = (
    Show
    | GatherFacts
    | Validate
    | SaveDraft
    | LoadExperiment
    | Diff
    | RunExperiment
    | EvaluateRun
    | WriteReport
    | Persist
)
