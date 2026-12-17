"""``Executor`` interface (FR-RUN-1, NFR-4).

A new executor is one class implementing ``run``. It must leave every trial's outputs in the
trial layout of spec section 3.4 (workspace/, trajectory.json, logs/) and return one
``TrialRecord`` per trial; the pipeline persists the records.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, ClassVar

from harnesstester.config.expand import TrialSpec
from harnesstester.config.models import ExperimentConfig
from harnesstester.domain.records import TrialRecord
from harnesstester.profiles.models import ToolchainProfile


@dataclass(frozen=True)
class RunContext:
    """Run-wide facts every trial shares."""

    run_id: str
    config: ExperimentConfig
    profile: ToolchainProfile
    concurrency: int

    @property
    def task_dir(self) -> Path:
        return self.config.task


class Executor(ABC):
    name: ClassVar[str]
    SUPPORTED_HARNESSES: ClassVar[frozenset[str] | None]
    """Harnesses this executor can run; ``None`` accepts any (validation uses it, FR-CFG-4)."""

    @abstractmethod
    def run(self, trials: Sequence[TrialSpec], run_dir: Path, ctx: RunContext) -> list[TrialRecord]:
        """Execute ``trials``; a failing trial yields a failure status, never an exception."""

    def version(self) -> str | None:
        """Version of the backend (e.g. Harbor), recorded in run.json."""
        return None

    def preflight(self) -> None:
        """Check the backend is usable; raise ``InfraError`` if not (exit code 3)."""
        return None

    def pinned_version(self, harness: str, args: Mapping[str, Any]) -> str | None:
        """Harness CLI version this executor requests for an agent spec (FR-RUN-10)."""
        return None
