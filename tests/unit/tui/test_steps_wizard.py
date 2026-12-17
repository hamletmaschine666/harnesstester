"""Wizard steps (build and interpret) and navigation (design §5.6)."""

from __future__ import annotations

from harnesstester.tui.core import wizard
from harnesstester.tui.core.model import Draft, EvaluatorDraft
from harnesstester.tui.core.ops import (
    SetAgents,
    SetEvaluators,
    SetEvaluatorSettings,
    SetField,
    apply_all,
)
from harnesstester.tui.core.prompt import PromptKind
from harnesstester.tui.core.steps import NAMES, STEPS

from .factories import JUDGE_SETTINGS, SONNET, TERRA, agent, make_draft, make_facts

FACTS = make_facts()


def answer(step: str, draft: Draft, *values: str) -> Draft | str:
    result = STEPS[step].interpret(values, draft, FACTS)
    return result if isinstance(result, str) else apply_all(draft, result)


def test_task_step_offers_tasks_and_sets_the_reference() -> None:
    spec = STEPS["task"].build(Draft(), FACTS)
    assert spec.kind is PromptKind.SELECT and spec.default == ("stock-events",) and spec.note
    assert "hidden acceptance tests" in spec.options[0].detail
    assert spec.options[1].detail == "instruction only"
    assert answer("task", Draft(), "stock-events") == Draft(task="../tasks/stock-events")
    assert answer("task", Draft(), "nope") == "unknown task 'nope'"
    assert STEPS["task"].build(make_draft(), FACTS).default == ("stock-events",)


def test_profile_step() -> None:
    spec = STEPS["profile"].build(Draft(task="../tasks/stock-events"), FACTS)
    assert spec.default == ("java-maven",)
    assert answer("profile", Draft(), "python-uv") == Draft(profile="python-uv")
    assert answer("profile", Draft(), "rust") == "unknown profile 'rust'"


def test_harnesses_and_models_build_the_agent_grid() -> None:
    spec = STEPS["harnesses"].build(Draft(), FACTS)
    assert spec.kind is PromptKind.CHECKBOX and "oracle" not in spec.default
    assert dict((o.value, o.detail) for o in spec.options)["oracle"] == "reference solution"
    draft = answer("harnesses", Draft(), "opencode", "oracle")
    assert isinstance(draft, Draft)
    assert [(a.harness, a.model) for a in draft.agents] == [
        ("opencode", SONNET),
        ("oracle", "reference"),
    ]
    draft = answer("models", draft, SONNET, TERRA)
    assert isinstance(draft, Draft) and len(draft.agents) == 3
    assert answer("models", draft, "no-provider").startswith("pick at least one model")  # type: ignore[union-attr]
    assert answer("harnesses", draft).startswith("pick at least one known harness")  # type: ignore[union-attr]
    models = STEPS["models"].build(draft, FACTS)
    assert models.custom and models.default == (SONNET, TERRA)
    assert models.options[0].value == TERRA  # chosen but not in the shortlist: listed first
    assert "key missing" in models.options[0].detail


def test_model_steps_are_skipped_for_the_oracle_alone() -> None:
    oracle_only = Draft(agents=(agent("oracle", "reference", None),))
    assert not STEPS["models"].applies(oracle_only, FACTS)
    assert STEPS["models"].applies(Draft(), FACTS)


def test_effort_step() -> None:
    draft = make_draft()
    assert STEPS["effort"].build(draft, FACTS).default == ("medium",)
    changed = answer("effort", draft, "high")
    assert isinstance(changed, Draft) and changed.agents[0].args["reasoning_effort"] == "high"
    off = answer("effort", draft, "off")
    assert isinstance(off, Draft) and "reasoning_effort" not in off.agents[0].args
    assert answer("effort", draft, "max").startswith("effort must be one of")  # type: ignore[union-attr]


def test_number_steps() -> None:
    assert STEPS["repeats"].build(Draft(), FACTS).default == ("3",)
    assert STEPS["repeats"].build(make_draft(), FACTS).default == ("2",)
    assert answer("repeats", Draft(), "4") == Draft(repeats=4)
    assert answer("concurrency", Draft(), "2") == Draft(concurrency=2)
    assert answer("concurrency", Draft(), "x") == "concurrency must be a whole number >= 1, not 'x'"
    assert answer("repeats", Draft(), "0").startswith("repeats must")  # type: ignore[union-attr]


