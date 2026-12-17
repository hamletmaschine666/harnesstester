"""Which evaluators fit the task and profile, and the judge settings to start from."""

from __future__ import annotations

from dataclasses import dataclass

from harnesstester.tui.core.facts import Facts
from harnesstester.tui.core.frozen import EMPTY, FrozenDict
from harnesstester.tui.core.model import Draft, task_name
from harnesstester.tui.core.suggest.agents import judges
from harnesstester.tui.core.suggest.base import Rule, Suggestion

JUDGE = "arch_judge"
HIDDEN = frozenset({"fake", "command"})
"""Types the wizard does not offer: test-only, or needing settings it cannot pick."""
DEFAULT_TAXONOMY = (
    "event_sourcing",
    "cqrs",
    "simple_pub_sub",
    "layered",
    "hexagonal",
    "transaction_script",
    "other",
)
"""Architecture labels for a judge when no earlier experiment has its own (the stock-events set)."""
ORDER = ("build_test", "acceptance", "arch_rules", "trajectory_stats", JUDGE, "sonarqube")


@dataclass(frozen=True, slots=True)
class Fit:
    usable: bool
    note: str


def fit(ev_type: str, draft: Draft, facts: Facts) -> Fit:
    task = facts.task(task_name(draft.task))
    profile = facts.profile(draft.profile)
    match ev_type:
        case "acceptance":
            ok = task is not None and task.has_acceptance
            return Fit(ok, "task has acceptance/" if ok else "task has no acceptance/")
        case "arch_rules":
            ok = bool(task and task.has_arch_rules and profile and profile.has_arch_rules_tool)
            return Fit(ok, "task has arch_rules/" if ok else "needs arch_rules/ and a rules tool")
        case "sonarqube":
            up = facts.services.docker
            return Fit(up, "Docker available" if up else "Docker not available")
        case "build_test":
            return Fit(usable=True, note="profile build and tests")
        case "arch_judge":
            return _judge_fit(draft, facts)
        case _:
            return Fit(usable=True, note="")


def _judge_fit(draft: Draft, facts: Facts) -> Fit:
    if "rubric" not in judge_settings(draft, facts):
        return Fit(usable=False, note="no rubric (prompts/arch_judge.md)")
    if judges(draft, facts) is None:
        return Fit(usable=False, note="no judge model: needs an API key and a priced model")
    return Fit(usable=True, note="LLM judges, settings from the newest experiment")


def offered(facts: Facts) -> tuple[str, ...]:
    known = [t for t in facts.evaluator_types if t not in HIDDEN]
    return tuple(sorted(known, key=lambda t: (ORDER.index(t) if t in ORDER else len(ORDER), t)))


def default_evaluators(draft: Draft, facts: Facts) -> Suggestion | None:
    chosen = tuple(t for t in offered(facts) if fit(t, draft, facts).usable)
    reason = f"what fits {draft.profile or 'the profile'} and this task"
    return Suggestion("evaluators", chosen, reason) if chosen else None


def judge_settings(draft: Draft, facts: Facts) -> FrozenDict:
    """Judge settings to start from: the newest experiment on the same task, else any."""
    name = task_name(draft.task)
    with_judge = [e for e in facts.experiments if e.judge_settings is not None]
    same = [e for e in with_judge if e.task == name]
    source = (same or with_judge)[0].judge_settings if (same or with_judge) else None
    base = source if source is not None else EMPTY
    if "rubric" not in base and facts.rubric_ref:
        base = base.with_item("rubric", facts.rubric_ref)
    if "taxonomy" not in base:
        base = base.with_item("taxonomy", DEFAULT_TAXONOMY)
    return base


RULES: tuple[tuple[str, Rule], ...] = (("evaluators", default_evaluators),)
