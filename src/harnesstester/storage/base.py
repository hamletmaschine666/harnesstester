"""Storage interfaces (FR-STORE-3).

``ResultSink`` receives documents as trials and evaluators finish (FileStore now, MongoDB in M1).
``ResultStore`` additionally reads them back; only the file store is a source of truth.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from harnesstester.domain.records import RunRecord, Score, TrialRecord


class ResultSink(Protocol):
    def write_trial(self, record: TrialRecord) -> None: ...

    def write_scores(self, trial: TrialRecord, evaluator: str, scores: Sequence[Score]) -> None:
        """Replace ``evaluator``'s scores for ``trial`` (idempotent)."""

    def write_run(self, record: RunRecord) -> None: ...


class ResultStore(ResultSink, Protocol):
    def read_run(self) -> RunRecord: ...

    def list_trials(self) -> list[TrialRecord]: ...

    def read_trial(self, trial_id: str) -> TrialRecord: ...

    def has_scores(self, trial_id: str, evaluator: str) -> bool: ...

    def read_scores(self, trial_id: str) -> dict[str, list[Score]]: ...
