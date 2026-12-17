"""Hand-built facts and drafts for the terminal tests: no files, no terminal."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from harnesstester.tui.core.facts import (
    ExperimentInfo,
    Facts,
    Machine,
    ModelInfo,
    ProfileInfo,
    RunInfo,
    ServiceStatus,
    TaskInfo,
)
from harnesstester.tui.core.frozen import FrozenDict
from harnesstester.tui.core.model import AgentDraft, Draft, EvaluatorDraft

SONNET = "anthropic/claude-sonnet-5-5"
HAIKU = "anthropic/claude-haiku-5-5"
OPUS = "anthropic/claude-opus-5-5"
TERRA = "openai/gpt-5.6-terra"
JUDGE_SETTINGS = FrozenDict(
    {"rubric": "../prompts/arch_judge.md", "taxonomy": ("layered", "other"), "judges": (SONNET,)}
)

TASKS = (
    TaskInfo(
        "stock-events",
        "../tasks/stock-events",
        "maven:3.9",
        "Build an event-driven app.\nUse Maven.\n",
        has_acceptance=True,
        has_arch_rules=True,
        has_solution=True,
    ),
    TaskInfo("stock-events-open", "../tasks/stock-events-open", None, "Open task.\nUse Maven.\n"),
    TaskInfo("smoke-python", "../tasks/smoke-python", "python:3.12", "Hello in Python.\n"),
)
PROFILES = (
    ProfileInfo("java-maven", "java", "maven:3.9", has_arch_rules_tool=True, contract="Use Maven."),
    ProfileInfo("python-uv", "python", "python:3.12", contract="Use uv."),
)
MODELS = (
    ModelInfo(SONNET, "anthropic", 2.0, 10.0),
    ModelInfo("anthropic/claude-sonnet-5", "anthropic", 2.0, 10.0),
    ModelInfo(HAIKU, "anthropic", 0.1, 0.5),
    ModelInfo(OPUS, "anthropic", 4.0, 20.0),
    ModelInfo(TERRA, "openai", 2.0, 12.0),
)
EXPERIMENTS = (
    ExperimentInfo(
        "stock-events-1", "experiments/stock-events-1.yaml", "stock-events", JUDGE_SETTINGS
    ),
    ExperimentInfo("smoke-python", "experiments/smoke-python.yaml", "smoke-python"),
)
RUNS = (
    RunInfo(
        "stock-events-1",
        "2026-12-17T10-00-00Z",
        "results/stock-events-1/2026-12-17T10-00-00Z",
        "java-maven",
        "finished",
        3,
        1,
        0,
        ("build_test", "arch_judge"),
    ),
    RunInfo(
        "smoke-python",
        "2026-12-16T10-00-00Z",
        "results/smoke-python/2026-12-16T10-00-00Z",
        "python-uv",
        "finished",
        1,
        0,
        0,
        ("build_test",),
    ),
)


def make_facts(**changes: Any) -> Facts:
    facts = Facts(
        root=".",
        experiments_dir="experiments",
        tasks=TASKS,
        profiles=PROFILES,
        experiments=EXPERIMENTS,
        runs=RUNS,
        models=MODELS,
        provider_keys=FrozenDict({"anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY"}),
        keys_present=frozenset({"anthropic"}),
        harnesses=("goose", "opencode", "openhands", "oracle"),
        harness_versions=FrozenDict({"opencode": "1.0", "goose": None}),
        evaluator_types=(
            "acceptance",
            "arch_judge",
            "arch_rules",
            "build_test",
            "command",
            "fake",
            "sonarqube",
            "trajectory_stats",
        ),
        services=ServiceStatus(docker=True),
        machine=Machine(cpus=8, memory_gb=32.0),
        rubric_ref="../prompts/arch_judge.md",
        version="9.9",
        gathered_at="10:00",
    )
    return replace(facts, **changes)


def agent(
    harness: str = "opencode", model: str = SONNET, effort: str | None = "medium"
) -> AgentDraft:
    args = FrozenDict({"reasoning_effort": effort}) if effort else FrozenDict()
    return AgentDraft(harness, model, args, ("ANTHROPIC_API_KEY",) if harness != "oracle" else ())


def make_draft(**changes: Any) -> Draft:
    draft = Draft(
        name="stock-events-2",
        description="Build an event-driven app.",
        task="../tasks/stock-events",
        profile="java-maven",
        agents=(agent(), agent("goose")),
        repeats=2,
        concurrency=1,
        evaluators=(
            EvaluatorDraft("build_test"),
            EvaluatorDraft("arch_judge", settings=JUDGE_SETTINGS),
        ),
    )
    return replace(draft, **changes)
