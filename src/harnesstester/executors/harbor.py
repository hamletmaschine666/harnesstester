"""``HarborExecutor`` — runs trials through Harbor. Implementation arrives in M1.

The harness names below are Harbor's built-in agent names the tool supports. They MUST be
re-verified against ``harbor run --help`` of the pinned Harbor version in M1 (spec 2.5).
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import ClassVar

from harnesstester.config.expand import TrialSpec
from harnesstester.executors.base import Executor, RunContext
from harnesstester.run.records import TrialRecord


class HarborExecutor(Executor):
    name = "harbor"
    SUPPORTED_HARNESSES: ClassVar[frozenset[str] | None] = frozenset(
        {"opencode", "goose", "openhands", "oracle"}
    )

    def run(self, trials: Sequence[TrialSpec], run_dir: Path, ctx: RunContext) -> list[TrialRecord]:
        raise NotImplementedError("HarborExecutor is not implemented yet (milestone M1)")
