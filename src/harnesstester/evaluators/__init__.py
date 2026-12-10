"""Evaluator plugins. Importing this package registers every built-in evaluator.

To add one: create a module with a ``@register``-decorated ``Evaluator`` subclass and add one
import line below.
"""

from harnesstester.evaluators import (  # noqa: F401  (registration side effect)
    acceptance,
    arch_judge,
    arch_rules,
    build_test,
    command,
    fake,
    sonarqube,
    trajectory_stats,
)
from harnesstester.evaluators.base import Evaluator, TrialContext
from harnesstester.evaluators.registry import get, known_types, register

__all__ = ["Evaluator", "TrialContext", "get", "known_types", "register"]
