"""``HarborExecutor``: runs trials through Harbor (FR-RUN-1/2/3/4/6/10).

Choice (FR-RUN-2): Harbor is driven through its **CLI** (``harbor run -c job.yaml -y``) in a
subprocess, one Harbor job per trial. The CLI is Harbor's stable interface, keeps Harbor's
asyncio runtime out of this process, and the subprocess environment controls exactly which
secrets Harbor sees: API keys travel only through that environment, never through the job file
or the command line (FR-RUN-8). Telemetry is switched off (``HARBOR_TELEMETRY=0``).
"""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, ClassVar, Protocol

from harnesstester.config.expand import TrialSpec
from harnesstester.config.yaml_io import write_yaml
from harnesstester.domain import layout
from harnesstester.domain.records import TrialPaths, TrialRecord, TrialStatus, utcnow
from harnesstester.errors import InfraError
from harnesstester.executors.base import Executor, RunContext
from harnesstester.executors.harbor_defaults import HARNESS_VERSIONS, SUPPORTED_HARNESSES
from harnesstester.secrets_env import mask_tree, secret_values

log = logging.getLogger("harnesstester.executors.harbor")

HARBOR_RESULT = "result.json"
PASSTHROUGH_ENV = (
    "PATH",
    "HOME",
    "USER",
    "LANG",
    "LC_ALL",
    "TMPDIR",
    "TZ",
    "DOCKER_HOST",
    "DOCKER_CONFIG",
    "DOCKER_CONTEXT",
    "DOCKER_CERT_PATH",
    "DOCKER_TLS_VERIFY",
    "XDG_RUNTIME_DIR",
    "XDG_CONFIG_HOME",
    "XDG_CACHE_HOME",
    "HTTPS_PROXY",
    "https_proxy",
    "NO_PROXY",
    "no_proxy",
    "SSL_CERT_FILE",
    "SSL_CERT_DIR",
    "REQUESTS_CA_BUNDLE",
)
"""Non-secret variables Harbor itself needs (Docker access, proxies, CA bundles)."""

INFRA_EXCEPTIONS = ("EnvironmentStartTimeoutError", "SandboxBuildFailedError", "HealthcheckError")
VERIFIER_EXCEPTIONS = (
    "VerifierTimeoutError",
    "RewardFileNotFoundError",
    "RewardFileEmptyError",
    "VerifierOutputParseError",
    "AddTestsDirError",
    "DownloadVerifierDirError",
)


@dataclass(frozen=True)
class ProcessResult:
    returncode: int
    timed_out: bool = False


class HarborProcess(Protocol):
    def __call__(
        self, cmd: Sequence[str], env: Mapping[str, str], log_path: Path, timeout_s: float | None
    ) -> ProcessResult: ...


