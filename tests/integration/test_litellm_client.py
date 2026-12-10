"""The real LiteLLM client path, offline: litellm's mock_response skips the network call."""

from __future__ import annotations

import json

import pytest

from harnesstester.evaluators.arch_judge import parse_verdict, verdict_schema
from harnesstester.judges.client import LiteLLMJudgeClient

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("model", ["anthropic/judge-model", "openai/judge-model"])
def test_structured_call_without_network(model: str) -> None:
    secret = "sk-test-secret-123456"
    client = LiteLLMJudgeClient(environ={"ANTHROPIC_API_KEY": secret, "OPENAI_API_KEY": secret})
    reply_json = json.dumps(
        {
            "architecture_style": "layered",
            "secondary_styles": [],
            "confidence": 0.5,
            "decisions": [],
            "rationale": "r",
        }
    )
    reply = client.complete(
        model,
        "prompt",
        verdict_schema(["layered", "other"], []),
        {"mock_response": reply_json, "reasoning_effort": "medium"},
    )
    assert parse_verdict(reply.text).architecture_style == "layered"
    assert secret not in json.dumps(reply.raw)  # the raw reply goes to the artifacts
    assert client.count_tokens(model, "hello world") > 0