def test_evaluators_step_keeps_hidden_and_existing_settings() -> None:
    command = EvaluatorDraft("command", "loc", JUDGE_SETTINGS)
    draft = make_draft(evaluators=(EvaluatorDraft("build_test", settings=JUDGE_SETTINGS), command))
    spec = STEPS["evaluators"].build(draft, FACTS)
    assert spec.default == ("build_test",) and "command" not in [o.value for o in spec.options]
    result = STEPS["evaluators"].interpret(("build_test", "arch_judge"), draft, FACTS)
    assert isinstance(result, tuple) and isinstance(result[0], SetEvaluators)
    evaluators = result[0].evaluators
    assert [e.type for e in evaluators] == ["build_test", "command", "arch_judge"]
    assert evaluators[0].settings == JUDGE_SETTINGS
    assert evaluators[2].settings["judges"] == (SONNET,)
    assert (
        STEPS["evaluators"].interpret(("magic",), draft, FACTS)
        == "unknown evaluator type(s): magic"
    )
    fresh = STEPS["evaluators"].build(
        Draft(task="../tasks/stock-events", profile="java-maven"), FACTS
    )
    assert fresh.note


def test_judges_step() -> None:
    draft = make_draft()
    assert STEPS["judges"].applies(draft, FACTS)
    assert not STEPS["judges"].applies(make_draft(evaluators=()), FACTS)
    assert STEPS["judges"].build(draft, FACTS).default == (SONNET,)
    result = STEPS["judges"].interpret((TERRA,), draft, FACTS)
    assert isinstance(result, tuple) and result[0] == SetEvaluatorSettings(
        "arch_judge", JUDGE_SETTINGS.with_item("judges", (TERRA,))
    )
    assert (
        STEPS["judges"].interpret(("bad",), draft, FACTS)
        == "pick at least one judge model as provider/model"
    )
    assert (
        STEPS["judges"].interpret((TERRA,), make_draft(evaluators=()), FACTS)
        == "arch_judge is not selected"
    )
    empty = STEPS["judges"].build(make_draft(evaluators=(EvaluatorDraft("arch_judge"),)), FACTS)
    assert empty.default == (SONNET,) and empty.note


def test_name_step_also_fills_the_description() -> None:
    draft = Draft(task="../tasks/stock-events")
    assert STEPS["name"].build(draft, FACTS).default == ("stock-events-2",)
    result = STEPS["name"].interpret(("se-1",), draft, FACTS)
    assert result == (
        SetField("name", "se-1"),
        SetField("description", "Build an event-driven app."),
    )
    assert STEPS["name"].interpret(("Bad Name",), draft, FACTS) == (
        "name must use lowercase letters, digits and '-', not 'Bad Name'"
    )
    assert STEPS["name"].interpret(("x",), make_draft(), FACTS) == (SetField("name", "x"),)


def test_wizard_skips_steps_that_do_not_apply() -> None:
    oracle_only = Draft(agents=(agent("oracle", "reference", None),), evaluators=())
    state = wizard.start(NAMES, oracle_only, FACTS)
    seen = []
    while not state.finished:
        step = wizard.current(state)
        assert step is not None
        seen.append(step.name)
        state = wizard.advance(state, oracle_only, FACTS)
    assert seen == ["task", "profile", "harnesses", "repeats", "concurrency", "evaluators", "name"]
    assert wizard.current(state) is None and state.answered[-1] == "name"


def test_wizard_back_and_jump() -> None:
    draft = Draft(agents=(agent("oracle", "reference", None),))
    state = wizard.start(NAMES, draft, FACTS)
    assert wizard.back(state, draft, FACTS) is None
    state = wizard.jump(state, "repeats")
    back = wizard.back(state, draft, FACTS)
    assert back is not None and wizard.current(back).name == "harnesses"  # type: ignore[union-attr]
    single = wizard.jump(wizard.start(("task",), draft, FACTS), "name")
    assert single.names == ("task", "name") and wizard.current(single).name == "name"  # type: ignore[union-attr]
    assert wizard.start(("judges",), draft, FACTS).finished
    assert isinstance(SetAgents(()), SetAgents)
