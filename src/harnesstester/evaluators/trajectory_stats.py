"""``trajectory_stats``: effort figures from the ATIF trajectory (FR-EV-STATS-1).

Reads the JSON leniently, so ATIF schema versions that add fields keep working. Tokens and cost
fall back to the trial record (Harbor's ``agent_result``); wall time comes from the trial record.
Figures that cannot be determined become skipped scores, not errors.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from harnesstester.domain.records import Score, ScoreStatus, TrialRecord
from harnesstester.evaluators.base import Evaluator, NoSettings, TrialContext
from harnesstester.evaluators.registry import register


def _walk(traj: dict[str, Any]) -> list[dict[str, Any]]:
    """The trajectory plus its embedded sub-agent trajectories."""
    out = [traj]
    for sub in traj.get("subagent_trajectories") or []:
        if isinstance(sub, dict):
            out += _walk(sub)
    return out


def trajectory_figures(traj: dict[str, Any]) -> dict[str, float | None]:
    trajs = _walk(traj)
    steps = [s for t in trajs for s in t.get("steps") or [] if isinstance(s, dict)]
    agent_steps = [s for s in steps if s.get("source") == "agent"]
    tool_calls = sum(len(s.get("tool_calls") or []) for s in steps)

    def total(final_key: str, step_key: str) -> float | None:
        finals = [(t.get("final_metrics") or {}).get(final_key) for t in trajs]
        if any(v is not None for v in finals):
            return float(sum(v for v in finals if v is not None))
        per_step = [(s.get("metrics") or {}).get(step_key) for s in steps]
        if any(v is not None for v in per_step):
            return float(sum(v for v in per_step if v is not None))
        return None

    final_steps = (traj.get("final_metrics") or {}).get("total_steps")
    return {
        "steps": float(final_steps if final_steps is not None else len(steps)),
        "agent_steps": float(len(agent_steps)),
        "tool_calls": float(tool_calls),
        "prompt_tokens": total("total_prompt_tokens", "prompt_tokens"),
        "completion_tokens": total("total_completion_tokens", "completion_tokens"),
        "cached_tokens": total("total_cached_tokens", "cached_tokens"),
        "cost_usd": total("total_cost_usd", "cost_usd"),
    }


FIGURES = (
    "steps",
    "agent_steps",
    "tool_calls",
    "prompt_tokens",
    "completion_tokens",
    "cached_tokens",
    "cost_usd",
)
STEP_FIGURES = frozenset({"steps", "agent_steps", "tool_calls"})
NO_TRAJECTORY = "no trajectory.json for this trial"


def read_trajectory(path: Path) -> dict[str, Any] | None:
    """The trajectory JSON object; ``None`` when the file is missing, ``ValueError`` if bad."""
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ValueError(f"trajectory.json is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("trajectory.json is not a JSON object")
    return data


def wall_time(trial: TrialRecord) -> float | None:
    if trial.duration_s is not None:
        return trial.duration_s
    if trial.started_at and trial.finished_at:
        return (trial.finished_at - trial.started_at).total_seconds()
    return None


def trial_figures(traj: dict[str, Any] | None, trial: TrialRecord) -> dict[str, float | None]:
    """Figures from the trajectory, with tokens and cost falling back to the trial record."""
    figures = trajectory_figures(traj) if traj is not None else dict.fromkeys(FIGURES)
    fallbacks = {
        "prompt_tokens": trial.tokens_in,
        "completion_tokens": trial.tokens_out,
        "cost_usd": trial.cost_usd,
    }
    for key, value in fallbacks.items():
        if figures[key] is None and value is not None:
            figures[key] = float(value)
    return {**figures, "wall_time_s": wall_time(trial)}


@register
class TrajectoryStatsEvaluator(Evaluator):
    type = "trajectory_stats"
    version = "1.0.0"
    settings_model = NoSettings
    requires_workspace = False

    def evaluate(self, ctx: TrialContext, settings: BaseModel) -> list[Score]:
        figures = trial_figures(read_trajectory(ctx.trajectory), ctx.trial)
        return [self._figure_score(ctx, metric, value) for metric, value in figures.items()]

    def _figure_score(self, ctx: TrialContext, metric: str, value: float | None) -> Score:
        if value is not None:
            return self.score(ctx, metric, value=value)
        note = NO_TRAJECTORY if metric in STEP_FIGURES else "not reported"
        return self.status_score(ctx.trial_id, ScoreStatus.SKIPPED, note, metric=metric)
