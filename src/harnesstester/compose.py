"""Composition root (ADR 0001 R2): the one place that reads the host and picks concrete classes.

``HostEnvironment.capture()`` reads ``os.environ``, ``.env``, the current folder, the home
folder and the user ID once. Everything below receives these values as arguments, so library
code never looks at the process environment itself.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from types import MappingProxyType

from harnesstester.containers import ContainerOptions, DockerRunner
from harnesstester.evaluators.base import EvaluatorServices
from harnesstester.executors.base import Executor
from harnesstester.executors.fake import FakeExecutor
from harnesstester.executors.harbor import HarborExecutor
from harnesstester.infra.services import find_compose_file
from harnesstester.infra.sonar import SonarServer, state_dir
from harnesstester.judges.client import JudgeClient, LiteLLMJudgeClient, scripted_judge_from_env
from harnesstester.profiles.loader import PROFILES_DIR_ENV, find_profiles_dir
from harnesstester.run.services import Services
from harnesstester.secrets_env import env_file_path, merged_environ
from harnesstester.storage import mongo
from harnesstester.storage.base import ResultSink

SONAR_STATE_FILE = "sonar.env"


@dataclass(frozen=True)
class HostEnvironment:
    process: Mapping[str, str]
    """The process environment."""
    merged: Mapping[str, str]
    """``.env`` overlaid by the process environment: where API keys and tokens are looked up."""
    cwd: Path
    home: Path
    host_user: str | None
    """``uid:gid`` of a non-root POSIX user, else ``None``."""
    interactive: bool = False
    """Whether stdin and stdout are a terminal (bare ``harnesstester`` then opens the shell)."""

    @classmethod
    def capture(cls) -> HostEnvironment:
        process = dict(os.environ)
        cwd = Path.cwd()
        merged = merged_environ(process, env_file_path(process, cwd))
        return cls(
            process=MappingProxyType(process),
            merged=MappingProxyType(merged),
            cwd=cwd,
            home=Path.home(),
            host_user=_host_user(),
            interactive=sys.stdin.isatty() and sys.stdout.isatty(),
        )


def _host_user() -> str | None:
    if os.name != "posix" or os.getuid() == 0:
        return None
    return f"{os.getuid()}:{os.getgid()}"


class MongoMode(StrEnum):
    USE = "use"
    OFF = "off"


ExecutorFactory = Callable[[HostEnvironment], Executor]

EXECUTORS: Mapping[str, ExecutorFactory] = MappingProxyType(
    {
        "harbor": lambda host: HarborExecutor(environ=host.merged),
        "fake": lambda host: FakeExecutor(),
    }
)


def profiles_dir(host: HostEnvironment, config_path: Path, option: Path | None) -> Path:
    """``--profiles-dir`` > ``$HARNESSTESTER_PROFILES_DIR`` > nearest ``profiles/`` above the
    config > ``./profiles``."""
    env = host.process.get(PROFILES_DIR_ENV)
    override = option if option is not None else (Path(env) if env else None)
    return find_profiles_dir(config_path, override, fallback=host.cwd)


def state_folder(host: HostEnvironment) -> Path:
    """Where the tool keeps state between runs (SonarQube token, shell history)."""
    return state_dir(host.merged, host.home)


def compose_file(host: HostEnvironment) -> Path:
    return find_compose_file(host.process, host.cwd)


def judge_client(host: HostEnvironment) -> JudgeClient:
    """Scripted replies when ``HARNESSTESTER_JUDGE_REPLY`` is set (key-free runs), else LiteLLM."""
    return scripted_judge_from_env(host.process) or LiteLLMJudgeClient(host.merged)


def evaluator_services(host: HostEnvironment) -> EvaluatorServices:
    options = ContainerOptions.from_environ(host.process, host.host_user)
    sonar = SonarServer(
        host.merged,
        state_file=state_folder(host) / SONAR_STATE_FILE,
        compose_file=compose_file(host),
    )
    return EvaluatorServices(
        containers=DockerRunner(options, host.process),
        judge=judge_client(host),
        sonar=sonar,
        container_network=options.network,
    )


def result_sinks(host: HostEnvironment, mode: MongoMode) -> tuple[ResultSink, ...]:
    """Sinks besides the file store. ``InfraError`` when MongoDB is wanted but down."""
    if mode is MongoMode.OFF:
        return ()
    return (mongo.open_mongo_sink(host.process, compose_file(host)),)


def services(host: HostEnvironment, mode: MongoMode) -> Services:
    return Services(evaluator_services(host), result_sinks(host, mode), host.merged)
