"""The wizard's steps, in order. A new step is one module and one entry here."""

from __future__ import annotations

from types import MappingProxyType

from harnesstester.tui.core.steps.agents import EFFORT, HARNESSES, MODELS
from harnesstester.tui.core.steps.base import Interpretation, Step
from harnesstester.tui.core.steps.evaluators import EVALUATORS, JUDGES
from harnesstester.tui.core.steps.name import NAME
from harnesstester.tui.core.steps.run import CONCURRENCY, REPEATS
from harnesstester.tui.core.steps.task import PROFILE, TASK

ORDER: tuple[Step, ...] = (
    TASK,
    PROFILE,
    HARNESSES,
    MODELS,
    EFFORT,
    REPEATS,
    CONCURRENCY,
    EVALUATORS,
    JUDGES,
    NAME,
)
STEPS = MappingProxyType({step.name: step for step in ORDER})
NAMES = tuple(step.name for step in ORDER)

__all__ = ["NAMES", "ORDER", "STEPS", "Interpretation", "Step"]
