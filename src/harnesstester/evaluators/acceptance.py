"""``acceptance``: hidden black-box tests from the task's ``acceptance/`` folder (FR-EV-ACC-1/2).

1. Copy the workspace to a scratch folder and build it with the profile's ``build_cmd`` in the
   profile's ``eval_image`` (the same toolchain ``build_test`` uses).
2. Run ``run.toml``'s ``command`` in the acceptance image (``image``, or built from
   ``dockerfile``) with ``acceptance/`` mounted read-only at ``/acceptance`` and the profile's
   ``run_cmd`` in ``APP_CMD``. Read ``result_file`` (JUnit XML or ``{"passed", "total"}``).
"""

from __future__ import annotations

import hashlib
import json
import shlex
import shutil
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, PositiveInt

from harnesstester.containers import ContainerRunner, ContainerSpec, Mount, copy_workspace
from harnesstester.domain.records import Score, ScoreStatus
from harnesstester.evaluators.base import Evaluator, TrialContext
from harnesstester.evaluators.registry import register
from harnesstester.parsers.junit import parse_junit
from harnesstester.profiles.models import ToolchainProfile
from harnesstester.tasks.check import ACCEPTANCE_DIR, load_run_toml
from harnesstester.tasks.models import RunToml

WORKDIR = "/work"
ACCEPTANCE_MOUNT = "/acceptance"
METRICS = ("acceptance_passed", "acceptance_total", "acceptance_pass_rate")


class AcceptanceSettings(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    build_image: str = Field(min_length=1)
    """Defaults to the profile's eval_image."""
    build_cmd: list[str] = Field(min_length=1)
    run_cmd: list[str] = Field(min_length=1)
    timeout_minutes: PositiveInt = 20


@register
class AcceptanceEvaluator(Evaluator):
    type = "acceptance"
    version = "1.0.0"
    settings_model = AcceptanceSettings

    @classmethod
    def profile_defaults(cls, profile: ToolchainProfile) -> dict[str, Any]:
        return {
            "build_image": profile.eval_image,
            "build_cmd": list(profile.build_cmd),
            "run_cmd": list(profile.run_cmd),
        }

    def evaluate(self, ctx: TrialContext, settings: BaseModel) -> list[Score]:
        assert isinstance(settings, AcceptanceSettings)
        acceptance = ctx.task_dir / ACCEPTANCE_DIR
        if not acceptance.is_dir():
            return [
                self.status_score(
                    ctx.trial_id,
                    ScoreStatus.SKIPPED,
                    "task has no acceptance/ folder",
                    metric="acceptance_pass_rate",
                )
            ]
        spec = load_run_toml(ctx.task_dir)
        scratch = copy_workspace(ctx.workspace, ctx.scratch_dir)
        try:
            return self._evaluate(ctx, settings, spec, acceptance, scratch)
        finally:
            shutil.rmtree(scratch, ignore_errors=True)

    def _evaluate(
        self,
        ctx: TrialContext,
        s: AcceptanceSettings,
        spec: RunToml,
        acceptance: Path,
        scratch: Path,
    ) -> list[Score]:
        runner = ctx.containers
        timeout = s.timeout_minutes * 60
        work = Mount(str(scratch), WORKDIR)
        build = runner.run(
            ContainerSpec(
                image=s.build_image,
                cmd=s.build_cmd,
                mounts=[work, *ctx.cache_mounts()],
                workdir=WORKDIR,
                timeout_s=timeout,
            )
        )
        ctx.write_artifact("build.log", build.output)
        build.raise_for_docker()
        if not build.ok:
            return self._errors(ctx, f"build failed (exit code {build.exit_code}); see build.log")

        image = spec.image or self._acceptance_image(runner, acceptance, spec, ctx)
        result = runner.run(
            ContainerSpec(
                image=image,
                cmd=spec.command,
                mounts=[work, Mount(str(acceptance.resolve()), ACCEPTANCE_MOUNT, read_only=True)],
                workdir=WORKDIR,
                env={"APP_CMD": shlex.join(s.run_cmd)},
                timeout_s=timeout,
            )
        )
        ctx.write_artifact("acceptance.log", result.output)
        result.raise_for_docker()
        if result.timed_out:
            return self._errors(ctx, f"acceptance tests exceeded {s.timeout_minutes} minutes")

        out = scratch / spec.result_file
        if not out.is_file():
            return self._errors(ctx, f"result file {spec.result_file} was not written")
        shutil.copy2(out, ctx.ensure_artifacts_dir() / out.name)
        passed, total = self._read_result(out, spec)
        if total == 0:
            return self._errors(ctx, "acceptance suite reported 0 tests")
        return [
            self.score(ctx, "acceptance_passed", value=float(passed)),
            self.score(ctx, "acceptance_total", value=float(total)),
            self.score(
                ctx,
                "acceptance_pass_rate",
                value=passed / total,
                evidence=[f"artifacts/{self.name}/acceptance.log"],
            ),
        ]

    def _read_result(self, path: Path, spec: RunToml) -> tuple[int, int]:
        if spec.result_format == "junit":
            summary = parse_junit([path])
            return summary.run - summary.failed, summary.run
        data = json.loads(path.read_text(encoding="utf-8"))
        return int(data["passed"]), int(data["total"])

    def _acceptance_image(
        self, runner: ContainerRunner, acceptance: Path, spec: RunToml, ctx: TrialContext
    ) -> str:
        assert spec.dockerfile is not None
        tag = f"harnesstester-acceptance-{ctx.task_dir.name}:{_digest(acceptance)}"
        exists = runner.image_exists(tag)
        if not exists:
            built = runner.build(acceptance, spec.dockerfile, tag)
            ctx.write_artifact("image-build.log", built.output)
            if not built.ok:
                raise RuntimeError(f"building the acceptance image failed: {built.output[-500:]}")
        return tag

    def _errors(self, ctx: TrialContext, message: str) -> list[Score]:
        return [
            self.status_score(ctx.trial_id, ScoreStatus.ERROR, message, metric=m) for m in METRICS
        ]


def _digest(folder: Path) -> str:
    h = hashlib.sha256()
    for path in sorted(p for p in folder.rglob("*") if p.is_file()):
        h.update(str(path.relative_to(folder)).encode())
        h.update(path.read_bytes())
    return h.hexdigest()[:12]
