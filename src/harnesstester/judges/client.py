"""Judge model clients (FR-EV-ARCH-1, NFR-8).

``LiteLLMJudgeClient`` talks to real models; ``FakeJudgeClient`` returns scripted replies so that
tests and key-free runs never need network or API keys.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol

# Provider prefix -> environment variable holding its key (looked up in env + .env).
PROVIDER_KEYS = {
    "anthropic": "ANTHROPIC_API_KEY",
    "openai": "OPENAI_API_KEY",
    "gemini": "GEMINI_API_KEY",
    "mistral": "MISTRAL_API_KEY",
    "deepseek": "DEEPSEEK_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
    "xai": "XAI_API_KEY",
}


@dataclass(frozen=True)
class JudgeReply:
    text: str
    """The model's message content (expected to be JSON)."""
    raw: dict[str, Any] = field(default_factory=dict)
    """The full provider response, for the artifacts."""


class JudgeClient(Protocol):
    def complete(
        self, model: str, prompt: str, schema: dict[str, Any], params: Mapping[str, Any]
    ) -> JudgeReply: ...

    def count_tokens(self, model: str, text: str) -> int: ...


def approx_tokens(text: str) -> int:
    return (len(text) + 3) // 4


class LiteLLMJudgeClient:
    """Calls a judge through LiteLLM with structured output and temperature 0."""

    def __init__(self, environ: Mapping[str, str] | None = None, timeout_s: float = 600) -> None:
        if environ is None:
            from harnesstester.secrets_env import merged_environ

            environ = merged_environ()
        self.environ = environ
        self.timeout_s = timeout_s

    @staticmethod
    def _litellm() -> Any:
        os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")  # no network at import
        import litellm

        litellm.telemetry = False
        return litellm

    def _api_key(self, model: str) -> str | None:
        var = PROVIDER_KEYS.get(model.split("/", 1)[0])
        return self.environ.get(var) if var else None

    def complete(
        self, model: str, prompt: str, schema: dict[str, Any], params: Mapping[str, Any]
    ) -> JudgeReply:
        litellm = self._litellm()
        kwargs: dict[str, Any] = {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "arch_judge_verdict", "schema": schema, "strict": True},
            },
            "drop_params": True,  # e.g. reasoning models that reject temperature
            "timeout": self.timeout_s,
            **params,
        }
        key = self._api_key(model)
        if key:
            kwargs["api_key"] = key
        response = litellm.completion(**kwargs)
        text = response.choices[0].message.content or ""
        return JudgeReply(text=text, raw=response.model_dump(mode="json"))

    def count_tokens(self, model: str, text: str) -> int:
        try:
            return int(self._litellm().token_counter(model=model, text=text))
        except Exception:
            return approx_tokens(text)


Script = Callable[[str, str], str]


class FakeJudgeClient:
    """Returns scripted replies: a fixed text, a per-model mapping, or a callable."""

    def __init__(self, reply: str | Mapping[str, str | list[str]] | Script) -> None:
        self.reply = reply
        self.calls: list[tuple[str, str, Mapping[str, Any]]] = []
        self._served: dict[str, int] = {}

    def complete(
        self, model: str, prompt: str, schema: dict[str, Any], params: Mapping[str, Any]
    ) -> JudgeReply:
        self.calls.append((model, prompt, dict(params)))
        if callable(self.reply):
            text = self.reply(model, prompt)
        elif isinstance(self.reply, str):
            text = self.reply
        else:
            entry = self.reply[model]
            if isinstance(entry, list):
                n = self._served.get(model, 0)
                self._served[model] = n + 1
                text = entry[min(n, len(entry) - 1)]
            else:
                text = entry
        if text.startswith("RAISE:"):
            raise RuntimeError(text.removeprefix("RAISE:"))
        return JudgeReply(text=text, raw={"fake": True, "content": text})

    def count_tokens(self, model: str, text: str) -> int:
        return approx_tokens(text)


JUDGE_REPLY_VAR = "HARNESSTESTER_JUDGE_REPLY"


def scripted_judge_from_env(environ: Mapping[str, str] | None = None) -> FakeJudgeClient | None:
    """Key-free runs: ``HARNESSTESTER_JUDGE_REPLY=<file>`` makes every judge return that file."""
    env = os.environ if environ is None else environ
    path = env.get(JUDGE_REPLY_VAR)
    if not path:
        return None
    from pathlib import Path

    return FakeJudgeClient(Path(path).read_text(encoding="utf-8"))
