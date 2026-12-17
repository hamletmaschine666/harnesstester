"""Model tiers and ordering, derived from prices in the facts snapshot."""

from __future__ import annotations

import re
from enum import IntEnum

from harnesstester.tui.core.facts import Facts, ModelInfo

SMALL_BELOW = 1.0
"""Input price in $ per million tokens below which a model is "small"."""
LARGE_FROM = 3.0
"""Input price from which a model is "large"."""

_NUMBER = re.compile(r"\d+")


class Tier(IntEnum):
    SMALL = 1
    MEDIUM = 2
    LARGE = 3

    @property
    def label(self) -> str:
        return self.name.lower()


def tier(model: ModelInfo) -> Tier:
    if model.input_per_mtok < SMALL_BELOW:
        return Tier.SMALL
    return Tier.MEDIUM if model.input_per_mtok < LARGE_FROM else Tier.LARGE


def version_key(model_id: str) -> tuple[tuple[int, ...], str]:
    """Higher numbers in the name sort later: ``claude-sonnet-5-5`` > ``claude-sonnet-5``."""
    return tuple(int(n) for n in _NUMBER.findall(model_id)), model_id


def newest(models: list[ModelInfo] | tuple[ModelInfo, ...]) -> ModelInfo | None:
    return max(models, key=lambda m: version_key(m.id), default=None)


def keyed_providers(facts: Facts) -> tuple[str, ...]:
    """Providers with a key, in the order their models appear in the catalogue."""
    seen: dict[str, None] = {}
    for m in facts.models:
        if m.provider in facts.keys_present:
            seen.setdefault(m.provider)
    return tuple(seen)


def shortlist(facts: Facts, per_tier: int = 2) -> tuple[ModelInfo, ...]:
    """Models worth offering: per provider with a key, the newest ``per_tier`` of each tier."""
    picked: list[ModelInfo] = []
    for provider in keyed_providers(facts):
        own = [m for m in facts.models if m.provider == provider]
        for t in (Tier.MEDIUM, Tier.SMALL, Tier.LARGE):
            ranked = sorted((m for m in own if tier(m) is t), key=lambda m: version_key(m.id))
            picked.extend(reversed(ranked[-per_tier:]))
    return tuple(picked)


def describe(model: ModelInfo | None) -> str:
    if model is None:
        return "not in the price table"
    price = f"${model.input_per_mtok:g}/${model.output_per_mtok:g}"
    return f"{tier(model).label} tier · {price} per M tokens"
