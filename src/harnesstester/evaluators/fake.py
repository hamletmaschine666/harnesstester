"""``FakeEvaluator`` for tests and fake runs: emits fixed scores or fails on purpose."""

from __future__ import annotations

from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from harnesstester.domain.records import Score
from harnesstester.evaluators.base import Evaluator, TrialContext
from harnesstester.evaluators.registry import register


class FakeMetric(BaseModel):
    model_config = ConfigDict(extra="forbid")

    metric: str
    value: float | None = None
    label: str | None = None

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.value is None and self.label is None:
            raise ValueError("set value or label")
        return self


class FakeSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    metrics: list[FakeMetric] = Field(
        default_factory=lambda: [
            FakeMetric(metric="fake_value", value=1.0),
            FakeMetric(metric="fake_label", label="fake"),
        ]
    )
    fail_trials: list[str] = Field(default_factory=list)
    """Trial IDs on which evaluate() raises."""
    write_artifact: bool = True


@register
class FakeEvaluator(Evaluator):
    type = "fake"
    version = "0.0.0"
    settings_model = FakeSettings

    def evaluate(self, ctx: TrialContext, settings: BaseModel) -> list[Score]:
        assert isinstance(settings, FakeSettings)
        if ctx.trial_id in settings.fail_trials:
            raise RuntimeError(f"fake failure on {ctx.trial_id}")
        if settings.write_artifact:
            (ctx.artifacts_dir / "fake.txt").write_text("fake artifact\n", encoding="utf-8")
        return [
            self.score(ctx, m.metric, value=m.value, label=m.label, rationale="fake")
            for m in settings.metrics
        ]
