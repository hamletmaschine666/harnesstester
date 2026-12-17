"""Agents as harnesses x models, the shape the wizard edits them in."""

from __future__ import annotations

from harnesstester.tui.core.facts import Facts
from harnesstester.tui.core.frozen import EMPTY, FrozenDict
from harnesstester.tui.core.model import ORACLE, ORACLE_MODEL, AgentDraft, Draft

EFFORT_ARG = "reasoning_effort"
EFFORTS = ("low", "medium", "high", "off")
DEFAULT_EFFORT = "medium"


def _unique(values: list[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(values))


def harnesses_of(draft: Draft) -> tuple[str, ...]:
    return _unique([a.harness for a in draft.agents])


def models_of(draft: Draft) -> tuple[str, ...]:
    return _unique([a.model for a in draft.agents if a.harness != ORACLE])


def effort_of(draft: Draft) -> str | None:
    """The reasoning effort shared by the model agents; ``off`` when none sets it."""
    values = _unique(
        [str(a.args.get(EFFORT_ARG, "off")) for a in draft.agents if a.harness != ORACLE]
    )
    return values[0] if len(values) == 1 else None


def compose(
    harnesses: tuple[str, ...], models: tuple[str, ...], effort: str, facts: Facts
) -> tuple[AgentDraft, ...]:
    """Every harness with every model; the oracle once, with its reference solution."""
    agents: list[AgentDraft] = []
    for harness in harnesses:
        if harness == ORACLE:
            agents.append(AgentDraft(ORACLE, ORACLE_MODEL))
            continue
        agents.extend(_agent(harness, model, effort, facts) for model in models)
    return tuple(agents)


def _agent(harness: str, model: str, effort: str, facts: Facts) -> AgentDraft:
    args = EMPTY if effort == "off" else FrozenDict({EFFORT_ARG: effort})
    var = facts.key_var(model)
    return AgentDraft(harness, model, args, (var,) if var else ())


def only_oracle(harnesses: tuple[str, ...]) -> bool:
    return harnesses == (ORACLE,)
