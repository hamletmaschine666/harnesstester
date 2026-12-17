"""``sonarqube``: static analysis through a local SonarQube server (FR-EV-SONAR-1..3).

Optionally compiles a scratch copy of the workspace (Java needs class files), runs the
``sonar-scanner-cli`` container against it, waits for the server's compute-engine task and
turns the measures into scores. The server is started through Docker Compose if needed.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any, Self

from pydantic import BaseModel, ConfigDict, Field, PositiveInt, model_validator

from harnesstester.containers import ContainerOptions, Mount, copy_workspace
from harnesstester.domain.records import Score, ScoreStatus
from harnesstester.evaluators.base import Evaluator, TrialContext
from harnesstester.evaluators.registry import register
from harnesstester.judges.prompt_builder import HARNESS_FILES
from harnesstester.profiles.models import ToolchainProfile

SCANNER_IMAGE = "sonarsource/sonar-scanner-cli:12.1"
SRC = "/usr/src"
METRICS = [
    "bugs",
    "vulnerabilities",
    "code_smells",
    "duplicated_lines_density",
    "cognitive_complexity",
    "ncloc",
    "sqale_rating",
]
RATING_LABELS = {1: "A", 2: "B", 3: "C", 4: "D", 5: "E"}
_KEY_CHARS = re.compile(r"[^A-Za-z0-9_.:-]+")


class SonarqubeSettings(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    needs_build: bool = False
    build_cmd: list[str] = Field(default_factory=list)
    properties: dict[str, str] = Field(default_factory=dict)
    """Scanner properties; added to (and overriding) the defaults."""
    image: str = ""
    """Image for the build step; defaults to the profile's eval_image."""
    scanner_image: str = SCANNER_IMAGE
    timeout_minutes: PositiveInt = 20

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.needs_build and not self.build_cmd:
            raise ValueError("build_cmd is required when needs_build is true")
        return self


def project_key(experiment: str, run_id: str, trial_id: str) -> str:
    key = _KEY_CHARS.sub("_", f"{experiment}__{run_id}__{trial_id}")
    return key[:400]


def default_properties(profile: ToolchainProfile) -> dict[str, str]:
    exclusions = [*HARNESS_FILES, *profile.judge_exclude]
    return {"sonar.sources": ".", "sonar.exclusions": ",".join(exclusions)}


@register
class SonarqubeEvaluator(Evaluator):
    type = "sonarqube"
    version = "1.0.0"
    settings_model = SonarqubeSettings

    @classmethod
    def profile_defaults(cls, profile: ToolchainProfile) -> dict[str, Any]:
        return {
            "needs_build": profile.sonar.needs_build,
            "build_cmd": list(profile.sonar.build_cmd),
            "properties": dict(profile.sonar.properties),
            "image": profile.eval_image,
        }

    def preflight(self, settings: BaseModel) -> None:
        server = _real_server()
        server.ensure_up()
        server.token()

    def evaluate(self, ctx: TrialContext, settings: BaseModel) -> list[Score]:
        assert isinstance(settings, SonarqubeSettings)
        scratch = copy_workspace(ctx.workspace, ctx.scratch_dir())
        try:
            return self._evaluate(ctx, settings, scratch)
        finally:
            shutil.rmtree(scratch, ignore_errors=True)

    def _evaluate(self, ctx: TrialContext, s: SonarqubeSettings, scratch: Path) -> list[Score]:
        if s.needs_build:
            build = ctx.containers.run(
                s.image,
                s.build_cmd,
                mounts=[Mount(str(scratch), SRC), *ctx.cache_mounts()],
                workdir=SRC,
                timeout_s=s.timeout_minutes * 60,
            )
            ctx.write_artifact("build.log", build.output)
            build.raise_for_docker()
            if not build.ok:
                why = "timed out" if build.timed_out else f"exit code {build.exit_code}"
                return self._errors(ctx, f"build failed ({why}); see artifacts/build.log")
        _open_permissions(scratch)  # the scanner image runs as a non-root user

        server = ctx.sonar if ctx.sonar is not None else _real_server()
        server.ensure_up()
        token = server.token()
        key = project_key(ctx.experiment or ctx.trial.experiment, ctx.trial.run_id, ctx.trial_id)
        network, url = server.scanner_endpoint(ContainerOptions.from_environ().network)
        props = {
            **default_properties(ctx.profile),
            **s.properties,
            "sonar.projectKey": key,
            "sonar.projectName": ctx.trial_id,
            "sonar.scanner.metadataFilePath": f"{SRC}/.scannerwork/report-task.txt",
        }
        scan = ctx.containers.run(
            s.scanner_image,
            ["sonar-scanner", *(f"-D{k}={v}" for k, v in props.items())],
            mounts=[Mount(str(scratch), SRC)],
            workdir=SRC,
            env={"SONAR_HOST_URL": url, "SONAR_TOKEN": token},
            timeout_s=s.timeout_minutes * 60,
            network=network,
        )
        ctx.write_artifact("scanner.log", scan.output.replace(token, "***"))
        scan.raise_for_docker()
        if not scan.ok:
            raise RuntimeError(
                f"sonar-scanner failed (exit code {scan.exit_code}); see scanner.log"
            )

        report = _read_report(scratch / ".scannerwork" / "report-task.txt")
        task = server.wait_for_task(report["ceTaskId"], timeout_s=s.timeout_minutes * 60)
        ctx.write_artifact("ce_task.json", json.dumps(task, indent=2) + "\n")
        if task.get("status") != "SUCCESS":
            raise RuntimeError(
                f"SonarQube analysis {task.get('status')}: {task.get('errorMessage', '')}"
            )
        measures = server.measures(key, METRICS)
        ctx.write_artifact("measures.json", json.dumps(measures, indent=2) + "\n")
        return self._scores(ctx, measures, f"{url}/dashboard?id={key}")

    def _scores(self, ctx: TrialContext, body: dict[str, Any], link: str) -> list[Score]:
        found = {
            m["metric"]: m.get("value")
            for m in body.get("component", {}).get("measures", [])
            if "metric" in m
        }
        scores: list[Score] = []
        for metric in METRICS:
            raw = found.get(metric)
            if raw is None:
                scores.append(
                    self.status_score(
                        ctx.trial_id,
                        ScoreStatus.SKIPPED,
                        "not reported by SonarQube",
                        metric=metric,
                    )
                )
                continue
            value = float(raw)
            label = RATING_LABELS.get(round(value)) if metric == "sqale_rating" else None
            scores.append(self.score(ctx, metric, value=value, label=label, evidence=[link]))
        return scores

    def _errors(self, ctx: TrialContext, message: str) -> list[Score]:
        return [
            self.status_score(ctx.trial_id, ScoreStatus.ERROR, message, metric=m) for m in METRICS
        ]


def _open_permissions(root: Path) -> None:
    for path in [root, *root.rglob("*")]:
        if path.is_symlink():
            continue
        path.chmod(0o777 if path.is_dir() else 0o666)


def _read_report(path: Path) -> dict[str, str]:
    if not path.is_file():
        raise RuntimeError("the scanner wrote no report-task.txt")
    out: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.partition("=")
        if sep:
            out[key.strip()] = value.strip()
    if "ceTaskId" not in out:
        raise RuntimeError("report-task.txt has no ceTaskId")
    return out


def _real_server() -> Any:
    from harnesstester.infra.sonar import SonarServer
    from harnesstester.secrets_env import merged_environ

    return SonarServer(merged_environ())
