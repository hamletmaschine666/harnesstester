"""Suggested defaults (design §4, §5.5): small pure rules over the draft and the facts.

A rule returns a ``Suggestion`` (value + the reason shown to the user) or ``None``. Rules are
registered per key in ``RULES``; the first rule of a key that returns a value wins. A new
default is a new function in one of the topic modules plus one entry in its ``RULES``.
"""

from __future__ import annotations

from harnesstester.tui.core.facts import Facts
from harnesstester.tui.core.model import Draft
from harnesstester.tui.core.suggest import agents, evaluators, run, task
from harnesstester.tui.core.suggest.base import Rule, Suggestion, strings

RULES: tuple[tuple[str, Rule], ...] = (
    *task.RULES,
    *agents.RULES,
    *run.RULES,
    *evaluators.RULES,
)
KEYS = tuple(dict.fromkeys(key for key, _ in RULES))


def lookup(key: str, draft: Draft, facts: Facts) -> Suggestion | None:
    for rule_key, rule in RULES:
        if rule_key == key and (found := rule(draft, facts)) is not None:
            return found
    return None


def suggest(draft: Draft, facts: Facts) -> tuple[Suggestion, ...]:
    """The winning suggestion of every key that has one."""
    found = (lookup(key, draft, facts) for key in KEYS)
    return tuple(s for s in found if s is not None)


__all__ = ["KEYS", "RULES", "Rule", "Suggestion", "lookup", "strings", "suggest"]
