"""``build_test``: build and run the agent's own tests outside its container (FR-EV-BUILD-1..4).

The workspace is copied to a scratch folder and the profile's ``test_cmd`` runs in the
profile's ``eval_image``. Coverage instrumentation comes from the command line (for java-maven:
the JaCoCo plugin goals), so the agent's build file needs no change.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, PositiveInt

from harnesstester.containers import ContainerSpec, Mount, copy_workspace
from harnesstester.domain.records import Score, ScoreStatus
from harnesstester.evaluators.base import Evaluator, TrialContext
from harnesstester.evaluators.registry import register
from harnesstester.parsers.coverage import parse_coverage
from harnesstester.parsers.junit import parse_junit
from harnesstester.parsers.xml import ReportParseError
from harnesstester.profiles.models import ToolchainProfile

WORKDIR = "/work"
METRICS_AFTER_BUILD = (
    "tests_run",
    "tests_failed",
    "tests_skipped",
    "test_pass_rate",
    "line_coverage",
    "branch_coverage",
)


class BuildTestSettings(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    image: str = Field(min_length=1)
    """Overrides the profile's eval_image."""
    command: list[str] = Field(min_length=1)
    """Overrides the profile's test_cmd."""
    junit_reports: str = Field(min_length=1)
    coverage_report: str = Field(min_length=1)
    """Overrides the profile's coverage.path."""
    coverage_format: Literal["jacoco", "cobertura"]
    timeout_minutes: PositiveInt = 20


@register
class BuildTestEvaluator(Evaluator):
    type = "build_test"
    version = "1.0.0"
    settings_model = BuildTestSettings

    @classmethod
    def profile_defaults(cls, profile: ToolchainProfile) -> dict[str, Any]:
        return {
            "image": profile.eval_image,
            "command": list(profile.test_cmd),
            "junit_reports": profile.junit_reports,
            "coverage_report": profile.coverage.path,
            "coverage_format": profile.coverage.format,
        }

    def evaluate(self, ctx: TrialContext, settings: BaseModel) -> list[Score]:
        assert isinstance(settings, BuildTestSettings)
        scratch = copy_workspace(ctx.workspace, ctx.scratch_dir)
        try:
            return self._evaluate(ctx, settings, scratch)
        finally:
            shutil.rmtree(scratch, ignore_errors=True)

    def _evaluate(self, ctx: TrialContext, s: BuildTestSettings, scratch: Path) -> list[Score]:
        result = ctx.containers.run(
            ContainerSpec(
                image=s.image,
                cmd=s.command,
                mounts=[Mount(str(scratch), WORKDIR), *ctx.cache_mounts()],
                workdir=WORKDIR,
                timeout_s=s.timeout_minutes * 60,
            )
        )
        ctx.write_artifact("build.log", result.output)
        result.raise_for_docker()
        junit_files = sorted(p for p in scratch.glob(s.junit_reports) if p.is_file())
        self._keep(ctx, scratch, junit_files, "junit")

        if result.timed_out:
            raise TimeoutError(f"build and tests exceeded {s.timeout_minutes} minutes")
        if not junit_files and not result.ok:
            message = f"build failed (exit code {result.exit_code}); see artifacts/build.log"
            return [
                self.score(
                    ctx,
                    "build_ok",
                    value=0.0,
                    rationale=message,
                    evidence=[f"artifacts/{self.name}/build.log"],
                ),
                *[self._skipped(ctx, m, "build failed") for m in METRICS_AFTER_BUILD],
            ]

        junit = parse_junit(junit_files)
        scores = [
            self.score(ctx, "build_ok", value=1.0),
            self.score(ctx, "tests_run", value=float(junit.run)),
            self.score(
                ctx, "tests_failed", value=float(junit.failed), evidence=junit.failed_cases[:50]
            ),
            self.score(ctx, "tests_skipped", value=float(junit.skipped)),
        ]
        rate = junit.pass_rate
        scores.append(
            self._skipped(ctx, "test_pass_rate", "no tests ran")
            if rate is None
            else self.score(ctx, "test_pass_rate", value=rate)
        )
        scores += self._coverage(ctx, s, scratch)
        return scores

    def _coverage(self, ctx: TrialContext, s: BuildTestSettings, scratch: Path) -> list[Score]:
        reports = sorted(p for p in scratch.glob(s.coverage_report) if p.is_file())
        self._keep(ctx, scratch, reports, "coverage")
        if not reports:
            note = "no coverage report produced (no tests or no instrumented code)"
            return [
                self.score(ctx, "line_coverage", value=0.0, rationale=note),
                self.score(ctx, "branch_coverage", value=0.0, rationale=note),
            ]
        try:
            cov = parse_coverage(reports[0], s.coverage_format)
        except ReportParseError as exc:
            return [
                self.status_score(ctx.trial_id, ScoreStatus.ERROR, str(exc), metric=m)
                for m in ("line_coverage", "branch_coverage")
            ]
        branch = (
            self.score(ctx, "branch_coverage", value=cov.branch_rate)
            if cov.branch_rate is not None
            else self._skipped(ctx, "branch_coverage", "report has no branch data")
        )
        return [self.score(ctx, "line_coverage", value=cov.line_rate), branch]

    def _skipped(self, ctx: TrialContext, metric: str, why: str) -> Score:
        return self.status_score(ctx.trial_id, ScoreStatus.SKIPPED, why, metric=metric)

    def _keep(self, ctx: TrialContext, scratch: Path, files: list[Path], sub: str) -> None:
        for path in files:
            dest = ctx.ensure_artifacts_dir() / sub / path.relative_to(scratch)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, dest)
