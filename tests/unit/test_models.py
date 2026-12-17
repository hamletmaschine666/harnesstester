from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from harnesstester.config.models import AgentSpec, EvaluatorSpec
from harnesstester.domain.records import (
    ArchJudgeVerdict,
    RunRecord,
    Score,
    ScoreStatus,
    TrialPaths,
    TrialRecord,
    TrialStatus,
    utcnow,
)


def _score(**kw: object) -> Score:
    base: dict[str, object] = {
        "trial_id": "t",
        "evaluator": "e",
        "evaluator_version": "1",
        "metric": "m",
    }
    base.update(kw)
    return Score.model_validate(base)


def test_ok_score_needs_value_or_label() -> None:
    with pytest.raises(ValidationError, match="needs a value or a label"):
        _score()
    assert _score(value=0.0).value == 0.0
    assert _score(label="layered").label == "layered"


def test_error_and_skipped_scores_need_no_value() -> None:
    assert _score(status=ScoreStatus.ERROR, message="boom").status == "error"
    assert _score(status="skipped").status == ScoreStatus.SKIPPED


def test_score_forbids_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        _score(value=1, valu=2)


def test_trial_status_values_and_failed() -> None:
    assert {s.value for s in TrialStatus} == {
        "pending",
        "succeeded",
        "agent_failed",
        "verifier_failed",
        "timeout",
        "infra_error",
    }
    assert TrialStatus.TIMEOUT.failed
    assert not TrialStatus.SUCCEEDED.failed
    assert not TrialStatus.PENDING.failed


def test_trial_record_round_trip() -> None:
    rec = TrialRecord(
        trial_id="opencode__a__r1",
        run_id="r",
        experiment="x",
        profile="java-maven",
        agent=AgentSpec(harness="opencode", model="a"),
        repeat=1,
        status=TrialStatus.SUCCEEDED,
        started_at=utcnow(),
        finished_at=utcnow(),
        duration_s=1.0,
        harbor_version="0.0",
        paths=TrialPaths(workspace=Path("w"), trajectory=Path("t.json"), logs=Path("l")),
    )
    assert TrialRecord.model_validate_json(rec.model_dump_json()) == rec


def test_run_record_round_trip() -> None:
    rec = RunRecord(
        run_id="r",
        experiment="x",
        profile="p",
        tool_version="0.1.0",
        executor="fake",
        started_at=utcnow(),
        trials={"a": TrialStatus.PENDING},
    )
    assert RunRecord.model_validate_json(rec.model_dump_json()) == rec


def test_verdict_confidence_bounds() -> None:
    ok = {"architecture_style": "layered", "confidence": 0.5, "decisions": [], "rationale": "r"}
    assert ArchJudgeVerdict.model_validate(ok).confidence == 0.5
    with pytest.raises(ValidationError):
        ArchJudgeVerdict.model_validate({**ok, "confidence": 1.5})


def test_agent_env_holds_names_only() -> None:
    with pytest.raises(ValidationError, match="names, not values"):
        AgentSpec(harness="h", model="m", env=["sk-ant-123=abc"])


def test_evaluator_instance_name_defaults_to_type() -> None:
    assert EvaluatorSpec(type="build_test").instance_name == "build_test"
    assert EvaluatorSpec(type="command", name="loc").instance_name == "loc"
