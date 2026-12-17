from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from harnesstester.domain.records import Score, ScoreStatus
from harnesstester.evaluators.arch_judge import (
    ArchJudgeEvaluator,
    ArchJudgeSettings,
    parse_verdict,
    verdict_schema,
)
from harnesstester.evaluators.base import TrialContext
from harnesstester.judges.client import FakeJudgeClient, scripted_judge_from_env
from harnesstester.loading.settings import resolve_settings
from tests.conftest import REPO_ROOT
from tests.unit.fakes import make_ctx

A, B = "anthropic/judge-a", "openai/judge-b"
TAXONOMY = ["event_sourcing", "layered", "other"]
DECISIONS = ["event_store", "tests_present"]


def verdict(style: str = "layered", **over: Any) -> str:
    v: dict[str, Any] = {
        "architecture_style": style,
        "secondary_styles": ["other"],
        "confidence": 0.8,
        "decisions": [
            {"key": "event_store", "present": False, "evidence": [], "note": "no log"},
            {"key": "tests_present", "present": True, "evidence": ["src/T.java"], "note": "ok"},
        ],
        "rationale": "because",
    }
    v.update(over)
    return json.dumps(v)


def run(
    tmp_path: Path, client: FakeJudgeClient, judges: list[str] | None = None, **settings: Any
) -> tuple[TrialContext, list[Score]]:
    ctx = make_ctx(tmp_path, "arch_judge", judge_client=client)
    assert isinstance(ctx, TrialContext)
    resolved = resolve_settings(
        ArchJudgeEvaluator,
        ctx.profile,
        {
            "judges": judges or [A],
            "rubric": str(REPO_ROOT / "prompts" / "arch_judge.md"),
            "taxonomy": TAXONOMY,
            "decisions": DECISIONS,
            "judge_include": ["**"],
            **settings,
        },
    )
    return ctx, ArchJudgeEvaluator().evaluate(ctx, resolved)


def by_metric(scores: list[Score], judge: str | None = None) -> dict[str, Score]:
    return {s.metric: s for s in scores if judge is None or s.judge == judge}


def test_score_mapping(tmp_path: Path) -> None:
    client = FakeJudgeClient(verdict())
    ctx, scores = run(tmp_path, client, judge_params={"reasoning_effort": "medium"})
    m = by_metric(scores)
    assert m["architecture_style"].label == "layered"
    assert m["architecture_style"].value == 0.8
    assert m["architecture_style"].rationale == "because"
    assert m["architecture_style"].judge == A
    assert m["secondary_styles"].label == "other"
    assert m["decision.event_store"].value == 0.0
    assert m["decision.tests_present"].value == 1.0
    assert m["decision.tests_present"].evidence == ["src/T.java"]
    assert "agreement" not in m  # only one judge
    assert client.calls[0][2] == {"reasoning_effort": "medium"}
    art = ctx.artifacts_dir
    assert "class Main" in (art / "anthropic-judge-a.prompt.md").read_text()
    assert json.loads((art / "anthropic-judge-a.reply.json").read_text())[0]["fake"] is True
    manifest = json.loads((art / "input_manifest.json").read_text())
    assert manifest[A]["included"] == ["src/Main.java"]


def test_two_judges_agreement(tmp_path: Path) -> None:
    _, same = run(tmp_path / "1", FakeJudgeClient(verdict()), [A, B])
    assert by_metric(same)["agreement"].value == 1.0
    client = FakeJudgeClient({A: verdict("layered"), B: verdict("event_sourcing")})
    _, differ = run(tmp_path / "2", client, [A, B])
    assert by_metric(differ)["agreement"].value == 0.0
    assert by_metric(differ, B)["architecture_style"].label == "event_sourcing"


def test_one_failing_judge_keeps_the_other(tmp_path: Path) -> None:
    client = FakeJudgeClient({A: verdict(), B: "RAISE:rate limited"})
    _, scores = run(tmp_path, client, [A, B])
    assert by_metric(scores, A)["architecture_style"].status is ScoreStatus.OK
    failed = by_metric(scores, B)["architecture_style"]
    assert failed.status is ScoreStatus.ERROR
    assert "rate limited" in (failed.message or "")
    assert by_metric(scores)["agreement"].status is ScoreStatus.SKIPPED


def test_retry_once_on_invalid_json(tmp_path: Path) -> None:
    client = FakeJudgeClient({A: ["not json", "```json\n" + verdict() + "\n```"]})
    ctx, scores = run(tmp_path, client)
    assert by_metric(scores)["architecture_style"].label == "layered"
    assert len(client.calls) == 2
    assert "not valid JSON" in client.calls[1][1]
    assert len(json.loads((ctx.artifacts_dir / "anthropic-judge-a.reply.json").read_text())) == 2


def test_invalid_twice_is_an_error(tmp_path: Path) -> None:
    _, scores = run(tmp_path, FakeJudgeClient("{}"))
    s = by_metric(scores)["architecture_style"]
    assert s.status is ScoreStatus.ERROR
    assert "after retry" in (s.message or "")


def test_label_outside_taxonomy(tmp_path: Path) -> None:
    _, scores = run(tmp_path, FakeJudgeClient(verdict("microservices")))
    s = by_metric(scores)["architecture_style"]
    assert s.status is ScoreStatus.ERROR
    assert "not in the taxonomy" in (s.message or "")


def test_unanswered_decision(tmp_path: Path) -> None:
    _, scores = run(tmp_path, FakeJudgeClient(verdict(decisions=[])))
    assert by_metric(scores)["decision.event_store"].status is ScoreStatus.ERROR


def test_schema_is_strict_and_constrained() -> None:
    schema = verdict_schema(TAXONOMY, DECISIONS)
    assert schema["properties"]["architecture_style"]["enum"] == TAXONOMY
    assert schema["additionalProperties"] is False
    item = schema["properties"]["decisions"]["items"]
    assert set(item["required"]) == set(item["properties"])
    assert parse_verdict(verdict()).confidence == 0.8


def test_settings_validation(tmp_path: Path) -> None:
    rubric = str(REPO_ROOT / "prompts" / "arch_judge.md")
    base = {"judges": [A], "rubric": rubric, "judge_include": ["**"]}
    with pytest.raises(ValueError, match="other"):
        ArchJudgeSettings.model_validate({**base, "taxonomy": ["layered"]})
    with pytest.raises(ValueError, match="response_format"):
        ArchJudgeSettings.model_validate(
            {**base, "taxonomy": ["other"], "judge_params": {"response_format": {}}}
        )


def test_scripted_judge_from_env(tmp_path: Path) -> None:
    reply = tmp_path / "reply.json"
    reply.write_text(verdict())
    assert scripted_judge_from_env({}) is None
    client = scripted_judge_from_env({"HARNESSTESTER_JUDGE_REPLY": str(reply)})
    assert client is not None
    assert client.complete("x/y", "p", {}, {}).text == verdict()
