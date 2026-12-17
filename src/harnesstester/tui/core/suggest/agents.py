"""Harnesses, models and reasoning effort."""

from __future__ import annotations

from harnesstester.tui.core import catalog
from harnesstester.tui.core.agents import DEFAULT_EFFORT, models_of
from harnesstester.tui.core.facts import Facts
from harnesstester.tui.core.model import ORACLE, Draft
from harnesstester.tui.core.suggest.base import Rule, Suggestion


def harnesses(draft: Draft, facts: Facts) -> Suggestion | None:
    chosen = tuple(h for h in facts.harnesses if h != ORACLE)
    reason = "all harnesses the executor supports, without the oracle"
    return Suggestion("harnesses", chosen, reason) if chosen else None


def medium_models(draft: Draft, facts: Facts) -> Suggestion | None:
    picked = []
    for provider in catalog.keyed_providers(facts):
        own = [
            m
            for m in facts.models
            if m.provider == provider and catalog.tier(m) is catalog.Tier.MEDIUM
        ]
        recent = [m for m in own if m.id in facts.recent_models]
        best = catalog.newest(recent) or catalog.newest(own)
        if best is not None:
            picked.append(best.id)
    if not picked:
        return None
    rank = {m: i for i, m in enumerate(facts.recent_models)}
    ordered = tuple(sorted(picked, key=lambda m: rank.get(m, len(rank))))
    return Suggestion("models", ordered, "medium tier of each provider with an API key")


def effort(draft: Draft, facts: Facts) -> Suggestion | None:
    return Suggestion("effort", DEFAULT_EFFORT, "medium effort; 'off' keeps the harness default")


def judges(draft: Draft, facts: Facts) -> Suggestion | None:
    models = models_of(draft)
    if models:
        return Suggestion("judges", models, "same models as the agents")
    found = medium_models(draft, facts)
    return None if found is None else Suggestion("judges", found.value, found.reason)


RULES: tuple[tuple[str, Rule], ...] = (
    ("harnesses", harnesses),
    ("models", medium_models),
    ("effort", effort),
    ("judges", judges),
)
