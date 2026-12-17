"""``command``: a user-defined scoring command (FR-EV-CMD-1).

The command gets the workspace path as its last argument and prints a JSON list of partial
scores (``metric`` plus ``value`` and/or ``label``, optional ``rationale``, ``evidence``,
``status``, ``message``) as the last line of its output. The tool fills in trial, evaluator and
version. With ``image`` it runs in a container with the workspace read-only at ``/workspace``;
without, it runs on the host and only *reads* the workspace (nothing from it is executed).
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Self

from pydantic import BaseModel, ConfigDict, Field, PositiveInt, ValidationError, model_validator

from harnesstester.config.paths import ExistingPath
from harnesstester.containers import ContainerSpec, Mount
from harnesstester.domain.records import Score
from harnesstester.evaluators.base import Evaluator, TrialContext
from harnesstester.evaluators.registry import register

WORKSPACE = "/workspace"
SCRIPT_DIR = "/script"
OWN_FIELDS = {"trial_id", "evaluator", "evaluator_version", "judge", "created_at"}


class CommandSettings(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    image: str | None = None
    """Image the command runs in; without one it runs on the host."""
    script: ExistingPath | None = None
    """Script to run (with python, or with ``command`` as the interpreter)."""
    command: list[str] = Field(default_factory=list)
    """The command, or the script's interpreter when ``script`` is set."""
    timeout_minutes: PositiveInt = 10

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.script is None and not self.command:
            raise ValueError("set 'script' or 'command'")
        return self


def parse_scores_output(output: str) -> list[dict[str, Any]]:
    """The JSON list printed by the command: the whole output or its last non-empty line."""
    text = output.strip()
    candidates = [text, *reversed([ln for ln in text.splitlines() if ln.strip()])]
    for candidate in candidates:
        try:
            data = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(data, list) and all(isinstance(d, dict) for d in data):
            return data
    raise ValueError("the command did not print a JSON list of scores as its last line")


@register
class CommandEvaluator(Evaluator):
    type = "command"
    version = "1.0.0"
    settings_model = CommandSettings

    def evaluate(self, ctx: TrialContext, settings: BaseModel) -> list[Score]:
        assert isinstance(settings, CommandSettings)
        output = (
            self._run_in_image(ctx, settings)
            if settings.image
            else self._run_on_host(ctx, settings)
        )
        ctx.write_artifact("output.log", output)
        scores: list[Score] = []
        for i, item in enumerate(parse_scores_output(output)):
            clashing = OWN_FIELDS & item.keys()
            if clashing:
                raise ValueError(f"score {i}: fields set by harnesstester: {sorted(clashing)}")
            try:
                scores.append(self.score(ctx, **item))
            except (ValidationError, TypeError) as exc:
                raise ValueError(f"score {i} is invalid: {exc}") from exc
        return scores

    def _argv(self, s: CommandSettings, script: str | None, workspace: str) -> list[str]:
        if script is None:
            return [*s.command, workspace]
        interpreter = s.command or (["python"] if s.image else [sys.executable])
        return [*interpreter, script, workspace]

    def _run_in_image(self, ctx: TrialContext, s: CommandSettings) -> str:
        assert s.image is not None
        mounts = [Mount(str(ctx.workspace.resolve()), WORKSPACE, read_only=True)]
        script = None
        if s.script is not None:
            script = f"{SCRIPT_DIR}/{s.script.name}"
            mounts.append(Mount(str(s.script.resolve()), script, read_only=True))
        result = ctx.containers.run(
            ContainerSpec(
                image=s.image,
                cmd=self._argv(s, script, WORKSPACE),
                mounts=mounts,
                timeout_s=s.timeout_minutes * 60,
            )
        )
        result.raise_for_docker()
        if result.timed_out:
            raise TimeoutError(f"command exceeded {s.timeout_minutes} minutes")
        if not result.ok:
            raise RuntimeError(
                f"command failed (exit code {result.exit_code}): {result.output[-500:]}"
            )
        return result.output

    def _run_on_host(self, ctx: TrialContext, s: CommandSettings) -> str:
        script = str(Path(s.script).resolve()) if s.script is not None else None
        try:
            proc = subprocess.run(
                self._argv(s, script, str(ctx.workspace.resolve())),
                capture_output=True,
                text=True,
                timeout=s.timeout_minutes * 60,
                check=False,
                cwd=ctx.ensure_artifacts_dir(),
            )
        except subprocess.TimeoutExpired as exc:
            raise TimeoutError(f"command exceeded {s.timeout_minutes} minutes") from exc
        if proc.returncode != 0:
            raise RuntimeError(
                f"command failed (exit code {proc.returncode}): {proc.stderr[-500:]}"
            )
        return proc.stdout
