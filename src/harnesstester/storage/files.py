"""File store on the results tree of spec section 3.4 (FR-STORE-1)."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from harnesstester.run import layout
from harnesstester.run.records import RunRecord, Score, TrialRecord
from harnesstester.storage.jsonio import read_model, read_models, write_model, write_models


class FileStore:
    """Reads and writes one run directory."""

    def __init__(self, run_dir: Path) -> None:
        self.run_dir = run_dir

    # -- writes ---------------------------------------------------------------------------
    def write_trial(self, record: TrialRecord) -> None:
        write_model(record, layout.trial_dir(self.run_dir, record.trial_id) / layout.TRIAL_RECORD)

    def write_scores(self, trial_id: str, evaluator: str, scores: Sequence[Score]) -> None:
        write_models(scores, layout.scores_file(self.run_dir, trial_id, evaluator))

    def write_run(self, record: RunRecord) -> None:
        write_model(record, self.run_dir / layout.RUN_RECORD)

    # -- reads ----------------------------------------------------------------------------
    def read_run(self) -> RunRecord:
        return read_model(RunRecord, self.run_dir / layout.RUN_RECORD)

    def list_trials(self) -> list[TrialRecord]:
        root = self.run_dir / layout.TRIALS_DIR
        if not root.is_dir():
            return []
        return [
            read_model(TrialRecord, p / layout.TRIAL_RECORD)
            for p in sorted(root.iterdir())
            if (p / layout.TRIAL_RECORD).is_file()
        ]

    def read_trial(self, trial_id: str) -> TrialRecord:
        path = layout.trial_dir(self.run_dir, trial_id) / layout.TRIAL_RECORD
        return read_model(TrialRecord, path)

    def has_scores(self, trial_id: str, evaluator: str) -> bool:
        return layout.scores_file(self.run_dir, trial_id, evaluator).is_file()

    def read_scores(self, trial_id: str) -> dict[str, list[Score]]:
        folder = layout.trial_dir(self.run_dir, trial_id) / layout.SCORES_DIR
        if not folder.is_dir():
            return {}
        return {p.stem: read_models(Score, p) for p in sorted(folder.glob("*.json"))}
