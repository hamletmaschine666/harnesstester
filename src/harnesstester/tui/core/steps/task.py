"""Steps: task and profile."""

from __future__ import annotations

from harnesstester.tui.core.facts import Facts, TaskInfo
from harnesstester.tui.core.model import Draft, task_name
from harnesstester.tui.core.ops import SetField
from harnesstester.tui.core.prompt import Option, PromptKind, PromptSpec
from harnesstester.tui.core.steps.base import Interpretation, Step, first, note
from harnesstester.tui.core.suggest import lookup, strings


def _features(task: TaskInfo) -> str:
    found = [
        ("hidden acceptance tests", task.has_acceptance),
        ("reference solution", task.has_solution),
        ("architecture rules", task.has_arch_rules),
    ]
    return " · ".join(label for label, present in found if present) or "instruction only"


def build_task(draft: Draft, facts: Facts) -> PromptSpec:
    hint = lookup("task", draft, facts)
    current = task_name(draft.task)
    default = (current,) if current else strings(hint)
    options = tuple(Option(t.name, t.name, _features(t)) for t in facts.tasks)
    title = f"Task  ({len(facts.tasks)} found in tasks/)"
    reason = note(hint) if not current else ""
    return PromptSpec(PromptKind.SELECT, title, options, default, reason)


def interpret_task(values: tuple[str, ...], draft: Draft, facts: Facts) -> Interpretation:
    task = facts.task(first(values))
    if task is None:
        return f"unknown task '{first(values)}'"
    return (SetField("task", task.ref),)


def build_profile(draft: Draft, facts: Facts) -> PromptSpec:
    hint = lookup("profile", draft, facts)
    default = (draft.profile,) if draft.profile else strings(hint)
    options = tuple(
        Option(p.name, p.name, f"{p.language} · {p.agent_base_image}") for p in facts.profiles
    )
    return PromptSpec(PromptKind.SELECT, "Profile", options, default, note(hint))


def interpret_profile(values: tuple[str, ...], draft: Draft, facts: Facts) -> Interpretation:
    name = first(values)
    if facts.profile(name) is None:
        return f"unknown profile '{name}'"
    return (SetField("profile", name),)


TASK = Step("task", "Task", build_task, interpret_task)
PROFILE = Step("profile", "Profile", build_profile, interpret_profile)
