"""Repeats and concurrency."""

from __future__ import annotations

from harnesstester.tui.core.agents import harnesses_of, only_oracle
from harnesstester.tui.core.facts import Facts
from harnesstester.tui.core.model import Draft
from harnesstester.tui.core.suggest.base import Rule, Suggestion

DEFAULT_REPEATS = 3
MAX_CONCURRENCY = 2
CPUS_PER_TRIAL = 4
LOW_MEMORY_GB = 16


def repeats(draft: Draft, facts: Facts) -> Suggestion | None:
    if only_oracle(harnesses_of(draft)):
        return Suggestion("repeats", 1, "the reference solution gives the same result every time")
    return Suggestion(
        "repeats", DEFAULT_REPEATS, "3 gives min/max per agent; 1 is enough for a look"
    )


def concurrency(draft: Draft, facts: Facts) -> Suggestion | None:
    machine = facts.machine
    value = max(1, min(MAX_CONCURRENCY, machine.cpus // CPUS_PER_TRIAL))
    if 0 < machine.memory_gb < LOW_MEMORY_GB:
        value = 1
    reason = (
        f"machine has {machine.cpus} CPUs, {machine.memory_gb:.0f} GB RAM; a trial ≈ 1 container"
    )
    return Suggestion("concurrency", value, reason)


RULES: tuple[tuple[str, Rule], ...] = (
    ("repeats", repeats),
    ("concurrency", concurrency),
)
