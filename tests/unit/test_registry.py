from __future__ import annotations

from typing import ClassVar

import pytest
from pydantic import BaseModel

from harnesstester import evaluators
from harnesstester.domain.records import Score
from harnesstester.evaluators.base import Evaluator, TrialContext
from harnesstester.evaluators.registry import UnknownEvaluatorError, register, unregister

BUILTINS = {
    "build_test",
    "acceptance",
    "arch_rules",
    "arch_judge",
    "sonarqube",
    "command",
    "trajectory_stats",
    "fake",
}


def test_builtins_registered() -> None:
    assert set(evaluators.known_types()) >= BUILTINS


def test_unknown_type() -> None:
    with pytest.raises(UnknownEvaluatorError):
        evaluators.get("nope")


def test_new_evaluator_needs_only_registration() -> None:
    class Mine(Evaluator):
        type: ClassVar[str] = "mine_test"
        version: ClassVar[str] = "1"

        def evaluate(self, ctx: TrialContext, settings: BaseModel) -> list[Score]:
            return []

    try:
        register(Mine)
        assert evaluators.get("mine_test") is Mine
        assert Mine().name == "mine_test"
    finally:
        unregister("mine_test")


def test_duplicate_type_rejected() -> None:
    class Other(Evaluator):
        type: ClassVar[str] = "fake"
        version: ClassVar[str] = "1"

        def evaluate(self, ctx: TrialContext, settings: BaseModel) -> list[Score]:
            return []

    with pytest.raises(ValueError, match="already registered"):
        register(Other)
