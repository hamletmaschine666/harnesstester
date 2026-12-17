"""Suggestion rules (design §4) and the cost estimate (§6), on hand-built facts."""

from __future__ import annotations

from dataclasses import replace

import pytest

from harnesstester.tui.core.estimate import estimate, judges, money, summary_line, trials
from harnesstester.tui.core.facts import ExperimentInfo, Machine, ServiceStatus
from harnesstester.tui.core.frozen import FrozenDict
from harnesstester.tui.core.model import Draft, EvaluatorDraft
from harnesstester.tui.core.suggest import lookup, strings, suggest
from harnesstester.tui.core.suggest.evaluators import DEFAULT_TAXONOMY, fit, judge_settings

from .factories import HAIKU, SONNET, agent, make_draft, make_facts

STOCK = Draft(task="../tasks/stock-events")


def value(key: str, draft: Draft = STOCK, **facts: object) -> object:
    found = lookup(key, draft, make_facts(**facts))
    return None if found is None else found.value


def test_task_comes_from_the_newest_experiment_else_the_first_task() -> None:
    assert value("task", Draft()) == "stock-events"
    assert value("task", Draft(), experiments=()) == "stock-events"
    assert value("task", Draft(), experiments=(), tasks=()) is None


def test_profile_from_dockerfile_then_contract() -> None:
    assert value("profile") == "java-maven"
    assert value("profile", Draft(task="../tasks/stock-events-open")) == "java-maven"  # contract
    assert value("profile", Draft()) is None


def test_name_and_description_follow_the_task() -> None:
    assert value("name") == "stock-events-2"
    assert value("description") == "Build an event-driven app."
    assert value("name", Draft()) is None and value("description", Draft()) is None


def test_models_are_the_newest_medium_model_per_keyed_provider() -> None:
    assert value("models") == (SONNET,)
    keys = frozenset({"anthropic", "openai"})
    assert value("models", keys_present=keys, recent_models=("openai/gpt-5.6-terra",)) == (
        "openai/gpt-5.6-terra",
        SONNET,
    )
    assert value("models", keys_present=frozenset()) is None


def test_harnesses_effort_judges() -> None:
    assert value("harnesses") == ("goose", "opencode", "openhands")
    assert value("effort") == "medium"
    assert value("judges", make_draft(agents=(agent(model=HAIKU),))) == (HAIKU,)
    assert value("judges") == (SONNET,)


def test_repeats_and_concurrency() -> None:
    assert value("repeats") == 3
    assert value("repeats", Draft(agents=(agent("oracle", "reference", None),))) == 1
    assert value("concurrency") == 2
    assert value("concurrency", machine=Machine(cpus=16, memory_gb=8)) == 1


def test_evaluators_fit_the_task_profile_and_services() -> None:
    draft = replace(STOCK, profile="java-maven")
    chosen = value("evaluators", draft)
    assert chosen == (
        "build_test",
        "acceptance",
        "arch_rules",
        "trajectory_stats",
        "arch_judge",
        "sonarqube",
    )
    no_docker = value("evaluators", draft, services=ServiceStatus())
    assert "sonarqube" not in no_docker  # type: ignore[operator]
    assert not fit("acceptance", Draft(task="../tasks/stock-events-open"), make_facts()).usable
    assert not fit("arch_judge", STOCK, make_facts(experiments=(), rubric_ref=None)).usable
    no_model = fit("arch_judge", STOCK, make_facts(keys_present=frozenset()))
    assert not no_model.usable and "no judge model" in no_model.note


def test_judge_settings_come_from_an_experiment_on_the_same_task() -> None:
    other = ExperimentInfo("o", "o.yaml", "smoke-python", FrozenDict({"taxonomy": ("x",)}))
    facts = make_facts(experiments=(other, *make_facts().experiments))
    assert judge_settings(STOCK, facts)["taxonomy"] == ("layered", "other")
    assert judge_settings(Draft(task="../tasks/smoke-python"), facts)["taxonomy"] == ("x",)
    bare = judge_settings(STOCK, make_facts(experiments=()))
    assert bare["taxonomy"] == DEFAULT_TAXONOMY and bare["rubric"] == "../prompts/arch_judge.md"


def test_suggest_lists_one_suggestion_per_key() -> None:
    keys = [s.key for s in suggest(STOCK, make_facts())]
    assert len(keys) == len(set(keys)) and "task" in keys
    assert strings(None) == ()


def test_trials_and_judges() -> None:
    draft = make_draft(agents=(agent(), agent("oracle", "reference", None)))
    assert [t.trial_id for t in trials(draft)] == [
        "opencode__anthropic-claude-sonnet-5-5__r1",
        "opencode__anthropic-claude-sonnet-5-5__r2",
        "oracle__reference__r1",
        "oracle__reference__r2",
    ]
    assert len(trials(draft, "oracle__reference")) == 2
    assert judges(draft) == (SONNET,)


def test_estimate_prices_agents_and_judges() -> None:
    draft = make_draft(
        agents=(agent(), agent("oracle", "reference", None), agent(model="x/unknown"))
    )
    est = estimate(draft, make_facts())
    assert est.trials == 6 and est.judge_calls == 6
    assert est.agent_low == pytest.approx(2 * (500_000 * 0.8 * 2 + 500_000 * 0.2 * 10) / 1e6)
    assert est.unpriced == ("x/unknown",)
    judged = replace(
        draft.evaluators[1], settings=draft.evaluators[1].settings.with_item("token_budget", 1000)
    )
    cheap = estimate(replace(draft, evaluators=(judged,)), make_facts())
    assert cheap.judge_cost < est.judge_cost
    line = summary_line(est)
    assert line.startswith("6 trials · 6 judge calls") and "no price for x/unknown" in line
    assert summary_line(estimate(Draft(), make_facts())) == "0 trials"
    assert money(12.4) == "$12" and money(0.5) == "$0.50"


def test_estimate_without_a_judge_price() -> None:
    settings = FrozenDict({"judges": ("y/none",)})
    draft = make_draft(evaluators=(EvaluatorDraft("arch_judge", settings=settings),))
    assert estimate(draft, make_facts()).unpriced == ("y/none",)
