"""Path conventions of the results tree (spec section 3.4), in one place."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

RUN_ID_FORMAT = "%Y-%m-%dT%H-%M-%SZ"

RESOLVED_CONFIG = "experiment.resolved.yaml"
RESOLVED_PROFILE = "profile.resolved.yaml"
RUN_RECORD = "run.json"
RUN_LOG = "run.log"
HARBOR_DIR = "harbor"
TRIALS_DIR = "trials"
TRIAL_RECORD = "trial.json"
WORKSPACE_DIR = "workspace"
TRAJECTORY_FILE = "trajectory.json"
LOGS_DIR = "logs"
SCORES_DIR = "scores"
ARTIFACTS_DIR = "artifacts"
REPORT_FILE = "report.md"


def new_run_id(now: datetime | None = None) -> str:
    return (now or datetime.now(UTC)).astimezone(UTC).strftime(RUN_ID_FORMAT)


def experiment_dir(results_dir: Path, experiment: str) -> Path:
    return results_dir / experiment


def create_run_dir(results_dir: Path, experiment: str, run_id: str) -> tuple[Path, str]:
    """Create ``results/<experiment>/<run-id>``; on a clash append ``-2``, ``-3``, ..."""
    base = experiment_dir(results_dir, experiment)
    base.mkdir(parents=True, exist_ok=True)
    candidate, n = run_id, 1
    while True:
        path = base / candidate
        try:
            path.mkdir()
        except FileExistsError:
            n += 1
            candidate = f"{run_id}-{n}"
            continue
        return path, candidate


def trial_dir(run_dir: Path, trial_id: str) -> Path:
    return run_dir / TRIALS_DIR / trial_id


def trial_rel(trial_id: str) -> Path:
    return Path(TRIALS_DIR) / trial_id


def scores_file(run_dir: Path, trial_id: str, evaluator: str) -> Path:
    return trial_dir(run_dir, trial_id) / SCORES_DIR / f"{evaluator}.json"


def artifacts_dir(run_dir: Path, trial_id: str, evaluator: str) -> Path:
    return trial_dir(run_dir, trial_id) / ARTIFACTS_DIR / evaluator
