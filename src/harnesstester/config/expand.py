"""Expand an experiment config into trials (agent specs x repeats) — FR-CFG-2."""

from __future__ import annotations

from dataclasses import dataclass

from harnesstester.config.models import AgentSpec, ExperimentConfig
from harnesstester.config.slugs import trial_id

JUDGE_EVALUATOR_TYPE = "arch_judge"


@dataclass(frozen=True)
class TrialSpec:
    trial_id: str
    agent: AgentSpec
    repeat: int
    """1-based repeat index."""


def expand(config: ExperimentConfig, only: str | None = None) -> list[TrialSpec]:
    """All trials, agent-major then repeat. ``only`` keeps one agent slug."""
    trials = [
        TrialSpec(trial_id(a.harness, a.model, k), a, k)
        for a in config.agents
        for k in range(1, config.repeats + 1)
    ]
    if only is not None:
        trials = [t for t in trials if t.agent.slug == only]
    return trials


def judges_per_trial(config: ExperimentConfig) -> int:
    """Number of judge models called per trial, summed over all ``arch_judge`` instances."""
    total = 0
    for ev in config.evaluators:
        if ev.type == JUDGE_EVALUATOR_TYPE:
            judges = ev.settings.get("judges", [])
            total += len(judges) if isinstance(judges, list) else 0
    return total


def count_judge_calls(config: ExperimentConfig) -> int:
    """Trials x judges (NFR-7)."""
    return len(expand(config)) * judges_per_trial(config)
