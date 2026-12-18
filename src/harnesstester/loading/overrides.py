"""Replace an experiment's agents before validation, e.g. for ``harnesstester try`` (pure)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from harnesstester.judges.client import PROVIDER_KEYS

ORACLE_HARNESS = "oracle"
ORACLE_MODEL = "reference"


def key_variable(model: str) -> str | None:
    """The API key variable a ``provider/model`` needs, when its provider is known."""
    return PROVIDER_KEYS.get(model.split("/", 1)[0])


def single_agent(harness: str, model: str) -> dict[str, Any]:
    """One agent entry that forwards the provider's API key (by name, never by value)."""
    if harness == ORACLE_HARNESS:
        return {"harness": ORACLE_HARNESS, "model": ORACLE_MODEL}
    var = key_variable(model)
    return {"harness": harness, "model": model, "env": [var] if var else []}


def oracle_agent() -> dict[str, Any]:
    """The reference solution: needs no model and no key."""
    return single_agent(ORACLE_HARNESS, ORACLE_MODEL)


def with_agents(data: Mapping[str, Any], agents: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """``data`` with its agents replaced; everything else is kept."""
    return {**data, "agents": [dict(a) for a in agents]}


def missing_keys(agents: Sequence[Mapping[str, Any]], environ: Mapping[str, str]) -> list[str]:
    """Variables the agents forward that ``environ`` does not set (or sets empty)."""
    wanted = [str(n) for a in agents for n in a.get("env", [])]
    return [n for n in dict.fromkeys(wanted) if not environ.get(n)]
