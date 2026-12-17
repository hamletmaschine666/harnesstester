"""Evaluator interface (FR-EVAL-1).

An evaluator reads one trial's outputs through a ``TrialContext`` and returns scores. It never
runs inside the agent's container (FR-EVAL-3).
"""

from __future__ import annotations

import builtins
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Any, ClassVar

from pydantic import BaseModel, ConfigDict

from harnesstester.containers import ContainerRunner, DockerRunner, Mount, cache_volume
from harnesstester.domain.records import Score, ScoreStatus, TrialRecord
from harnesstester.profiles.models import ToolchainProfile


class NoSettings(BaseModel):
    """Settings model for evaluators without settings."""

    model_config = ConfigDict(extra="forbid")


@dataclass(frozen=True)
class TrialContext:
    """What an evaluator may see of one trial.

    ``workspace``, ``trajectory`` and ``logs`` are inputs and must not be modified;
    ``artifacts_dir`` is the evaluator's own writable folder (created on first access).
    """

    trial: TrialRecord
    run_dir: Path
    task_dir: Path
    profile: ToolchainProfile
    evaluator_name: str
    runner: ContainerRunner | None = None
    """Container runner; ``None`` means a real ``DockerRunner`` (tests inject a fake)."""
    judge_client: Any = None
    """Judge client for arch_judge; ``None`` means the real LiteLLM client."""
    experiment: str = ""
    sonar: Any = None
    """SonarQube server client; ``None`` means the real ``SonarServer`` (tests inject a fake)."""

    @property
    def trial_id(self) -> str:
        return self.trial.trial_id

    @property
    def workspace(self) -> Path:
        return self.run_dir / self.trial.paths.workspace

    @property
    def trajectory(self) -> Path:
        return self.run_dir / self.trial.paths.trajectory

    @property
    def logs(self) -> Path:
        return self.run_dir / self.trial.paths.logs

    @property
    def containers(self) -> ContainerRunner:
        return self.runner if self.runner is not None else DockerRunner()

    def scratch_dir(self) -> Path:
        """A scratch folder for this trial and evaluator inside the run folder."""
        path = self.run_dir / ".scratch" / self.trial.trial_id / self.evaluator_name
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def cache_mounts(self) -> list[Mount]:
        return [
            Mount(cache_volume(self.profile.name, i), target)
            for i, target in enumerate(self.profile.cache_dirs)
        ]

    def write_artifact(self, name: str, text: str) -> Path:
        path = self.artifacts_dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    @property
    def artifacts_dir(self) -> Path:
        from harnesstester.domain.layout import artifacts_dir

        path = artifacts_dir(self.run_dir, self.trial.trial_id, self.evaluator_name)
        path.mkdir(parents=True, exist_ok=True)
        return path


class Evaluator(ABC):
    """Base class of all evaluators. Register subclasses with ``@register``."""

    type: ClassVar[str]
    """Registry key used in experiment configs."""
    version: ClassVar[str]
    settings_model: ClassVar[builtins.type[BaseModel]] = NoSettings
    requires_workspace: ClassVar[bool] = True
    """When true, trials without an exported workspace get a skipped score instead."""

    def __init__(self, name: str | None = None) -> None:
        self.name = name or self.type

    @classmethod
    def profile_defaults(cls, profile: ToolchainProfile) -> dict[str, Any]:
        """Settings defaults taken from the toolchain profile; user settings override them."""
        return {}

    def preflight(self, settings: BaseModel) -> None:
        """Check external services before any agent runs; raise ``InfraError`` (exit 3)."""
        return None

    @abstractmethod
    def evaluate(self, ctx: TrialContext, settings: BaseModel) -> list[Score]:
        """Score one trial. Raise on failure; the pipeline turns it into an error score."""

    def score(self, ctx: TrialContext, metric: str, **fields: Any) -> Score:
        """Build a ``Score`` pre-filled with trial, evaluator name and version."""
        return Score(
            trial_id=ctx.trial_id,
            evaluator=self.name,
            evaluator_version=self.version,
            metric=metric,
            **fields,
        )

    def status_score(
        self, trial_id: str, status: ScoreStatus, message: str, metric: str = "evaluation"
    ) -> Score:
        """A score that records an error or a skip instead of a result."""
        return Score(
            trial_id=trial_id,
            evaluator=self.name,
            evaluator_version=self.version,
            metric=metric,
            status=status,
            message=message,
        )
