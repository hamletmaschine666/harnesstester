"""Steps: harnesses, models, reasoning effort. Agents are always harnesses x models."""

from __future__ import annotations

from harnesstester.tui.core import catalog
from harnesstester.tui.core.agents import EFFORTS, compose, effort_of, harnesses_of, models_of
from harnesstester.tui.core.facts import Facts
from harnesstester.tui.core.model import ORACLE, Draft
from harnesstester.tui.core.ops import SetAgents
from harnesstester.tui.core.prompt import Option, PromptKind, PromptSpec
from harnesstester.tui.core.steps.base import Interpretation, Step, first, note
from harnesstester.tui.core.suggest import lookup, strings


def current_harnesses(draft: Draft, facts: Facts) -> tuple[str, ...]:
    return harnesses_of(draft) or strings(lookup("harnesses", draft, facts))


def current_models(draft: Draft, facts: Facts) -> tuple[str, ...]:
    return models_of(draft) or strings(lookup("models", draft, facts))


def current_effort(draft: Draft, facts: Facts) -> str:
    return effort_of(draft) or first(strings(lookup("effort", draft, facts))) or "off"


def uses_models(draft: Draft, facts: Facts) -> bool:
    return any(h != ORACLE for h in current_harnesses(draft, facts))


def _harness_detail(harness: str, facts: Facts) -> str:
    if harness == ORACLE:
        return "reference solution"
    version = facts.harness_versions.get(harness)
    return f"pinned {version}" if isinstance(version, str) else "no pinned version"


def build_harnesses(draft: Draft, facts: Facts) -> PromptSpec:
    hint = lookup("harnesses", draft, facts)
    options = tuple(Option(h, h, _harness_detail(h, facts)) for h in facts.harnesses)
    default = harnesses_of(draft) or strings(hint)
    reason = "" if harnesses_of(draft) else note(hint)
    return PromptSpec(PromptKind.CHECKBOX, "Harnesses", options, default, reason)


def interpret_harnesses(values: tuple[str, ...], draft: Draft, facts: Facts) -> Interpretation:
    unknown = [v for v in values if v not in facts.harnesses]
    if unknown or not values:
        return f"pick at least one known harness (unknown: {', '.join(unknown) or '-'})"
    models = current_models(draft, facts)
    return (SetAgents(compose(values, models, current_effort(draft, facts), facts)),)


def model_option(model_id: str, facts: Facts) -> Option:
    key = "key ✓" if facts.has_key(model_id) else "key missing"
    return Option(model_id, model_id, f"{catalog.describe(facts.model(model_id))} · {key}")


def model_options(chosen: tuple[str, ...], facts: Facts) -> tuple[Option, ...]:
    listed = [m.id for m in catalog.shortlist(facts)]
    extra = [m for m in chosen if m not in listed]
    return tuple(model_option(m, facts) for m in (*extra, *listed))


def build_models(draft: Draft, facts: Facts) -> PromptSpec:
    hint = lookup("models", draft, facts)
    default = models_of(draft) or strings(hint)
    reason = "" if models_of(draft) else note(hint)
    options = model_options(default, facts)
    return PromptSpec(
        PromptKind.CHECKBOX, "Models", options, default, reason, custom="other… (provider/model)"
    )


def interpret_models(values: tuple[str, ...], draft: Draft, facts: Facts) -> Interpretation:
    bad = [v for v in values if "/" not in v]
    if bad or not values:
        return f"pick at least one model as provider/model (not: {', '.join(bad) or '-'})"
    harnesses = current_harnesses(draft, facts)
    return (SetAgents(compose(harnesses, values, current_effort(draft, facts), facts)),)


def build_effort(draft: Draft, facts: Facts) -> PromptSpec:
    hint = lookup("effort", draft, facts)
    options = tuple(Option(e, e) for e in EFFORTS)
    default = (effort_of(draft) or first(strings(hint)),)
    return PromptSpec(PromptKind.SELECT, "Reasoning effort", options, default, note(hint))


def interpret_effort(values: tuple[str, ...], draft: Draft, facts: Facts) -> Interpretation:
    effort = first(values)
    if effort not in EFFORTS:
        return f"effort must be one of {', '.join(EFFORTS)}"
    harnesses, models = current_harnesses(draft, facts), current_models(draft, facts)
    return (SetAgents(compose(harnesses, models, effort, facts)),)


HARNESSES = Step("harnesses", "Harnesses", build_harnesses, interpret_harnesses)
MODELS = Step("models", "Models", build_models, interpret_models, uses_models)
EFFORT = Step("effort", "Reasoning effort", build_effort, interpret_effort, uses_models)
