"""One-screen verdict of a ``harnesstester try`` run: did the agent pass acceptance (pure)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from harnesstester.domain.records import Score, ScoreStatus, TrialRecord

ACCEPTANCE = "acceptance"
TRAJECTORY = "trajectory_stats"


@dataclass(frozen=True)
class Verdict:
    passed: bool
    lines: tuple[str, ...]


def _metric(scores: Sequence[Score], metric: str) -> Score | None:
    return next((s for s in scores if s.metric == metric), None)


def _value(scores: Sequence[Score], metric: str) -> float | None:
    score = _metric(scores, metric)
    return score.value if score is not None and score.status is ScoreStatus.OK else None


def acceptance_line(scores: Sequence[Score]) -> tuple[bool, str]:
    """Whether every acceptance case passed, and a line saying so."""
    passed, total = _value(scores, "acceptance_passed"), _value(scores, "acceptance_total")
    if passed is None or total is None:
        first = scores[0] if scores else None
        why = (first.message or first.status.value) if first is not None else "no scores"
        return False, f"acceptance: not measured ({why})"
    ok = total > 0 and passed == total
    return ok, f"acceptance: {int(passed)}/{int(total)} cases passed"


def usage_line(trial: TrialRecord, scores: Sequence[Score]) -> str:
    """Steps and cost, from trajectory_stats where measured, else the trial record."""
    steps = _value(scores, "steps")
    cost = _value(scores, "cost_usd")
    cost = cost if cost is not None else trial.cost_usd
    parts = [
        f"{int(steps)} steps" if steps is not None else "steps unknown",
        f"${cost:.4f}" if cost is not None else "cost unknown",
        f"{trial.duration_s:.0f}s" if trial.duration_s is not None else "duration unknown",
    ]
    return "usage: " + ", ".join(parts)


def trial_verdict(trial: TrialRecord, scores: Mapping[str, Sequence[Score]]) -> Verdict:
    accepted, acceptance = acceptance_line(scores.get(ACCEPTANCE, ()))
    passed = accepted and not trial.status.failed
    head = f"{'PASS' if passed else 'FAIL'}  {trial.agent.harness} x {trial.agent.model}"
    status = f"trial: {trial.status.value}" + (f" ({trial.message})" if trial.message else "")
    usage = usage_line(trial, scores.get(TRAJECTORY, ()))
    return Verdict(passed, (head, f"  {status}", f"  {acceptance}", f"  {usage}"))


def verdict(
    trials: Sequence[TrialRecord], scores: Mapping[str, Mapping[str, Sequence[Score]]]
) -> Verdict:
    """All trials' verdicts; passed only when every trial passed (and there was one)."""
    parts = [trial_verdict(t, scores.get(t.trial_id, {})) for t in trials]
    lines = tuple(line for p in parts for line in p.lines) or ("FAIL  no trials ran",)
    return Verdict(bool(parts) and all(p.passed for p in parts), lines)
