"""Questions waiting for an answer. Each knows its prompt and how to read the answer."""

from __future__ import annotations

from dataclasses import dataclass

from harnesstester.tui.core.actions import (
    Action,
    Ask,
    Line,
    Notify,
    Perform,
    SelectRun,
    StartWizard,
)
from harnesstester.tui.core.display import hint
from harnesstester.tui.core.effects import EvaluateRun, LoadExperiment
from harnesstester.tui.core.estimate import estimate, summary_line
from harnesstester.tui.core.plans import save, start_run
from harnesstester.tui.core.prompt import Option, PromptKind, PromptSpec, confirm, is_yes
from harnesstester.tui.core.state import Session, save_path
from harnesstester.tui.core.steps import ORDER
from harnesstester.tui.core.steps.groups import GROUPS

SMALL_RUN = 6
"""Runs up to this many trials are confirmed with Enter; larger ones need a typed yes."""


def _first(values: tuple[str, ...]) -> str:
    return values[0] if values else ""


@dataclass(frozen=True, slots=True)
class ConfirmSave:
    def prompt(self, session: Session) -> PromptSpec:
        return confirm(f"Write {save_path(session)}?", default_yes=True)

    def resolve(self, session: Session, values: tuple[str, ...]) -> tuple[Action, ...]:
        if not is_yes(values):
            return (Notify(hint("not saved: /save when ready, /show to look at it")),)
        return save(session, then=(Ask(AfterSave()),))


AFTER_SAVE = (
    Option("run", "run now", "/run"),
    Option("plan", "show the plan", "/plan"),
    Option("edit", "edit a step", "/edit"),
    Option("back", "back to the prompt"),
)


@dataclass(frozen=True, slots=True)
class AfterSave:
    def prompt(self, session: Session) -> PromptSpec:
        return PromptSpec(PromptKind.SELECT, "Then", AFTER_SAVE, ("back",))

    def resolve(self, session: Session, values: tuple[str, ...]) -> tuple[Action, ...]:
        choice = _first(values)
        return () if choice in {"back", ""} else (Line(f"/{choice}"),)


@dataclass(frozen=True, slots=True)
class ConfirmRun:
    fingerprint: str
    only: str | None = None

    def prompt(self, session: Session) -> PromptSpec:
        est = estimate(session.draft, session.facts, self.only)
        what = f" ({self.only})" if self.only else ""
        title = f"Run {est.trials} trial{'s' * (est.trials != 1)}{what} now?"
        return confirm(title, default_yes=est.trials <= SMALL_RUN, note=summary_line(est))

    def resolve(self, session: Session, values: tuple[str, ...]) -> tuple[Action, ...]:
        if not is_yes(values):
            return (Notify(hint("not started")),)
        return start_run(session, self.fingerprint, self.only)


@dataclass(frozen=True, slots=True)
class PickExperiment:
    def prompt(self, session: Session) -> PromptSpec:
        options = tuple(
            Option(e.path, e.name, f"task {e.task or '?'}") for e in session.facts.experiments
        )
        default = (options[0].value,) if options else ()
        return PromptSpec(PromptKind.SELECT, "Open experiment", options, default)

    def resolve(self, session: Session, values: tuple[str, ...]) -> tuple[Action, ...]:
        return (Perform((LoadExperiment(_first(values)),)),) if values else ()


@dataclass(frozen=True, slots=True)
class PickRun:
    then: str | None = None
    """Command line to run once a run is selected."""

    def prompt(self, session: Session) -> PromptSpec:
        options = tuple(
            Option(
                r.path,
                f"{r.experiment}/{r.run_id}",
                f"{r.status} · {r.trials} trials · {r.failed} failed",
            )
            for r in session.facts.runs
        )
        chosen = session.selected_run or (options[0].value if options else "")
        return PromptSpec(PromptKind.SELECT, "Run", options, (chosen,) if chosen else ())

    def resolve(self, session: Session, values: tuple[str, ...]) -> tuple[Action, ...]:
        if not values:
            return ()
        follow = (Line(self.then),) if self.then else ()
        return (SelectRun(_first(values)), *follow)


@dataclass(frozen=True, slots=True)
class PickEvaluators:
    run_dir: str
    force: bool

    def prompt(self, session: Session) -> PromptSpec:
        run = session.facts.run(self.run_dir)
        names = run.evaluators if run is not None else ()
        options = tuple(Option(n, n) for n in names)
        note = "re-runs evaluators that already have results" if self.force else ""
        return PromptSpec(PromptKind.CHECKBOX, "Evaluators", options, names, note)

    def resolve(self, session: Session, values: tuple[str, ...]) -> tuple[Action, ...]:
        if not values:
            return (Notify(hint("no evaluator picked")),)
        return (Perform((EvaluateRun(self.run_dir, values, self.force),)),)


@dataclass(frozen=True, slots=True)
class PickStep:
    def prompt(self, session: Session) -> PromptSpec:
        draft, facts = session.draft, session.facts
        steps = tuple(Option(s.name, s.title) for s in ORDER if s.applies(draft, facts))
        groups = tuple(Option(name, name, ", ".join(names)) for name, names in GROUPS.items())
        return PromptSpec(PromptKind.SELECT, "Edit which step", steps + groups, ())

    def resolve(self, session: Session, values: tuple[str, ...]) -> tuple[Action, ...]:
        name = _first(values)
        steps = GROUPS.get(name, (name,))
        return (StartWizard(steps),) if name else ()


@dataclass(frozen=True, slots=True)
class ConfirmDiscard:
    then: tuple[Action, ...]

    def prompt(self, session: Session) -> PromptSpec:
        return confirm(
            "The draft has unsaved changes. Discard them?",
            default_yes=False,
            note="/new --resume can restore the last draft",
        )

    def resolve(self, session: Session, values: tuple[str, ...]) -> tuple[Action, ...]:
        return self.then if is_yes(values) else (Notify(hint("kept the draft")),)


type Pending = (
    ConfirmSave
    | AfterSave
    | ConfirmRun
    | PickExperiment
    | PickRun
    | PickEvaluators
    | PickStep
    | ConfirmDiscard
)
