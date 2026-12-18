"""The verdict ``harnesstester try`` prints (pure)."""

from __future__ import annotations

from pathlib import Path

from harnesstester.config.models import AgentSpec
from harnesstester.domain.records import (
    Score,
    ScoreStatus,
    TrialPaths,
    TrialRecord,
    TrialStatus,
)
from harnesstester.report.verdict import acceptance_line, usage_line, verdict

PATHS = TrialPaths(workspace=Path("w"), trajectory=Path("t.json"), logs=Path("l"))


def _trial(status: TrialStatus = TrialStatus.SUCCEEDED, **extra: object) -> TrialRecord:
    return TrialRecord.model_validate(
        {
            "trial_id": "t1",
            "run_id": "r",
            "experiment": "hello-world",
            "profile": "python-uv",
            "agent": AgentSpec(harness="opencode", model="anthropic/small"),
            "repeat": 1,
            "status": status,
            "harbor_version": "0",
            "paths": PATHS,
            **extra,
        }
    )


def _score(metric: str, value: float | None = None, **extra: object) -> Score:
    return Score.model_validate(
        {
            "trial_id": "t1",
            "evaluator": "e",
            "evaluator_version": "1",
            "metric": metric,
            "value": value,
            **extra,
        }
    )


ALL_PASSED = [_score("acceptance_passed", 2), _score("acceptance_total", 2)]


def test_passing_trial() -> None:
    usage = [_score("steps", 7), _score("cost_usd", 0.0031)]
    result = verdict(
        [_trial(duration_s=42.4)], {"t1": {"acceptance": ALL_PASSED, "trajectory_stats": usage}}
    )
    assert result.passed
    assert result.lines == (
        "PASS  opencode x anthropic/small",
        "  trial: succeeded",
        "  acceptance: 2/2 cases passed",
        "  usage: 7 steps, $0.0031, 42s",
    )


def test_partial_acceptance_fails() -> None:
    ok, line = acceptance_line([_score("acceptance_passed", 1), _score("acceptance_total", 2)])
    assert not ok and line == "acceptance: 1/2 cases passed"
    assert not acceptance_line([_score("acceptance_passed", 0), _score("acceptance_total", 0)])[0]


def test_unmeasured_acceptance_says_why() -> None:
    errored = [_score("acceptance_passed", status=ScoreStatus.ERROR, message="build failed")]
    assert acceptance_line(errored) == (False, "acceptance: not measured (build failed)")
    skipped = [_score("acceptance_passed", status=ScoreStatus.SKIPPED)]
    assert acceptance_line(skipped) == (False, "acceptance: not measured (skipped)")
    assert acceptance_line([]) == (False, "acceptance: not measured (no scores)")


def test_failed_trial_fails_even_with_old_scores() -> None:
    trial = _trial(TrialStatus.TIMEOUT, message="agent timed out")
    result = verdict([trial], {"t1": {"acceptance": ALL_PASSED}})
    assert not result.passed
    assert result.lines[:2] == (
        "FAIL  opencode x anthropic/small",
        "  trial: timeout (agent timed out)",
    )


def test_usage_falls_back_to_the_trial_record() -> None:
    assert usage_line(_trial(cost_usd=0.5), []) == "usage: steps unknown, $0.5000, duration unknown"


def test_no_trials_is_a_failure() -> None:
    assert not verdict([], {}).passed
    assert verdict([], {}).lines == ("FAIL  no trials ran",)
