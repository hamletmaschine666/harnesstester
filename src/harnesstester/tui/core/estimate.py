"""Trial count, judge calls and a rough cost range (design §6). Always labelled "rough"."""

from __future__ import annotations

from dataclasses import dataclass

from harnesstester.config.slugs import trial_id
from harnesstester.tui.core.facts import Facts
from harnesstester.tui.core.model import ORACLE, Draft

AGENT_TOKENS = (500_000, 3_000_000)
"""Tokens per trial for a task of stock-events' size (low, high)."""
INPUT_SHARE = 0.8
"""Share of agent tokens that are input tokens."""
OUTPUT_SHARE = 1 - INPUT_SHARE
JUDGE_EVALUATOR = "arch_judge"
DEFAULT_JUDGE_PROMPT_TOKENS = 120_000
JUDGE_OUTPUT_TOKENS = 2_000


@dataclass(frozen=True, slots=True)
class Estimate:
    trials: int
    judge_calls: int
    agent_low: float
    agent_high: float
    judge_cost: float
    unpriced: tuple[str, ...] = ()
    """Models without a price in the snapshot (their cost is not included)."""


@dataclass(frozen=True, slots=True)
class PlannedTrial:
    trial_id: str
    harness: str
    model: str
    repeat: int


def trials(draft: Draft, only: str | None = None) -> tuple[PlannedTrial, ...]:
    """Agent-major, then repeat; the same order and IDs as ``config.expand``."""
    repeats = draft.repeats or 1
    return tuple(
        PlannedTrial(trial_id(a.harness, a.model, k), a.harness, a.model, k)
        for a in draft.agents
        if only is None or a.slug == only
        for k in range(1, repeats + 1)
    )


def judges(draft: Draft) -> tuple[str, ...]:
    found: list[str] = []
    for ev in draft.evaluators:
        listed = ev.settings.get("judges") if ev.type == JUDGE_EVALUATOR else None
        if isinstance(listed, tuple):
            found.extend(str(j) for j in listed)
    return tuple(found)


def _judge_prompt_tokens(draft: Draft) -> int:
    for ev in draft.evaluators:
        budget = ev.settings.get("token_budget") if ev.type == JUDGE_EVALUATOR else None
        if isinstance(budget, int) and not isinstance(budget, bool):
            return budget
    return DEFAULT_JUDGE_PROMPT_TOKENS


def _price(facts: Facts, model: str, tokens_in: float, tokens_out: float) -> float | None:
    info = facts.model(model)
    if info is None:
        return None
    return (tokens_in * info.input_per_mtok + tokens_out * info.output_per_mtok) / 1_000_000


def estimate(draft: Draft, facts: Facts, only: str | None = None) -> Estimate:
    planned = trials(draft, only)
    judge_models = judges(draft)
    unpriced: dict[str, None] = {}
    low = high = 0.0
    for trial in (t for t in planned if t.harness != ORACLE):
        cost = [_price(facts, trial.model, n * INPUT_SHARE, n * OUTPUT_SHARE) for n in AGENT_TOKENS]
        if cost[0] is None or cost[1] is None:
            unpriced.setdefault(trial.model)
            continue
        low, high = low + cost[0], high + cost[1]
    prompt = _judge_prompt_tokens(draft)
    per_trial = 0.0
    for model in judge_models:
        price = _price(facts, model, prompt, JUDGE_OUTPUT_TOKENS)
        if price is None:
            unpriced.setdefault(model)
        else:
            per_trial += price
    return Estimate(
        trials=len(planned),
        judge_calls=len(planned) * len(judge_models),
        agent_low=low,
        agent_high=high,
        judge_cost=per_trial * len(planned),
        unpriced=tuple(unpriced),
    )


def money(value: float) -> str:
    return f"${value:,.0f}" if value >= 10 else f"${value:,.2f}"


def summary_line(est: Estimate) -> str:
    """One line for prompts and summaries, e.g. ``18 trials · 36 judge calls · agents $15-60``."""
    parts = [f"{est.trials} trials"]
    if est.judge_calls:
        parts.append(f"{est.judge_calls} judge calls")
    if est.agent_high:
        parts.append(f"est. agents {money(est.agent_low)} to {money(est.agent_high)}")
    if est.judge_cost:
        parts.append(f"judges ≈ {money(est.judge_cost)}")
    if est.unpriced:
        parts.append(f"no price for {', '.join(est.unpriced)}")
    return " · ".join(parts) + (" (rough)" if est.agent_high or est.judge_cost else "")
