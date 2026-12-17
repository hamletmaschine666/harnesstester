"""Which evaluator runs on which trial (pure).

The plan is computed before anything runs, so ``evaluate`` and a dry run show the same work.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass

from harnesstester.config.models import EvaluatorSpec
from harnesstester.domain.records import TrialRecord


@dataclass(frozen=True)
class EvalJob:
    trial: TrialRecord
    evaluator: EvaluatorSpec

    @property
    def name(self) -> str:
        return self.evaluator.instance_name


@dataclass(frozen=True)
class EvaluationPlan:
    jobs: tuple[EvalJob, ...]
    skipped_existing: int = 0
    """Jobs left out because the trial already has that evaluator's scores."""


def unknown_names(wanted: Collection[str] | None, known: Collection[str]) -> list[str]:
    return sorted(set(wanted or ()) - set(known))


def plan_evaluation(
    trials: Sequence[TrialRecord],
    evaluators: Sequence[EvaluatorSpec],
    only: Collection[str] | None = None,
    scored: Collection[tuple[str, str]] = frozenset(),
) -> EvaluationPlan:
    """Every (trial, evaluator) pair in config order, minus evaluators outside ``only`` and
    pairs in ``scored`` (``(trial_id, evaluator name)`` that already have scores)."""
    selected = [e for e in evaluators if only is None or e.instance_name in only]
    pairs = [(t, e) for t in trials for e in selected]
    jobs = tuple(EvalJob(t, e) for t, e in pairs if (t.trial_id, e.instance_name) not in scored)
    return EvaluationPlan(jobs, skipped_existing=len(pairs) - len(jobs))
