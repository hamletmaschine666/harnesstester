"""Actions: everything ``update`` reacts to (design §5.8).

Three kinds: input from the user, plans made by commands and pickers, and results of effects.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from harnesstester.tui.core.display import View
from harnesstester.tui.core.effects import Effect, Purpose
from harnesstester.tui.core.facts import Facts
from harnesstester.tui.core.frozen import FrozenDict
from harnesstester.tui.core.issues import Issue
from harnesstester.tui.core.model import Draft
from harnesstester.tui.core.ops import Op

if TYPE_CHECKING:
    from harnesstester.tui.core.pending import Pending

# --- input ---------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Started:
    """The shell is up; facts are gathered."""


@dataclass(frozen=True, slots=True)
class Line:
    """A line typed at the prompt (also used to chain commands)."""

    text: str


@dataclass(frozen=True, slots=True)
class Answer:
    """The answer to the current prompt (wizard step or pending question)."""

    values: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Back:
    """Esc in a picker."""


@dataclass(frozen=True, slots=True)
class Interrupt:
    """Ctrl-C."""


@dataclass(frozen=True, slots=True)
class EndOfInput:
    """Ctrl-D, or the end of a script."""


# --- plans ---------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Apply:
    ops: tuple[Op, ...]


@dataclass(frozen=True, slots=True)
class Replace:
    """A new draft, e.g. ``/new`` or a loaded file; ``saved`` is its fingerprint on disk."""

    draft: Draft
    saved: str | None = None


@dataclass(frozen=True, slots=True)
class Notify:
    view: View


@dataclass(frozen=True, slots=True)
class StartWizard:
    steps: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Ask:
    pending: Pending


@dataclass(frozen=True, slots=True)
class Perform:
    effects: tuple[Effect, ...]


@dataclass(frozen=True, slots=True)
class StartRun:
    path: str
    fingerprint: str
    only: str | None = None


@dataclass(frozen=True, slots=True)
class SelectRun:
    path: str


@dataclass(frozen=True, slots=True)
class Quit:
    pass


# --- results -------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class FactsGathered:
    facts: Facts
    purpose: Purpose


@dataclass(frozen=True, slots=True)
class Validated:
    issues: tuple[Issue, ...]
    fingerprint: str
    purpose: Purpose
    step: str | None = None
    then: tuple[Action, ...] = ()


@dataclass(frozen=True, slots=True)
class Saved:
    path: str
    fingerprint: str
    changed: bool
    then: tuple[Action, ...] = ()


@dataclass(frozen=True, slots=True)
class Loaded:
    path: str
    data: FrozenDict
    then: tuple[Action, ...] = ()


@dataclass(frozen=True, slots=True)
class Failed:
    message: str


@dataclass(frozen=True, slots=True)
class RunFinished:
    run_dir: str | None
    message: str
    ok: bool


@dataclass(frozen=True, slots=True)
class EvaluationFinished:
    run_dir: str
    message: str
    ok: bool


type Action = (
    Started
    | Line
    | Answer
    | Back
    | Interrupt
    | EndOfInput
    | Apply
    | Replace
    | Notify
    | StartWizard
    | Ask
    | Perform
    | StartRun
    | SelectRun
    | Quit
    | FactsGathered
    | Validated
    | Saved
    | Loaded
    | Failed
    | RunFinished
    | EvaluationFinished
)
