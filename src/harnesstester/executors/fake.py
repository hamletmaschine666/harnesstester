"""``FakeExecutor``: writes synthetic trial outputs without Docker, Harbor or network."""

from __future__ import annotations

import json
import shutil
from collections.abc import Mapping, Sequence
from datetime import timedelta
from pathlib import Path
from typing import ClassVar

from harnesstester.config.expand import TrialSpec
from harnesstester.domain import layout
from harnesstester.domain.records import TrialPaths, TrialRecord, TrialStatus, utcnow
from harnesstester.executors.base import Executor, RunContext

FAKE_VERSION = "fake"


class FakeExecutor(Executor):
    """Every trial succeeds unless ``outcomes`` names another status for its trial ID.

    With ``sample_dir`` the trial layout (workspace/, trajectory.json, logs/) is copied from
    there; otherwise a tiny synthetic workspace is written. Failed trials get logs only.
    """

    name = "fake"
    SUPPORTED_HARNESSES: ClassVar[frozenset[str] | None] = None

    def __init__(
        self,
        outcomes: Mapping[str, TrialStatus] | None = None,
        sample_dir: Path | None = None,
    ) -> None:
        self.outcomes = dict(outcomes or {})
        self.sample_dir = sample_dir

    def version(self) -> str:
        return FAKE_VERSION

    def run(self, trials: Sequence[TrialSpec], run_dir: Path, ctx: RunContext) -> list[TrialRecord]:
        return [self._run_one(t, run_dir, ctx) for t in trials]

    def _run_one(self, trial: TrialSpec, run_dir: Path, ctx: RunContext) -> TrialRecord:
        started = utcnow()
        status = self.outcomes.get(trial.trial_id, TrialStatus.SUCCEEDED)
        tdir = layout.trial_dir(run_dir, trial.trial_id)
        logs = tdir / layout.LOGS_DIR
        logs.mkdir(parents=True, exist_ok=True)
        (logs / "agent.log").write_text(
            f"fake agent {trial.agent.harness} / {trial.agent.model}, status {status}\n",
            encoding="utf-8",
        )
        if not status.failed:
            self._write_outputs(trial, tdir)
        finished = started + timedelta(seconds=1)
        rel = layout.trial_rel(trial.trial_id)
        return TrialRecord(
            trial_id=trial.trial_id,
            run_id=ctx.run_id,
            experiment=ctx.config.name,
            profile=ctx.profile.name,
            agent=trial.agent,
            repeat=trial.repeat,
            status=status,
            started_at=started,
            finished_at=finished,
            duration_s=(finished - started).total_seconds(),
            harbor_version=FAKE_VERSION,
            harness_version=None,
            reward={"reward": 0.0 if status.failed else 1.0},
            tokens_in=1000,
            tokens_out=500,
            cost_usd=0.01,
            paths=TrialPaths(
                workspace=rel / layout.WORKSPACE_DIR,
                trajectory=rel / layout.TRAJECTORY_FILE,
                logs=rel / layout.LOGS_DIR,
            ),
            message=None if not status.failed else f"fake {status}",
        )

    def _write_outputs(self, trial: TrialSpec, tdir: Path) -> None:
        if self.sample_dir is not None:
            for name in (layout.WORKSPACE_DIR, layout.LOGS_DIR):
                src = self.sample_dir / name
                if src.is_dir():
                    shutil.copytree(src, tdir / name, dirs_exist_ok=True)
            traj = self.sample_dir / layout.TRAJECTORY_FILE
            if traj.is_file():
                shutil.copy2(traj, tdir / layout.TRAJECTORY_FILE)
            return
        ws = tdir / layout.WORKSPACE_DIR
        (ws / "src").mkdir(parents=True, exist_ok=True)
        (ws / "README.md").write_text("# Fake workspace\n", encoding="utf-8")
        (ws / "src" / "main.txt").write_text(f"written by {trial.trial_id}\n", encoding="utf-8")
        trajectory = {
            "schema_version": "fake",
            "agent": {"name": trial.agent.harness, "model_name": trial.agent.model},
            "steps": [{"step_id": 1, "source": "agent", "message": "fake step"}],
            "final_metrics": {"total_prompt_tokens": 1000, "total_completion_tokens": 500},
        }
        (tdir / layout.TRAJECTORY_FILE).write_text(
            json.dumps(trajectory, indent=2) + "\n", encoding="utf-8"
        )
