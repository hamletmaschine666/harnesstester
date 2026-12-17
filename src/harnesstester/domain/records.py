"""Records written to the results tree (spec section 5): trials, scores, runs, judge verdicts."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from harnesstester.config.models import AgentSpec


def utcnow() -> datetime:
    return datetime.now(UTC)


class TrialStatus(StrEnum):
    PENDING = "pending"
    SUCCEEDED = "succeeded"
    AGENT_FAILED = "agent_failed"
    VERIFIER_FAILED = "verifier_failed"
    TIMEOUT = "timeout"
    INFRA_ERROR = "infra_error"

    @property
    def failed(self) -> bool:
        return self not in (TrialStatus.PENDING, TrialStatus.SUCCEEDED)


class TrialPaths(BaseModel):
    """Paths relative to the run directory."""

    model_config = ConfigDict(frozen=True)

    workspace: Path
    trajectory: Path
    logs: Path
    harbor_trial_dir: Path | None = None


class TrialRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    trial_id: str
    """<harness>__<model-slug>__r<k>"""
    run_id: str
    experiment: str
    profile: str
    agent: AgentSpec
    repeat: int = Field(ge=1)
    status: TrialStatus
    started_at: datetime | None = None
    finished_at: datetime | None = None
    duration_s: float | None = None
    harbor_version: str
    harness_version: str | None = None
    reward: dict[str, float] = Field(default_factory=dict)
    """From Harbor's verifier."""
    tokens_in: int | None = None
    tokens_out: int | None = None
    cost_usd: float | None = None
    paths: TrialPaths
    message: str | None = None
    """Failure detail when status is a failure (added field)."""


class ScoreStatus(StrEnum):
    OK = "ok"
    ERROR = "error"
    SKIPPED = "skipped"


class Score(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    trial_id: str
    evaluator: str
    """Evaluator instance name."""
    evaluator_version: str
    metric: str = Field(min_length=1)
    """e.g. "test_pass_rate", "architecture_style", "code_smells"."""
    value: float | None = None
    label: str | None = None
    rationale: str | None = None
    evidence: list[str] = Field(default_factory=list)
    """Workspace file paths or artifact references."""
    judge: str | None = None
    """Model id when an LLM produced the score."""
    status: ScoreStatus = ScoreStatus.OK
    message: str | None = None
    """Error text when status != OK."""
    created_at: datetime = Field(default_factory=utcnow)

    @model_validator(mode="after")
    def _ok_needs_value_or_label(self) -> Self:
        if self.status == ScoreStatus.OK and self.value is None and self.label is None:
            raise ValueError("a score with status 'ok' needs a value or a label")
        return self


class DesignDecision(BaseModel):
    model_config = ConfigDict(frozen=True)

    key: str
    """From the configured checklist, e.g. "event_store"."""
    present: bool
    evidence: list[str] = Field(default_factory=list)
    note: str | None = None


class ArchJudgeVerdict(BaseModel):
    """Structured output requested from each architecture judge."""

    model_config = ConfigDict(frozen=True)

    architecture_style: str
    secondary_styles: list[str] = Field(default_factory=list)
    confidence: float = Field(ge=0.0, le=1.0)
    decisions: list[DesignDecision]
    rationale: str


class RunRecord(BaseModel):
    """run.json"""

    model_config = ConfigDict(frozen=True)

    run_id: str
    experiment: str
    profile: str
    tool_version: str
    git_commit: str | None = None
    harbor_version: str | None = None
    harness_versions: dict[str, dict[str, str | None]] = Field(default_factory=dict)
    """Per harness: pinned and installed CLI versions (FR-RUN-10, filled in M1)."""
    executor: str
    started_at: datetime
    finished_at: datetime | None = None
    trials: dict[str, TrialStatus] = Field(default_factory=dict)
    evaluator_errors: int = 0


def with_trials(
    record: RunRecord,
    trials: Sequence[TrialRecord],
    harness_versions: Mapping[str, Mapping[str, str | None]],
) -> RunRecord:
    """The run record after the executor finished: trial statuses and harness versions."""
    statuses = {**record.trials, **{t.trial_id: t.status for t in trials}}
    versions = {h: dict(v) for h, v in harness_versions.items()}
    return record.model_copy(update={"trials": statuses, "harness_versions": versions})


def finished(record: RunRecord, evaluator_errors: int, at: datetime) -> RunRecord:
    return record.model_copy(update={"evaluator_errors": evaluator_errors, "finished_at": at})


def with_evaluator_errors(record: RunRecord, evaluator_errors: int) -> RunRecord:
    return record.model_copy(update={"evaluator_errors": evaluator_errors})
