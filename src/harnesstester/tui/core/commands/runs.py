"""Commands on runs: /run /runs /evaluate /report."""

from __future__ import annotations

from harnesstester.tui.core.actions import Action, Ask, Line, Notify, Perform, SelectRun
from harnesstester.tui.core.commands.base import Args, Command, keep_or_discard, needs_draft, say
from harnesstester.tui.core.display import RunsView, error
from harnesstester.tui.core.effects import LoadExperiment, Purpose, WriteReport
from harnesstester.tui.core.pending import ConfirmRun, PickEvaluators, PickRun
from harnesstester.tui.core.plans import validate
from harnesstester.tui.core.state import Session, current_fingerprint

ONLY = "--only"
MISSING = "--missing"
LATEST = "latest"
FORMATS = ("md", "csv")
NO_RUNS = "no runs yet: /run starts one"
TRY_EXPERIMENT = "hello-world"


def plan_run(session: Session, args: Args) -> tuple[Action, ...]:
    if session.running:
        return say("a run is already in progress")
    only = args[1] if len(args) > 1 and args[0] == ONLY else None
    if args and only is None:
        return say("usage: /run [--only <harness__model>]")
    slugs = tuple(a.slug for a in session.draft.agents)
    if only is not None and only not in slugs:
        return (Notify(error(f"no agent '{only}' (agents: {', '.join(slugs)})")),)
    confirm = Ask(ConfirmRun(current_fingerprint(session), only))
    return validate(session, Purpose.GATE, then=(confirm,))


def complete_run(session: Session, args: Args) -> tuple[str, ...]:
    if not args:
        return (ONLY,)
    return tuple(a.slug for a in session.draft.agents) if args == (ONLY,) else ()


def plan_try(session: Session, args: Args) -> tuple[Action, ...]:
    if args:
        return say("usage: /try")
    found = next((e for e in session.facts.experiments if e.name == TRY_EXPERIMENT), None)
    if found is None:
        where = session.facts.experiments_dir
        return say(f"no {TRY_EXPERIMENT} experiment in {where}; 'harnesstester try' explains")
    run = Line("/run")
    return keep_or_discard(session, (Perform((LoadExperiment(found.path, then=(run,)),)),))


def plan_runs(session: Session, args: Args) -> tuple[Action, ...]:
    runs = session.facts.runs
    if not runs:
        return say(NO_RUNS)
    return (Notify(RunsView(runs, session.selected_run)), Ask(PickRun()))


def plan_evaluate(session: Session, args: Args) -> tuple[Action, ...]:
    run = session.selected_run
    if run is None:
        line = " ".join(("/evaluate", *args))
        return (Ask(PickRun(line)),) if session.facts.runs else say(NO_RUNS)
    return (Ask(PickEvaluators(run, force=MISSING not in args)),)


def plan_report(session: Session, args: Args) -> tuple[Action, ...]:
    fmt = next((a for a in args if a in FORMATS), FORMATS[0])
    runs = session.facts.runs
    if not runs:
        return say(NO_RUNS)
    if LATEST in args:
        return (SelectRun(runs[0].path), Perform((WriteReport(runs[0].path, fmt),)))
    if session.selected_run is None:
        return (Ask(PickRun(f"/report {fmt}")),)
    return (Perform((WriteReport(session.selected_run, fmt),)),)


COMMANDS = (
    Command(
        "run",
        "/run [--only <agent>]",
        "save if needed, confirm the cost, run",
        needs_draft(plan_run),
        complete_run,
    ),
    Command(
        "try",
        "/try",
        "end-to-end check: open the hello-world experiment (1 small-model trial) and run it",
        plan_try,
    ),
    Command("runs", "/runs", "recent runs; pick one for /report and /evaluate", plan_runs),
    Command(
        "evaluate",
        "/evaluate [--missing]",
        "evaluate the selected run again",
        plan_evaluate,
        lambda s, a: (MISSING,),
    ),
    Command(
        "report",
        "/report [latest] [md|csv]",
        "write and show the selected run's report",
        plan_report,
        lambda s, a: (LATEST, *FORMATS),
    ),
)
