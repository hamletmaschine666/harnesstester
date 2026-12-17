"""``arch_judge``: LLM judges classify the architecture and answer a design checklist.

FR-EV-ARCH-1..6. One score set per judge (``judge`` = model id) plus ``agreement`` when there
are several judges. The full prompt and raw reply of every call are kept as artifacts.
"""

from __future__ import annotations

import json
import re
from typing import Any, NamedTuple, Self

from pydantic import BaseModel, ConfigDict, Field, PositiveInt, ValidationError, model_validator

from harnesstester.config.paths import ExistingPath
from harnesstester.config.slugs import model_slug
from harnesstester.domain.records import ArchJudgeVerdict, Score, ScoreStatus
from harnesstester.evaluators.base import Evaluator, TrialContext
from harnesstester.evaluators.registry import register
from harnesstester.judges.client import JudgeClient, JudgeReply
from harnesstester.judges.prompt_builder import BuiltPrompt, PromptInputs, build_prompt
from harnesstester.profiles.models import ToolchainProfile

STYLE = "architecture_style"
RETRY_NOTE = (
    "\n\nYour previous reply was not valid JSON for the required schema ({error}). "
    "Reply again with only the JSON object."
)


class ArchJudgeSettings(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    judges: list[str] = Field(min_length=1)
    """Judge models as provider/model."""
    rubric: ExistingPath
    token_budget: PositiveInt = 120_000
    judge_include: list[str] = Field(min_length=1)
    """Defaults to the profile's judge_include."""
    judge_exclude: list[str] = Field(default_factory=list)
    """Defaults to the profile's judge_exclude."""
    exclude_from_judge: list[str] = Field(default_factory=list)
    """Added to judge_exclude, e.g. harness-specific files."""
    taxonomy: list[str] = Field(min_length=1)
    decisions: list[str] = Field(default_factory=list)
    judge_params: dict[str, Any] = Field(default_factory=dict)
    """Extra LiteLLM parameters for every judge call, e.g. reasoning_effort: medium."""

    @model_validator(mode="after")
    def _check(self) -> Self:
        if "other" not in self.taxonomy:
            raise ValueError("taxonomy must include 'other'")
        for field_name in ("judges", "taxonomy", "decisions"):
            values: list[str] = getattr(self, field_name)
            if len(set(values)) != len(values):
                raise ValueError(f"{field_name} must not contain duplicates")
        for reserved in ("model", "messages", "response_format", "api_key"):
            if reserved in self.judge_params:
                raise ValueError(f"judge_params must not set '{reserved}'")
        return self


def verdict_schema(taxonomy: list[str], decisions: list[str]) -> dict[str, Any]:
    """JSON schema for structured output (strict mode: every property required, no extras)."""
    decision: dict[str, Any] = {
        "type": "object",
        "properties": {
            "key": {"type": "string", "enum": decisions} if decisions else {"type": "string"},
            "present": {"type": "boolean"},
            "evidence": {"type": "array", "items": {"type": "string"}},
            "note": {"type": ["string", "null"]},
        },
        "required": ["key", "present", "evidence", "note"],
        "additionalProperties": False,
    }
    return {
        "type": "object",
        "properties": {
            STYLE: {"type": "string", "enum": taxonomy},
            "secondary_styles": {"type": "array", "items": {"type": "string", "enum": taxonomy}},
            "confidence": {"type": "number", "minimum": 0, "maximum": 1},
            "decisions": {"type": "array", "items": decision},
            "rationale": {"type": "string"},
        },
        "required": [STYLE, "secondary_styles", "confidence", "decisions", "rationale"],
        "additionalProperties": False,
    }


_FENCED = re.compile(r"^\s*```(?:json)?\s*\n(.*)\n\s*```\s*$", re.DOTALL)


def parse_verdict(text: str) -> ArchJudgeVerdict:
    """Parse a reply; tolerates a Markdown code fence around the JSON."""
    m = _FENCED.match(text)
    return ArchJudgeVerdict.model_validate_json(m.group(1) if m else text.strip())


class JudgeReplyError(Exception):
    pass


class JudgeRequest(NamedTuple):
    """One judge call: which model, the prompt, the reply schema and model parameters."""

    judge: str
    built: BuiltPrompt
    schema: dict[str, Any]
    params: dict[str, Any]


@register
class ArchJudgeEvaluator(Evaluator):
    type = "arch_judge"
    version = "1.0.0"
    settings_model = ArchJudgeSettings

    @classmethod
    def profile_defaults(cls, profile: ToolchainProfile) -> dict[str, Any]:
        return {
            "judge_include": list(profile.judge_include),
            "judge_exclude": list(profile.judge_exclude),
        }

    def evaluate(self, ctx: TrialContext, settings: BaseModel) -> list[Score]:
        assert isinstance(settings, ArchJudgeSettings)
        client = ctx.services.judge
        template = settings.rubric.read_text(encoding="utf-8")
        schema = verdict_schema(settings.taxonomy, settings.decisions)
        inputs = PromptInputs(
            template=template,
            taxonomy=settings.taxonomy,
            decisions=settings.decisions,
            include=settings.judge_include,
            exclude=[*settings.judge_exclude, *settings.exclude_from_judge],
            budget=settings.token_budget,
        )
        scores: list[Score] = []
        styles: dict[str, str | None] = {}
        manifests: dict[str, Any] = {}
        for judge in settings.judges:

            def count(text: str, judge: str = judge) -> int:
                return client.count_tokens(judge, text)

            built = build_prompt(ctx.workspace, inputs, count)
            manifests[judge] = built.manifest(settings.token_budget)
            try:
                request = JudgeRequest(judge, built, schema, settings.judge_params)
                verdict = self._ask(ctx, client, request)
                judge_scores = self._scores(ctx, judge, verdict, settings)
            except Exception as exc:
                judge_scores = [self._error(ctx, judge, STYLE, f"{type(exc).__name__}: {exc}")]
            scores += judge_scores
            style = next((s for s in judge_scores if s.metric == STYLE), None)
            styles[judge] = style.label if style and style.status == ScoreStatus.OK else None
        ctx.write_artifact("input_manifest.json", json.dumps(manifests, indent=2) + "\n")
        if len(settings.judges) >= 2:
            scores.append(self._agreement(ctx, styles))
        return scores

    def _ask(
        self, ctx: TrialContext, client: JudgeClient, request: JudgeRequest
    ) -> ArchJudgeVerdict:
        judge, built, schema, params = request
        slug = model_slug(judge)
        prompt = built.text
        ctx.write_artifact(f"{slug}.prompt.md", prompt)
        replies: list[JudgeReply] = []
        try:
            for attempt in range(2):  # one retry on invalid JSON
                reply = client.complete(judge, prompt, schema, params)
                replies.append(reply)
                try:
                    return parse_verdict(reply.text)
                except (ValidationError, ValueError) as exc:
                    if attempt == 1:
                        raise JudgeReplyError(f"invalid reply after retry: {_short(exc)}") from exc
                    prompt = built.text + RETRY_NOTE.format(error=_short(exc))
            raise AssertionError("unreachable")
        finally:
            dump = [r.raw or {"content": r.text} for r in replies]
            ctx.write_artifact(f"{slug}.reply.json", json.dumps(dump, indent=2, default=str) + "\n")

    def _scores(
        self, ctx: TrialContext, judge: str, v: ArchJudgeVerdict, settings: ArchJudgeSettings
    ) -> list[Score]:
        if v.architecture_style not in settings.taxonomy:
            return [
                self._error(
                    ctx, judge, STYLE, f"label '{v.architecture_style}' is not in the taxonomy"
                )
            ]
        scores = [
            self.score(
                ctx,
                STYLE,
                label=v.architecture_style,
                value=v.confidence,
                rationale=v.rationale,
                judge=judge,
            ),
            self.score(ctx, "secondary_styles", label=",".join(v.secondary_styles), judge=judge),
        ]
        answered = {d.key: d for d in v.decisions}
        for key in settings.decisions:
            metric = f"decision.{key}"
            d = answered.get(key)
            if d is None:
                scores.append(self._error(ctx, judge, metric, "judge did not answer this item"))
                continue
            scores.append(
                self.score(
                    ctx,
                    metric,
                    value=1.0 if d.present else 0.0,
                    evidence=d.evidence,
                    rationale=d.note,
                    judge=judge,
                )
            )
        return scores

    def _agreement(self, ctx: TrialContext, styles: dict[str, str | None]) -> Score:
        failed = [j for j, s in styles.items() if s is None]
        if failed:
            return self.status_score(
                ctx.trial_id,
                ScoreStatus.SKIPPED,
                f"no style label from: {', '.join(failed)}",
                metric="agreement",
            )
        labels = set(styles.values())
        return self.score(
            ctx,
            "agreement",
            value=1.0 if len(labels) == 1 else 0.0,
            rationale="; ".join(f"{j}: {s}" for j, s in styles.items()),
        )

    def _error(self, ctx: TrialContext, judge: str, metric: str, message: str) -> Score:
        score = self.status_score(ctx.trial_id, ScoreStatus.ERROR, message, metric=metric)
        return score.model_copy(update={"judge": judge})


def _short(exc: Exception, limit: int = 300) -> str:
    text = str(exc).replace("\n", " ")
    return text if len(text) <= limit else text[:limit] + "..."
