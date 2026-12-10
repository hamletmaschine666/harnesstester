"""Deterministic identifiers for agents and trials (FR-CFG-2)."""

from __future__ import annotations

import re

_NON_SLUG = re.compile(r"[^a-z0-9.]+")


def model_slug(model: str) -> str:
    """Turn a provider/model string into a filesystem-safe slug.

    Lowercase; every run of characters outside ``[a-z0-9.]`` becomes ``-``; leading and
    trailing dashes are stripped. ``anthropic/claude-x-1.5`` -> ``anthropic-claude-x-1.5``.
    """
    slug = _NON_SLUG.sub("-", model.lower()).strip("-")
    return slug or "model"


def agent_slug(harness: str, model: str) -> str:
    """``<harness>__<model-slug>``; identifies an agent spec (used by ``run --only``)."""
    return f"{harness}__{model_slug(model)}"


def trial_id(harness: str, model: str, repeat: int) -> str:
    """``<harness>__<model-slug>__r<k>`` with 1-based ``k``."""
    return f"{agent_slug(harness, model)}__r{repeat}"