def run_subprocess(
    cmd: Sequence[str], env: Mapping[str, str], log_path: Path, timeout_s: float | None
) -> ProcessResult:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("w", encoding="utf-8") as fh:
        try:
            proc = subprocess.run(
                list(cmd),
                env=dict(env),
                stdout=fh,
                stderr=subprocess.STDOUT,
                timeout=timeout_s,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return ProcessResult(returncode=-1, timed_out=True)
    return ProcessResult(returncode=proc.returncode)


def default_harbor_cmd() -> list[str]:
    """The ``harbor`` script next to this interpreter (the pinned version), else from PATH."""
    candidate = Path(sys.executable).parent / "harbor"
    if candidate.is_file():
        return [str(candidate)]
    found = shutil.which("harbor")
    return [found] if found else ["harbor"]


EXCEPTION_STATUS: tuple[tuple[Callable[[str], bool], TrialStatus], ...] = (
    (lambda t: t == "AgentTimeoutError", TrialStatus.TIMEOUT),
    (lambda t: t in VERIFIER_EXCEPTIONS, TrialStatus.VERIFIER_FAILED),
    (
        lambda t: t in INFRA_EXCEPTIONS or "Docker" in t or "Environment" in t,
        TrialStatus.INFRA_ERROR,
    ),
)
"""Harbor exception type -> trial status, first match wins; anything else is an agent failure."""


def exception_outcome(exc: Mapping[str, Any]) -> tuple[TrialStatus, str]:
    etype = str(exc.get("exception_type", ""))
    message = f"{etype}: {exc.get('exception_message', '')}".strip()
    status = next((s for match, s in EXCEPTION_STATUS if match(etype)), TrialStatus.AGENT_FAILED)
    return status, message


def _has_files(folder: Path) -> bool:
    return folder.is_dir() and any(folder.iterdir())


def classify(result: Mapping[str, Any] | None, workspace: Path) -> tuple[TrialStatus, str | None]:
    """Map Harbor's trial result to a ``TrialStatus`` (FR-RUN-6) plus a message."""
    if result is None:
        return TrialStatus.INFRA_ERROR, "Harbor produced no trial result"
    exc = result.get("exception_info") or None
    if exc:
        return exception_outcome(exc)
    rewards = (result.get("verifier_result") or {}).get("rewards") or {}
    if float(rewards.get("reward", 0.0)) < 1.0:
        return TrialStatus.VERIFIER_FAILED, "verifier reported reward < 1 (workspace export failed)"
    if not _has_files(workspace):
        return TrialStatus.VERIFIER_FAILED, "exported workspace is missing or empty"
    return TrialStatus.SUCCEEDED, None


def _parse_dt(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


class HarborExecutor(Executor):
    name = "harbor"
    SUPPORTED_HARNESSES: ClassVar[frozenset[str] | None] = SUPPORTED_HARNESSES

    def __init__(
        self,
        *,
        harbor_cmd: Sequence[str] | None = None,
        process: HarborProcess = run_subprocess,
        environ: Mapping[str, str],
        versions: Mapping[str, str | None] = HARNESS_VERSIONS,
        trial_timeout_s: float | None = None,
    ) -> None:
        self.harbor_cmd = list(harbor_cmd) if harbor_cmd is not None else default_harbor_cmd()
        self.process = process
        self.environ = dict(environ)
        self.versions = dict(versions)
        self.trial_timeout_s = trial_timeout_s
        self._version: str | None = None

    # -- Executor API -------------------------------------------------------------------------
    def version(self) -> str | None:
        if self._version is None:
            try:
                out = subprocess.run(
                    [*self.harbor_cmd, "--version"],
                    capture_output=True,
                    text=True,
                    timeout=60,
                    check=True,
                    env=self._base_env(),
                )
            except (OSError, subprocess.SubprocessError):
                return None
            self._version = out.stdout.strip().splitlines()[-1] if out.stdout.strip() else None
        return self._version

    def preflight(self) -> None:
        try:
            subprocess.run(
                ["docker", "info"],
                capture_output=True,
                timeout=60,
                check=True,
                env=self._base_env(),
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise InfraError(f"Docker is not available: {exc}") from exc
        if self.version() is None:
            raise InfraError(
                f"Harbor is not available: {' '.join(self.harbor_cmd)} --version failed"
            )

    def pinned_version(self, harness: str, args: Mapping[str, Any]) -> str | None:
        override = args.get("version")
        return str(override) if override is not None else self.versions.get(harness)

    def run(self, trials: Sequence[TrialSpec], run_dir: Path, ctx: RunContext) -> list[TrialRecord]:
        workers = max(1, min(ctx.concurrency, len(trials) or 1))
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="trial") as pool:
            return list(pool.map(lambda t: self._run_one(t, run_dir, ctx), trials))

    # -- one trial -----------------------------------------------------------------------------
    def job_config(self, trial: TrialSpec, run_dir: Path, ctx: RunContext) -> dict[str, Any]:
        """Harbor JobConfig for one trial. Holds no secret values, only names."""
        agent: dict[str, Any] = {"name": trial.agent.harness}
        if trial.agent.harness != "oracle":
            agent["model_name"] = trial.agent.model
        kwargs = dict(trial.agent.args)
        pin = self.pinned_version(trial.agent.harness, trial.agent.args)
        if pin is not None and trial.agent.harness != "oracle":
            kwargs["version"] = pin
        if kwargs:
            agent["kwargs"] = kwargs
        if ctx.config.timeout_minutes is not None:
            agent["override_timeout_sec"] = float(ctx.config.timeout_minutes * 60)
        return {
            "job_name": trial.trial_id,
            "jobs_dir": str(run_dir / layout.HARBOR_DIR),
            "n_samples": 1,
            "n_concurrent_trials": 1,
            "quiet": True,
            "agents": [agent],
            "tasks": [{"path": str(ctx.task_dir)}],
        }

    def child_env(self, trial: TrialSpec) -> tuple[dict[str, str], list[str]]:
        """Environment for the Harbor process and the names of missing variables."""
        env = self._base_env()
        missing: list[str] = []
        for name in trial.agent.env:
            value = self.environ.get(name)
            if value is None or value == "":
                missing.append(name)
            else:
                env[name] = value
        return env, missing

    def _base_env(self) -> dict[str, str]:
        env = {k: v for k in PASSTHROUGH_ENV if (v := self.environ.get(k)) is not None}
        env["HARBOR_TELEMETRY"] = "0"
        return env

    def _run_one(self, trial: TrialSpec, run_dir: Path, ctx: RunContext) -> TrialRecord:
        started = utcnow()
        tdir = layout.trial_dir(run_dir, trial.trial_id)
        logs = tdir / layout.LOGS_DIR
        logs.mkdir(parents=True, exist_ok=True)
        rel = layout.trial_rel(trial.trial_id)
        paths = TrialPaths(
            workspace=rel / layout.WORKSPACE_DIR,
            trajectory=rel / layout.TRAJECTORY_FILE,
            logs=rel / layout.LOGS_DIR,
        )
        harbor_version = self.version() or "unknown"

        def record(
            status: TrialStatus, message: str | None, paths: TrialPaths = paths
        ) -> TrialRecord:
            return TrialRecord(
                trial_id=trial.trial_id,
                run_id=ctx.run_id,
                experiment=ctx.config.name,
                profile=ctx.profile.name,
                agent=trial.agent,
                repeat=trial.repeat,
                status=status,
                started_at=started,
                finished_at=utcnow(),
                harbor_version=harbor_version,
                paths=paths,
                message=message,
            )

        env, missing = self.child_env(trial)
        if missing:
            msg = f"environment variable(s) not set: {', '.join(missing)}"
            log.error("trial %s: %s", trial.trial_id, msg)
            return record(TrialStatus.INFRA_ERROR, msg)

        harbor_root = run_dir / layout.HARBOR_DIR
        job_file = harbor_root / f"{trial.trial_id}.job.yaml"
        write_yaml(self.job_config(trial, run_dir, ctx), job_file)
        log.info("trial %s: starting Harbor", trial.trial_id)
        outcome = self.process(
            [*self.harbor_cmd, "run", "-c", str(job_file), "-y"],
            env,
            logs / "harbor.log",
            self.trial_timeout_s,
        )

        job_dir = harbor_root / trial.trial_id
        harbor_trial = _find_trial_dir(job_dir)
        result: dict[str, Any] | None = None
        if harbor_trial is not None:
            paths = paths.model_copy(update={"harbor_trial_dir": harbor_trial.relative_to(run_dir)})
            result = _read_json(harbor_trial / HARBOR_RESULT)
            normalise(harbor_trial, tdir)
            if (job_dir / "job.log").is_file():
                shutil.copy2(job_dir / "job.log", logs / "job.log")

        secrets = secret_values(trial.agent.env, self.environ)
        mask_tree(tdir, secrets)
        mask_tree(job_dir, secrets)

        status, message = classify(result, tdir / layout.WORKSPACE_DIR)
        if result is None and outcome.timed_out:
            status, message = TrialStatus.TIMEOUT, "Harbor process timed out"
        elif result is None:
            message = f"Harbor exited with code {outcome.returncode} without a trial result"
        rec = record(status, message, paths)
        if result is not None:
            rec = rec.model_copy(update=result_fields(rec, result))
        log.info("trial %s: %s%s", trial.trial_id, status, f" ({message})" if message else "")
        return rec


def _find_trial_dir(job_dir: Path) -> Path | None:
    if not job_dir.is_dir():
        return None
    candidates = sorted(
        p for p in job_dir.iterdir() if p.is_dir() and (p / HARBOR_RESULT).is_file()
    )
    if not candidates:
        candidates = sorted(p for p in job_dir.iterdir() if p.is_dir())
    return candidates[0] if candidates else None


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def normalise(harbor_trial: Path, trial_dir: Path) -> None:
    """Copy Harbor's trial output into the tool's layout (FR-RUN-3); Harbor's copy stays."""
    exported = harbor_trial / "verifier" / layout.WORKSPACE_DIR
    if exported.is_dir():
        shutil.copytree(
            exported, trial_dir / layout.WORKSPACE_DIR, symlinks=True, dirs_exist_ok=True
        )
    trajectory = harbor_trial / "agent" / layout.TRAJECTORY_FILE
    if trajectory.is_file():
        shutil.copy2(trajectory, trial_dir / layout.TRAJECTORY_FILE)
    logs = trial_dir / layout.LOGS_DIR
    if (harbor_trial / "agent").is_dir():
        shutil.copytree(harbor_trial / "agent", logs / "agent", symlinks=True, dirs_exist_ok=True)
    if (harbor_trial / "verifier").is_dir():
        shutil.copytree(
            harbor_trial / "verifier",
            logs / "verifier",
            symlinks=True,
            dirs_exist_ok=True,
            ignore=shutil.ignore_patterns(layout.WORKSPACE_DIR),
        )
    if (harbor_trial / "trial.log").is_file():
        shutil.copy2(harbor_trial / "trial.log", logs / "trial.log")


def result_fields(record: TrialRecord, result: Mapping[str, Any]) -> dict[str, Any]:
    """Fields of a ``TrialRecord`` that Harbor's trial result fills in (pure)."""
    started = _parse_dt(result.get("started_at")) or record.started_at
    finished = _parse_dt(result.get("finished_at")) or record.finished_at
    agent_info = result.get("agent_info") or {}
    rewards = (result.get("verifier_result") or {}).get("rewards") or {}
    agent_result = result.get("agent_result") or {}
    return {
        "started_at": started,
        "finished_at": finished,
        "duration_s": (finished - started).total_seconds()
        if started and finished
        else record.duration_s,
        "harness_version": str(agent_info["version"])
        if agent_info.get("version")
        else record.harness_version,
        "reward": {str(k): float(v) for k, v in rewards.items() if isinstance(v, int | float)},
        "tokens_in": agent_result.get("n_input_tokens"),
        "tokens_out": agent_result.get("n_output_tokens"),
        "cost_usd": agent_result.get("cost_usd"),
    }


__all__ = ["HarborExecutor", "ProcessResult", "classify", "normalise", "result_fields"]
