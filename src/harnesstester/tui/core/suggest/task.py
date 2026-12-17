"""Task, profile, description and name."""

from __future__ import annotations

from harnesstester.tui.core.facts import Facts, ProfileInfo, TaskInfo
from harnesstester.tui.core.model import Draft, task_name
from harnesstester.tui.core.suggest.base import Rule, Suggestion


def recent_task(draft: Draft, facts: Facts) -> Suggestion | None:
    for exp in facts.experiments:
        if facts.task(exp.task) is not None:
            return Suggestion("task", exp.task, f"used by {exp.name}, the newest experiment")
    return None


def first_task(draft: Draft, facts: Facts) -> Suggestion | None:
    if not facts.tasks:
        return None
    return Suggestion("task", facts.tasks[0].name, "first task in tasks/")


def _draft_task(draft: Draft, facts: Facts) -> TaskInfo | None:
    return facts.task(task_name(draft.task))


def profile_from_dockerfile(draft: Draft, facts: Facts) -> Suggestion | None:
    task = _draft_task(draft, facts)
    if task is None or task.dockerfile_from is None:
        return None
    for profile in facts.profiles:
        if profile.agent_base_image == task.dockerfile_from:
            reason = f"the task's Dockerfile starts FROM {task.dockerfile_from}"
            return Suggestion("profile", profile.name, reason)
    return None


def contract_lines(profile: ProfileInfo) -> tuple[str, ...]:
    lines = (line.strip().lstrip("-*").strip() for line in profile.contract.splitlines())
    return tuple(line for line in lines if line)


def profile_from_contract(draft: Draft, facts: Facts) -> Suggestion | None:
    task = _draft_task(draft, facts)
    if task is None:
        return None
    for profile in facts.profiles:
        lines = contract_lines(profile)
        if lines and all(line in task.instruction for line in lines):
            return Suggestion("profile", profile.name, "instruction.md states its toolchain rules")
    return None


def description(draft: Draft, facts: Facts) -> Suggestion | None:
    task = _draft_task(draft, facts)
    if task is None:
        return None
    first = next((line.strip() for line in task.instruction.splitlines() if line.strip()), "")
    return Suggestion("description", first, "first line of instruction.md") if first else None


def name(draft: Draft, facts: Facts) -> Suggestion | None:
    base = task_name(draft.task)
    if base is None:
        return None
    taken = {e.name for e in facts.experiments}
    n = next(i for i in range(1, len(taken) + 2) if f"{base}-{i}" not in taken)
    return Suggestion("name", f"{base}-{n}", "task name + next free number")


RULES: tuple[tuple[str, Rule], ...] = (
    ("task", recent_task),
    ("task", first_task),
    ("profile", profile_from_dockerfile),
    ("profile", profile_from_contract),
    ("description", description),
    ("name", name),
)
