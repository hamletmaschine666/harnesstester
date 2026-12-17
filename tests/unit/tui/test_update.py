"""``update`` and the commands, driven with actions and stub effect results (no I/O)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

from harnesstester.tui.core.actions import (
    Action,
    Answer,
    Back,
    EndOfInput,
    EvaluationFinished,
    FactsGathered,
    Failed,
    Interrupt,
    Line,
    Loaded,
    RunFinished,
    Saved,
    Started,
    StartRun,
    Validated,
)
from harnesstester.tui.core.display import (
    DraftView,
    HelpView,
    IssuesView,
    Message,
    PlanView,
    RunsView,
    StatusView,
    SummaryView,
    Tone,
)
from harnesstester.tui.core.document import fingerprint, to_document
from harnesstester.tui.core.effects import (
    Diff,
    Effect,
    EvaluateRun,
    GatherFacts,
    LoadExperiment,
    Persist,
    Purpose,
    RunExperiment,
    SaveDraft,
    Show,
    Validate,
    WriteReport,
)
from harnesstester.tui.core.frozen import freeze_map
from harnesstester.tui.core.issues import Issue, Severity
from harnesstester.tui.core.model import Draft
from harnesstester.tui.core.pending import (
    AfterSave,
    ConfirmDiscard,
    ConfirmRun,
    ConfirmSave,
    PickEvaluators,
    PickExperiment,
    PickRun,
    PickStep,
)
from harnesstester.tui.core.prompts import prompt_for, toolbar
from harnesstester.tui.core.state import Session, initial, is_dirty
from harnesstester.tui.core.update import update

from .factories import SONNET, make_draft, make_facts

FACTS = make_facts()
DRAFT = make_draft()


def act(session: Session, *actions: Action) -> tuple[Session, tuple[Effect, ...]]:
    effects: tuple[Effect, ...] = ()
    for action in actions:
        session, more = update(session, action)
        effects += more
    return session, effects


def shown(effects: tuple[Effect, ...]) -> list[object]:
    return [e.view for e in effects if isinstance(e, Show)]


def texts(effects: tuple[Effect, ...]) -> str:
    return "\n".join(v.text for v in shown(effects) if isinstance(v, Message))


def of[E](kind: type[E], effects: tuple[Effect, ...]) -> E:
    return next(e for e in effects if isinstance(e, kind))


def with_draft(draft: Draft = DRAFT, *, saved: bool = True) -> Session:
    return Session(FACTS, draft, fingerprint(draft) if saved else None)


Stub = Callable[[Effect], tuple[Action, ...]]


def drive(
    session: Session, actions: tuple[Action, ...], stub: Stub
) -> tuple[Session, list[Effect]]:
    """Like the runtime: effects are answered by ``stub`` until none are left."""
    log: list[Effect] = []
    for action in actions:
        session, effects = update(session, action)
        pending = list(effects)
        while pending:
            effect = pending.pop(0)
            log.append(effect)
            for result in stub(effect):
                session, more = update(session, result)
                pending = list(more) + pending
    return session, log


def valid(effect: Effect) -> tuple[Action, ...]:
    """Every validation passes, every save writes; other effects do nothing."""
    match effect:
        case Validate():
            return (Validated((), effect.fingerprint, effect.purpose, effect.step, effect.then),)
        case SaveDraft():
            return (Saved(effect.path, effect.fingerprint, True, effect.then),)
        case _:
            return ()


# --- input ---------------------------------------------------------------------------------


def test_start_shows_the_status_and_a_hint() -> None:
    _, effects = act(initial(FACTS), Started())
    assert isinstance(shown(effects)[0], StatusView) and "/new" in texts(effects)


def test_plain_text_and_unknown_commands_get_hints() -> None:
    session = initial(FACTS)
    assert "commands start with '/'" in texts(act(session, Line("hello"))[1])
    assert "did you mean /show?" in texts(act(session, Line("/shw"))[1])
    assert "/help lists" in texts(act(session, Line("/zzz"))[1])
    assert "cannot read the line" in texts(act(session, Line('/set name "x'))[1])
    assert act(session, Line("   "))[1] == ()


def test_draft_commands_need_a_draft() -> None:
    for line in (
        "/show",
        "/set repeats 1",
        "/save",
        "/run",
        "/edit",
        "/plan",
        "/validate",
        "/diff",
    ):
        assert "no draft yet" in texts(act(initial(FACTS), Line(line))[1]), line


def test_help_status_quit_and_ctrl_d() -> None:
    session = initial(FACTS)
    assert isinstance(shown(act(session, Line("/help"))[1])[0], HelpView)
    assert of(GatherFacts, act(session, Line("/status"))[1]).purpose is Purpose.REPORT
    done, effects = act(with_draft(), EndOfInput())
    assert done.done and of(Persist, effects).recent_models[0] == SONNET
    assert of(Persist, act(session, Line("/quit"))[1]).last_draft is None


def test_ctrl_c_and_esc() -> None:
    assert "/quit" in texts(act(initial(FACTS), Interrupt())[1])
    asking = replace(initial(FACTS), pending=PickExperiment())
    assert act(asking, Interrupt())[0].pending is None
    assert act(asking, Back())[0].pending is None
    in_wizard = act(initial(FACTS), Line("/new"))[0]
    left, effects = act(in_wizard, Interrupt())
    assert left.wizard is None and "left the wizard" in texts(effects)
    assert act(in_wizard, Back())[0].wizard is None


# --- draft commands ------------------------------------------------------------------------


def test_set_changes_one_field_and_validates_quietly() -> None:
    session, effects = act(with_draft(), Line("/set repeats 3"))
    assert session.draft.repeats == 3 and is_dirty(session)
    assert "repeats: 2 → 3" in texts(effects) and "6 trials" in texts(effects)
    assert of(Validate, effects).purpose is Purpose.QUIET
    assert "already 2" in texts(act(with_draft(), Line("/set repeats 2"))[1])
    assert "usage: /set" in texts(act(with_draft(), Line("/set repeats"))[1])
    assert "must be a whole number" in texts(act(with_draft(), Line("/set repeats x"))[1])
    timeout, _ = act(with_draft(), Line("/set timeout_minutes none"))
    assert timeout.draft.timeout_minutes is None


def test_show_diff_validate_plan() -> None:
    session = with_draft(make_draft(source_path="experiments/a.yaml"))
    view = shown(act(session, Line("/show"))[1])[0]
    assert isinstance(view, DraftView) and view.path == "experiments/a.yaml" and not view.dirty
    assert of(Diff, act(session, Line("/diff"))[1]).path == "experiments/a.yaml"
    assert "not saved yet" in texts(act(with_draft(saved=False), Line("/diff"))[1])
    assert of(Validate, act(session, Line("/validate"))[1]).purpose is Purpose.REPORT
    plan = of(Validate, act(session, Line("/plan"))[1])
    assert plan.purpose is Purpose.GATE and plan.path == "experiments/a.yaml"
    _, effects = act(session, Validated((), plan.fingerprint, Purpose.GATE, then=plan.then))
    assert isinstance(shown(effects)[0], PlanView)


def test_validation_results_by_purpose() -> None:
    session = with_draft()
    fp = fingerprint(DRAFT)
    bad = (Issue("repeats", "too many"), Issue("x", "hm", Severity.WARNING))
    stored, effects = act(session, Validated(bad, fp, Purpose.QUIET))
    assert stored.issues == bad and isinstance(shown(effects)[0], IssuesView)
    assert act(session, Validated(bad[1:], fp, Purpose.QUIET))[1] == ()
    assert isinstance(shown(act(session, Validated((), fp, Purpose.REPORT))[1])[0], IssuesView)
    assert act(session, Validated(bad, "stale", Purpose.REPORT)) == (session, ())
    gate, effects = act(session, Validated(bad, fp, Purpose.GATE, then=(Line("/help"),)))
    assert not any(isinstance(v, HelpView) for v in shown(effects))
    assert "1 error" in toolbar(gate)


def test_toolbar() -> None:
    assert toolbar(initial(FACTS)).startswith("no draft")
    line = toolbar(replace(with_draft(saved=False), selected_run="results/a/r1"))
    assert "stock-events-2 · unsaved · not checked" in line and "run: r1" in line
    checked = act(with_draft(), Validated((), fingerprint(DRAFT), Purpose.QUIET))[0]
    assert "saved · valid" in toolbar(checked)


# --- the wizard ----------------------------------------------------------------------------


def test_new_runs_the_wizard_to_a_saved_file() -> None:
    answers = [Line("/new")] + [Answer(())] * 0
    session, log = drive(initial(FACTS), tuple(answers), valid)
    assert session.wizard is not None and prompt_for(session).title.startswith("Task")  # type: ignore[union-attr]
    while session.wizard is not None:
        spec = prompt_for(session)
        assert spec is not None
        session, more = drive(session, (Answer(spec.default),), valid)
        log += more
    assert isinstance(session.pending, ConfirmSave)
    assert any(isinstance(v, SummaryView) for e in log if isinstance(e, Show) for v in [e.view])
    session, more = drive(session, (Answer(("yes",)),), valid)
    save = of(SaveDraft, tuple(more))
    assert save.path == "experiments/stock-events-2.yaml"
    assert session.draft.source_path == save.path and not is_dirty(session)
    assert isinstance(session.pending, AfterSave)
    session, _ = drive(session, (Answer(("back",)),), valid)
    assert session.pending is None
    assert to_document(session.draft)["repeats"] == 3


def test_a_wrong_answer_is_shown_and_asked_again() -> None:
    session = act(initial(FACTS), Line("/new"))[0]
    again, effects = act(session, Answer(("nope",)))
    assert again.wizard == session.wizard and "unknown task" in texts(effects)


def test_step_errors_send_the_wizard_back() -> None:
    session = act(initial(FACTS), Line("/new"))[0]
    session, effects = act(session, Answer(("stock-events",)))
    step = of(Validate, effects)
    assert step.purpose is Purpose.STEP and step.step == "task"
    issue = Issue("task", "no such folder")
    back, effects = act(session, Validated((issue,), step.fingerprint, Purpose.STEP, "task"))
    assert prompt_for(back).title.startswith("Task")  # type: ignore[union-attr]
    other = Issue("name", "missing")
    stays, _ = act(session, Validated((other,), step.fingerprint, Purpose.STEP, "task"))
    assert prompt_for(stays).title == "Profile"  # type: ignore[union-attr]


def test_final_errors_restart_the_owning_step() -> None:
    session = with_draft()
    fp = fingerprint(DRAFT)
    fixed, effects = act(session, Validated((Issue("profile", "unknown"),), fp, Purpose.FINAL))
    assert "back to step 'profile'" in texts(effects)
    assert fixed.wizard is not None and prompt_for(fixed).title == "Profile"  # type: ignore[union-attr]
    unowned, _ = act(session, Validated((Issue("", "broken"),), fp, Purpose.FINAL))
    assert unowned.wizard is None and unowned.pending is None


def test_edit_one_step_or_a_group() -> None:
    session = with_draft()
    assert isinstance(act(session, Line("/edit"))[0].pending, PickStep)
    assert act(session, Line("/edit agents"))[0].wizard.names == ("harnesses", "models", "effort")  # type: ignore[union-attr]
    assert "no step 'x'" in texts(act(session, Line("/edit x"))[1])
    picked, _ = act(session, Line("/edit"), Answer(("run",)))
    assert picked.wizard.names == ("repeats", "concurrency")  # type: ignore[union-attr]
    assert act(session, Line("/edit"), Answer(()))[0].wizard is None
    spec = PickStep().prompt(session)
    assert "judges" in [o.value for o in spec.options]


def test_new_asks_before_discarding_changes_and_can_resume() -> None:
    dirty = with_draft(saved=False)
    asked = act(dirty, Line("/new"))[0]
    assert isinstance(asked.pending, ConfirmDiscard)
    assert act(asked, Answer(("no",)))[0].draft == DRAFT
    fresh = act(asked, Answer(("yes",)))[0]
    assert fresh.draft == Draft() and fresh.wizard is not None
    assert "no earlier draft" in texts(act(initial(FACTS), Line("/new --resume"))[1])
    last = freeze_map(to_document(DRAFT))
    resumed = act(initial(make_facts(last_draft=last)), Line("/new --resume"))[0]
    assert resumed.draft.name == DRAFT.name


# --- files ---------------------------------------------------------------------------------


def test_open_with_a_picker_or_a_path() -> None:
    session = initial(FACTS)
    asked = act(session, Line("/open"))[0]
    assert isinstance(asked.pending, PickExperiment)
    assert PickExperiment().prompt(asked).default == ("experiments/stock-events-1.yaml",)
    load = of(LoadExperiment, act(asked, Answer(("experiments/smoke-python.yaml",)))[1])
    assert load.path == "experiments/smoke-python.yaml"
    assert of(LoadExperiment, act(session, Line("/open x.yaml"))[1]).path == "x.yaml"
    assert "no experiments" in texts(act(initial(make_facts(experiments=())), Line("/open"))[1])
    assert act(asked, Answer(()))[1] == ()


def test_loaded_replaces_the_draft_and_validates() -> None:
    data = freeze_map(to_document(DRAFT))
    session, effects = act(initial(FACTS), Loaded("experiments/a.yaml", data))
    assert session.draft.source_path == "experiments/a.yaml" and not is_dirty(session)
    assert "opened experiments/a.yaml" in texts(effects)
    assert of(Validate, effects).purpose is Purpose.QUIET


def test_save_to_the_default_or_a_given_path() -> None:
    session = with_draft(saved=False)
    assert of(SaveDraft, act(session, Line("/save"))[1]).path == "experiments/stock-events-2.yaml"
    assert of(SaveDraft, act(session, Line("/save other.yaml"))[1]).path == "other.yaml"
    unnamed = with_draft(make_draft(name=None), saved=False)
    assert "no name yet" in texts(act(unnamed, Line("/save"))[1])
    saved, effects = act(session, Saved("x.yaml", fingerprint(DRAFT), False))
    assert "x.yaml is up to date" in texts(effects) and of(Persist, effects)
    assert not is_dirty(saved)
    assert "not saved" in texts(act(replace(session, pending=ConfirmSave()), Answer(("no",)))[1])
    after = replace(session, pending=AfterSave())
    assert of(Validate, act(after, Answer(("plan",)))[1]).purpose is Purpose.GATE


# --- runs ----------------------------------------------------------------------------------


def test_run_validates_confirms_saves_and_starts() -> None:
    session = with_draft(saved=False)
    session, log = drive(session, (Line("/run"),), valid)
    assert isinstance(session.pending, ConfirmRun)
    spec = prompt_for(session)
    assert spec is not None and spec.title == "Run 4 trials now?" and spec.default == ("yes",)
    session, log = drive(session, (Answer(("yes",)),), valid)
    assert [type(e) for e in log] == [SaveDraft, Show, Persist, RunExperiment]
    assert session.running
    assert "already in progress" in texts(act(session, Line("/run"))[1])
    done, effects = act(session, RunFinished("results/x/r", "done", ok=True))
    assert not done.running and done.selected_run == "results/x/r"
    assert of(GatherFacts, effects).purpose is Purpose.QUIET
    assert act(session, RunFinished(None, "interrupted", ok=False))[0].selected_run is None


def test_run_only_one_agent_and_refuses_unknown_agents() -> None:
    session = with_draft()
    only = "opencode__anthropic-claude-sonnet-5-5"
    asked, _ = drive(session, (Line(f"/run --only {only}"),), valid)
    assert asked.pending == ConfirmRun(fingerprint(DRAFT), only)
    assert prompt_for(asked).title == f"Run 2 trials ({only}) now?"  # type: ignore[union-attr]
    _, log = drive(asked, (Answer(("yes",)),), valid)
    assert of(RunExperiment, tuple(log)).only == only  # saved already: no SaveDraft
    assert "no agent 'x'" in texts(act(session, Line("/run --only x"))[1])
    assert "usage: /run" in texts(act(session, Line("/run now"))[1])
    assert "not started" in texts(act(asked, Answer(("no",)))[1])


def test_run_guard_refuses_a_changed_draft() -> None:
    session = with_draft()
    _, effects = act(session, StartRun("experiments/a.yaml", "other-fingerprint"))
    assert "changed after you confirmed" in texts(effects)
    unnamed = with_draft(make_draft(name=None), saved=False)
    assert "no name yet" in texts(
        act(replace(unnamed, pending=ConfirmRun("f")), Answer(("yes",)))[1]
    )


def test_runs_evaluate_and_report() -> None:
    session = initial(FACTS)
    listed, effects = act(session, Line("/runs"))
    assert isinstance(shown(effects)[0], RunsView) and isinstance(listed.pending, PickRun)
    picked, effects = act(listed, Answer((FACTS.runs[1].path,)))
    assert picked.selected_run == FACTS.runs[1].path and "selected run smoke-python" in texts(
        effects
    )
    assert isinstance(act(session, Line("/evaluate"))[0].pending, PickRun)
    chained, _ = act(session, Line("/evaluate --missing"), Answer((FACTS.runs[0].path,)))
    assert chained.pending == PickEvaluators(FACTS.runs[0].path, force=False)
    spec = PickEvaluators(FACTS.runs[0].path, force=True).prompt(chained)
    assert spec.default == ("build_test", "arch_judge") and spec.note
    evaluate = of(EvaluateRun, act(chained, Answer(("build_test",)))[1])
    assert evaluate.evaluators == ("build_test",) and not evaluate.force
    assert "no evaluator picked" in texts(act(chained, Answer(()))[1])
    report = of(WriteReport, act(picked, Line("/report csv"))[1])
    assert report == WriteReport(FACTS.runs[1].path, "csv")
    latest, effects = act(session, Line("/report latest"))
    assert latest.selected_run == FACTS.runs[0].path and of(WriteReport, effects).fmt == "md"
    assert isinstance(act(session, Line("/report"))[0].pending, PickRun)
    none = initial(make_facts(runs=()))
    for line in ("/runs", "/evaluate", "/report"):
        assert "no runs yet" in texts(act(none, Line(line))[1])
    assert PickRun().prompt(none).options == ()


def test_results_of_long_work() -> None:
    session = replace(with_draft(), running=True)
    assert not act(session, Failed("boom"))[0].running
    _, effects = act(session, EvaluationFinished("r", "2 scores", ok=False))
    assert of(GatherFacts, effects) and "2 scores" in texts(effects)
    errors = [v for v in shown(effects) if isinstance(v, Message) and v.tone is Tone.ERROR]
    assert errors
    newer = make_facts(version="10")
    updated, effects = act(session, FactsGathered(newer, Purpose.QUIET))
    assert updated.facts.version == "10" and effects == ()
    assert isinstance(shown(act(session, FactsGathered(newer, Purpose.REPORT))[1])[0], StatusView)


def test_select_run_outside_the_facts() -> None:
    from harnesstester.tui.core.actions import SelectRun

    assert "selected run x/y" in texts(act(initial(FACTS), SelectRun("x/y"))[1])
