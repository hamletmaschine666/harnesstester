"""Commands on the draft: /new /edit /set /show /diff /validate /plan."""

from __future__ import annotations

from harnesstester.tui.core.actions import Action, Apply, Ask, Notify, Perform, Replace, StartWizard
from harnesstester.tui.core.commands.base import Args, Command, keep_or_discard, needs_draft, say
from harnesstester.tui.core.display import DraftView, PlanView, error, info
from harnesstester.tui.core.document import from_document, to_document
from harnesstester.tui.core.effects import Diff, Purpose
from harnesstester.tui.core.estimate import estimate, judges, summary_line, trials
from harnesstester.tui.core.fields import BY_NAME, parse_set
from harnesstester.tui.core.model import Draft
from harnesstester.tui.core.ops import apply
from harnesstester.tui.core.pending import PickStep
from harnesstester.tui.core.plans import validate
from harnesstester.tui.core.state import Session, document, is_dirty
from harnesstester.tui.core.steps import NAMES, STEPS
from harnesstester.tui.core.steps.groups import GROUPS

RESUME = "--resume"


def plan_new(session: Session, args: Args) -> tuple[Action, ...]:
    last = session.facts.last_draft
    if RESUME in args and last is None:
        return say("there is no earlier draft to resume")
    draft = from_document(last) if RESUME in args and last is not None else Draft()
    return keep_or_discard(session, (Replace(draft), StartWizard(NAMES)))


def plan_edit(session: Session, args: Args) -> tuple[Action, ...]:
    if not args:
        return (Ask(PickStep()),)
    name = args[0]
    steps = GROUPS.get(name) or ((name,) if name in STEPS else None)
    if steps is None:
        return (Notify(error(f"no step '{name}' (steps: {', '.join(edit_names())})")),)
    return (StartWizard(steps),)


def edit_names() -> tuple[str, ...]:
    return (*NAMES, *GROUPS)


def plan_set(session: Session, args: Args) -> tuple[Action, ...]:
    if len(args) < 2:
        return say("usage: /set <field> <value>   fields: " + ", ".join(BY_NAME))
    field, text = args[0], " ".join(args[1:])
    op = parse_set(field, text)
    if isinstance(op, str):
        return (Notify(error(op)),)
    before = to_document(session.draft).get(field, "unset")
    after = "unset" if op.value is None else op.value
    changed = session.draft if before == after else None
    note = f"{field}: {before} → {after}" if changed is None else f"{field} is already {after}"
    est = estimate(apply(session.draft, op), session.facts)
    tail = f"  ({summary_line(est)})" if field == "repeats" and est.trials else ""
    return (Notify(info(note + tail)), Apply((op,)))


def complete_set(session: Session, args: Args) -> tuple[str, ...]:
    if not args:
        return tuple(BY_NAME)
    values = {
        "task": tuple(t.ref for t in session.facts.tasks),
        "profile": tuple(p.name for p in session.facts.profiles),
        "timeout_minutes": ("none",),
    }
    return values.get(args[0], ()) if len(args) == 1 else ()


def plan_show(session: Session, args: Args) -> tuple[Action, ...]:
    view = DraftView(document(session), session.draft.source_path, is_dirty(session))
    return (Notify(view),)


def plan_diff(session: Session, args: Args) -> tuple[Action, ...]:
    path = session.draft.source_path
    if path is None:
        return say("the draft is not saved yet: /save writes it, /show shows it")
    return (Perform((Diff(path, document(session)),)),)


def plan_validate(session: Session, args: Args) -> tuple[Action, ...]:
    return validate(session, Purpose.REPORT)


def plan_plan(session: Session, args: Args) -> tuple[Action, ...]:
    draft = session.draft
    view = PlanView(trials(draft), judges(draft), estimate(draft, session.facts))
    return validate(session, Purpose.GATE, then=(Notify(view),))


COMMANDS = (
    Command(
        "new",
        "/new [--resume]",
        "set up a new experiment step by step",
        plan_new,
        lambda s, a: (RESUME,),
    ),
    Command(
        "edit",
        "/edit [step]",
        "change one step of the draft (or: agents, run)",
        needs_draft(plan_edit),
        lambda s, a: () if a else edit_names(),
    ),
    Command(
        "set",
        "/set <field> <value>",
        "change one field directly",
        needs_draft(plan_set),
        complete_set,
    ),
    Command("show", "/show", "the draft as YAML", needs_draft(plan_show)),
    Command("diff", "/diff", "the draft against its file", needs_draft(plan_diff)),
    Command(
        "validate",
        "/validate",
        "check the draft like `harnesstester validate`",
        needs_draft(plan_validate),
    ),
    Command("plan", "/plan", "trials, judge calls and a rough cost", needs_draft(plan_plan)),
)
