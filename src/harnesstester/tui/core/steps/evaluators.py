"""Steps: evaluators and judges."""

from __future__ import annotations

from harnesstester.tui.core.facts import Facts
from harnesstester.tui.core.frozen import EMPTY, FrozenDict
from harnesstester.tui.core.model import Draft, EvaluatorDraft
from harnesstester.tui.core.ops import SetEvaluators, SetEvaluatorSettings
from harnesstester.tui.core.prompt import Option, PromptKind, PromptSpec
from harnesstester.tui.core.steps.agents import model_options
from harnesstester.tui.core.steps.base import Interpretation, Step, note
from harnesstester.tui.core.suggest import lookup, strings
from harnesstester.tui.core.suggest.evaluators import JUDGE, fit, judge_settings, offered


def build_evaluators(draft: Draft, facts: Facts) -> PromptSpec:
    hint = lookup("evaluators", draft, facts)
    types = offered(facts)
    options = tuple(Option(t, t, fit(t, draft, facts).note) for t in types)
    chosen = tuple(dict.fromkeys(e.type for e in draft.evaluators if e.type in types))
    default = chosen or strings(hint)
    title = f"Evaluators  (defaults for {draft.profile or 'the profile'})"
    return PromptSpec(PromptKind.CHECKBOX, title, options, default, "" if chosen else note(hint))


def _new_evaluator(ev_type: str, draft: Draft, facts: Facts) -> EvaluatorDraft:
    if ev_type != JUDGE:
        return EvaluatorDraft(ev_type)
    judges = strings(lookup("judges", draft, facts))
    return EvaluatorDraft(JUDGE, settings=judge_settings(draft, facts).with_item("judges", judges))


def interpret_evaluators(values: tuple[str, ...], draft: Draft, facts: Facts) -> Interpretation:
    unknown = [v for v in values if v not in facts.evaluator_types]
    if unknown:
        return f"unknown evaluator type(s): {', '.join(unknown)}"
    offered_types = set(offered(facts))
    kept = [e for e in draft.evaluators if e.type in values or e.type not in offered_types]
    have = {e.type for e in kept}
    added = [_new_evaluator(t, draft, facts) for t in values if t not in have]
    return (SetEvaluators((*kept, *added)),)


def judge_evaluator(draft: Draft) -> EvaluatorDraft | None:
    return next((e for e in draft.evaluators if e.type == JUDGE), None)


def has_judge(draft: Draft, facts: Facts) -> bool:
    return judge_evaluator(draft) is not None


def _judges_of(ev: EvaluatorDraft | None) -> tuple[str, ...]:
    listed = ev.settings.get("judges") if ev is not None else None
    return tuple(str(j) for j in listed) if isinstance(listed, tuple) else ()


def build_judges(draft: Draft, facts: Facts) -> PromptSpec:
    hint = lookup("judges", draft, facts)
    current = _judges_of(judge_evaluator(draft))
    default = current or strings(hint)
    return PromptSpec(
        PromptKind.CHECKBOX,
        "Judges  (arch_judge models)",
        model_options(default, facts),
        default,
        "" if current else note(hint),
        custom="other… (provider/model)",
    )


def interpret_judges(values: tuple[str, ...], draft: Draft, facts: Facts) -> Interpretation:
    ev = judge_evaluator(draft)
    if ev is None:
        return "arch_judge is not selected"
    if not values or any("/" not in v for v in values):
        return "pick at least one judge model as provider/model"
    settings: FrozenDict = ev.settings or EMPTY
    return (SetEvaluatorSettings(ev.instance_name, settings.with_item("judges", values)),)


EVALUATORS = Step("evaluators", "Evaluators", build_evaluators, interpret_evaluators)
JUDGES = Step("judges", "Judges", build_judges, interpret_judges, has_judge)
