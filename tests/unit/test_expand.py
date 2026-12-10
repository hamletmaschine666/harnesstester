from __future__ import annotations

import re
from pathlib import Path

import pytest

from harnesstester.config.expand import count_judge_calls, expand, judges_per_trial
from harnesstester.config.models import ExperimentConfig
from harnesstester.config.slugs import agent_slug, model_slug, trial_id

TRIAL_ID = re.compile(r"^[a-z0-9-]+__[a-z0-9.-]+__r[1-9][0-9]*$")


def _config(**kw: object) -> ExperimentConfig:
    data: dict[str, object] = {
        "name": "x",
        "task": Path.cwd(),
        "profile": "java-maven",
        "agents": [
            {"harness": "opencode", "model": "anthropic/model-a"},
            {"harness": "goose", "model": "openai/model-b"},
        ],
        "repeats": 3,
    }
    data.update(kw)
    return ExperimentConfig.model_validate(data)


def test_ac_m0_3_two_agents_three_repeats() -> None:
    trials = expand(_config())
    assert [t.trial_id for t in trials] == [
        "opencode__anthropic-model-a__r1",
        "opencode__anthropic-model-a__r2",
        "opencode__anthropic-model-a__r3",
        "goose__openai-model-b__r1",
        "goose__openai-model-b__r2",
        "goose__openai-model-b__r3",
    ]
    assert all(TRIAL_ID.match(t.trial_id) for t in trials)
    assert expand(_config()) == trials  # deterministic


@pytest.mark.parametrize(
    ("model", "slug"),
    [
        ("anthropic/claude-x-1.5", "anthropic-claude-x-1.5"),
        ("OpenAI/GPT_5", "openai-gpt-5"),
        ("a//b::c", "a-b-c"),
        ("/lead/", "lead"),
        ("anthropic/<model-id>", "anthropic-model-id"),
        ("///", "model"),
    ],
)
def test_model_slug(model: str, slug: str) -> None:
    assert model_slug(model) == slug


def test_ids() -> None:
    assert agent_slug("goose", "a/b") == "goose__a-b"
    assert trial_id("goose", "a/b", 2) == "goose__a-b__r2"


def test_only_filters_one_agent() -> None:
    trials = expand(_config(), only="goose__openai-model-b")
    assert {t.agent.harness for t in trials} == {"goose"}
    assert len(trials) == 3


def test_judge_calls() -> None:
    cfg = _config(
        evaluators=[
            {"type": "arch_judge", "settings": {"judges": ["a", "b"]}},
            {"type": "arch_judge", "name": "j2", "settings": {"judges": ["c"]}},
            {"type": "build_test"},
        ]
    )
    assert judges_per_trial(cfg) == 3
    assert count_judge_calls(cfg) == 18
    assert count_judge_calls(_config()) == 0
