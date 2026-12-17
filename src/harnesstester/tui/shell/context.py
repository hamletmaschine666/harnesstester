"""Everything the performers need, built once by ``shell.main`` (or by a test)."""

from __future__ import annotations

from collections.abc import Callable, Collection
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from harnesstester.executors.base import Executor
from harnesstester.run.services import Services
from harnesstester.tui.shell.gather import Sources
from harnesstester.tui.shell.io import Io


@dataclass(frozen=True)
class Context:
    io: Io
    sources: Sources
    state_file: Path
    harnesses: Collection[str] | None
    """Harnesses the executor supports (validation rejects others)."""
    executor: Callable[[], Executor]
    services: Callable[[], Services]
    """Built when a run or an evaluation starts: MongoDB and SonarQube are only touched then."""
    clock: Callable[[], datetime]
