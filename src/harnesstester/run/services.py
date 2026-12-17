"""What the pipeline needs from outside: requests (the command's options) and services.

All values are frozen. The composition root (``harnesstester.compose``) builds ``Services``;
tests build them from fakes.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from types import MappingProxyType

from harnesstester.evaluators.base import EvaluatorServices
from harnesstester.storage.base import ResultSink


@dataclass(frozen=True)
class Services:
    evaluators: EvaluatorServices
    sinks: Sequence[ResultSink] = ()
    """Sinks besides the file store, e.g. MongoDB."""
    environ: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))
    """Environment (process + ``.env``) whose secret values are masked in the results tree."""


@dataclass(frozen=True)
class RunRequest:
    only: str | None = None
    """Run one agent spec only (``<harness>__<model-slug>``)."""
    concurrency: int | None = None
    """Trials at the same time; ``None`` takes the config's value."""
    evaluate: bool = True
    """Run the evaluators after the trials (``--no-eval`` turns it off)."""
    now: datetime | None = None
    """Start time for the run ID; ``None`` means the current time."""


@dataclass(frozen=True)
class EvaluationRequest:
    run_dir: Path
    config: Path | None = None
    """A newer experiment config to take the evaluators from."""
    only_evaluators: Sequence[str] | None = None
    only_trials: Sequence[str] | None = None
    force: bool = False
    """Replace existing scores instead of skipping their evaluator."""
    now: datetime | None = None
