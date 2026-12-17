"""Frozen values, the YAML document of a draft, fields and catalog helpers."""

from __future__ import annotations

from dataclasses import replace

import pytest

from harnesstester.tui.core import catalog
from harnesstester.tui.core.agents import compose, effort_of, harnesses_of, models_of, only_oracle
from harnesstester.tui.core.document import fingerprint, from_document, to_document
from harnesstester.tui.core.facts import ModelInfo, provider_of
from harnesstester.tui.core.fields import parse_set
from harnesstester.tui.core.frozen import EMPTY, FrozenDict, freeze, freeze_map, thaw
from harnesstester.tui.core.issues import Issue, Severity, errors, step_for
from harnesstester.tui.core.model import Draft, EvaluatorDraft, task_name
from harnesstester.tui.core.ops import SetField

from .factories import HAIKU, OPUS, SONNET, TERRA, make_draft, make_facts


def test_frozen_dict_is_an_ordered_hashable_mapping() -> None:
    d = FrozenDict({"b": 1, "a": (1, 2)})
    assert list(d) == ["b", "a"] and len(d) == 2 and d["a"] == (1, 2)
    assert d == {"a": (1, 2), "b": 1} and hash(d) == hash(FrozenDict({"a": (1, 2), "b": 1}))
    assert d.with_item("b", 3) == {"b": 3, "a": (1, 2)} and list(d.with_item("c", 0)) == [
        "b",
        "a",
        "c",
    ]
    assert d.without("b") == {"a": (1, 2)}
    assert (d == 1) is False and "FrozenDict" in repr(d)
    with pytest.raises(KeyError):
        d["missing"]


def test_freeze_and_thaw_round_trip() -> None:
    data = {"x": [1, {"y": None}], "z": 1.5}
    assert thaw(freeze(data)) == data
    assert freeze(object()).startswith("<object")  # type: ignore[union-attr]
    assert freeze_map([1]) is EMPTY


def test_document_round_trip_keeps_order_and_unknown_keys() -> None:
    data = {
        "name": "x",
        "agents": [{"harness": "oracle", "model": "reference", "label": "ref", "extra_key": 1}],
        "repeats": 2,
        "evaluators": [{"type": "fake", "name": "f", "settings": {"a": [1]}, "odd": True}],
        "custom": {"k": "v"},
        "concurrency": "many",
    }
    draft = from_document(data, source_path="experiments/x.yaml")
    doc = to_document(draft)
    assert list(doc)[:2] == ["name", "repeats"]
    assert doc["agents"] == data["agents"] and doc["evaluators"] == data["evaluators"]
    assert doc["custom"] == {"k": "v"} and doc["concurrency"] == "many"
    assert draft.source_path == "experiments/x.yaml"
    assert from_document(doc) == replace(draft, source_path=None)


def test_frozen_data_parses_like_plain_data() -> None:
    data = to_document(make_draft())
    assert from_document(freeze_map(data)) == from_document(data) == make_draft()


def test_wrongly_shaped_lists_are_kept_as_extra() -> None:
    draft = from_document({"agents": "nope", "evaluators": [{"settings": 1}]})
    assert draft.agents == () and to_document(draft) == {
        "agents": "nope",
        "evaluators": [{"settings": 1}],
    }


def test_fingerprint_ignores_the_source_path() -> None:
    a = make_draft()
    assert fingerprint(a) == fingerprint(make_draft(source_path="elsewhere.yaml"))
    assert fingerprint(a) != fingerprint(make_draft(repeats=5))


@pytest.mark.parametrize(
    ("field", "text", "expected"),
    [
        ("repeats", "3", SetField("repeats", 3)),
        ("timeout_minutes", "none", SetField("timeout_minutes", None)),
        ("name", "abc", SetField("name", "abc")),
        ("repeats", "0", "repeats must be a whole number >= 1, not '0'"),
        ("name", "", "name needs a value"),
    ],
)
def test_parse_set(field: str, text: str, expected: object) -> None:
    assert parse_set(field, text) == expected


def test_parse_set_unknown_field() -> None:
    result = parse_set("color", "red")
    assert isinstance(result, str) and result.startswith("unknown field 'color'")


def test_tiers_shortlist_and_description() -> None:
    facts = make_facts()
    assert catalog.tier(facts.model(HAIKU)) is catalog.Tier.SMALL  # type: ignore[arg-type]
    assert catalog.tier(facts.model(OPUS)) is catalog.Tier.LARGE  # type: ignore[arg-type]
    assert catalog.newest(list(facts.models)) is not None
    ids = [m.id for m in catalog.shortlist(facts, per_tier=1)]
    assert ids == [SONNET, HAIKU, OPUS]  # only anthropic has a key
    assert catalog.describe(None) == "not in the price table"
    assert catalog.describe(ModelInfo("a/b", "a", 2, 10)) == "medium tier · $2/$10 per M tokens"


def test_agents_are_harnesses_times_models() -> None:
    facts = make_facts()
    agents = compose(("opencode", "oracle", "goose"), (SONNET, TERRA), "high", facts)
    assert [(a.harness, a.model) for a in agents] == [
        ("opencode", SONNET),
        ("opencode", TERRA),
        ("oracle", "reference"),
        ("goose", SONNET),
        ("goose", TERRA),
    ]
    draft = Draft(agents=agents)
    assert harnesses_of(draft) == ("opencode", "oracle", "goose")
    assert models_of(draft) == (SONNET, TERRA)
    assert effort_of(draft) == "high"
    assert agents[1].env == ("OPENAI_API_KEY",)
    assert effort_of(Draft(agents=compose(("goose",), (SONNET,), "off", facts))) == "off"
    assert only_oracle(("oracle",)) and not only_oracle(("oracle", "goose"))


def test_issue_steps() -> None:
    assert step_for(Issue("agents.0.harness", "")) == "harnesses"
    assert step_for(Issue("agents.1.model", "")) == "models"
    assert step_for(Issue("evaluators.2.settings.judges", "")) == "judges"
    assert step_for(Issue("evaluators.2.settings.rubric", "")) == "evaluators"
    assert step_for(Issue("timeout_minutes", "")) == "concurrency"
    assert step_for(Issue("", "")) is None
    found = (Issue("a", "x"), Issue("b", "y", Severity.WARNING))
    assert errors(found) == found[:1]


def test_small_helpers() -> None:
    assert task_name("../tasks/x/") == "x" and task_name(None) is None
    assert provider_of("openai/gpt") == "openai" and provider_of("plain") == ""
    assert EvaluatorDraft("arch_judge", "judge").instance_name == "judge"
    assert Draft(source_path="x").is_empty and not make_draft().is_empty
