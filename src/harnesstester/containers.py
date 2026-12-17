"""Run evaluator containers through the ``docker`` CLI (FR-EVAL-3, NFR-2).

Evaluators never run generated code on the host: they copy the workspace into a scratch folder
and run tools in containers. ``ContainerRunner`` is a protocol so unit tests use a fake.

Host-specific container settings come from environment variables (all optional), read by the
composition root and passed in as ``ContainerOptions``:

- ``HARNESSTESTER_DOCKER_NETWORK``: network for evaluator containers (e.g. ``host``).
- ``HARNESSTESTER_CONTAINER_ENV``: comma-separated names of host variables to pass in
  (e.g. ``HTTPS_PROXY,NO_PROXY,JAVA_TOOL_OPTIONS`` behind a corporate proxy).
- ``HARNESSTESTER_CONTAINER_MOUNTS``: comma-separated ``host:container[:ro]`` mounts
  (e.g. a CA bundle).
"""

from __future__ import annotations

import logging
import shutil
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Protocol

log = logging.getLogger("harnesstester.containers")

NETWORK_ENV = "HARNESSTESTER_DOCKER_NETWORK"
PASS_ENV = "HARNESSTESTER_CONTAINER_ENV"
MOUNTS_ENV = "HARNESSTESTER_CONTAINER_MOUNTS"
CACHE_VOLUME_PREFIX = "harnesstester-cache"
MAX_OUTPUT_CHARS = 2_000_000
DOCKER_RUN_ERROR = 125


@dataclass(frozen=True)
class Mount:
    source: str
    """Host path or named volume."""
    target: str
    read_only: bool = False

    def arg(self) -> str:
        return f"{self.source}:{self.target}" + (":ro" if self.read_only else "")


@dataclass(frozen=True)
class ContainerResult:
    exit_code: int
    output: str = ""
    timed_out: bool = False

    @property
    def ok(self) -> bool:
        return self.exit_code == 0 and not self.timed_out

    @property
    def docker_failed(self) -> bool:
        """Docker itself failed (exit 125: daemon error, bad mount, image pull failure)."""
        return self.exit_code == DOCKER_RUN_ERROR

    def raise_for_docker(self) -> None:
        if self.docker_failed:
            last = self.output.strip().splitlines()[-3:]
            raise ContainerError("docker run failed: " + " | ".join(last))


class ContainerError(RuntimeError):
    """The container could not be started; an infrastructure problem, not a result."""


@dataclass(frozen=True)
class ContainerOptions:
    """Host-specific settings for every evaluator container."""

    network: str | None = None
    pass_env: Mapping[str, str] = MappingProxyType({})
    mounts: tuple[Mount, ...] = ()
    host_user: str | None = None
    """``uid:gid`` that files written into writable mounts are handed back to; ``None`` as root."""

    @classmethod
    def from_environ(
        cls, environ: Mapping[str, str], host_user: str | None = None
    ) -> ContainerOptions:
        names = [n.strip() for n in environ.get(PASS_ENV, "").split(",") if n.strip()]
        specs = (m.strip() for m in environ.get(MOUNTS_ENV, "").split(","))
        return cls(
            network=environ.get(NETWORK_ENV) or None,
            pass_env={n: environ[n] for n in names if n in environ},
            mounts=tuple(m for spec in specs if (m := parse_mount(spec)) is not None),
            host_user=host_user,
        )


def parse_mount(spec: str) -> Mount | None:
    """``host:container[:ro]``; ``None`` for anything else."""
    parts = spec.split(":")
    if len(parts) < 2:
        return None
    return Mount(parts[0], parts[1], read_only=parts[2:] == ["ro"])


@dataclass(frozen=True)
class ContainerSpec:
    """One ``docker run``: what to run, with which mounts, environment and limits."""

    image: str
    cmd: Sequence[str]
    mounts: Sequence[Mount] = ()
    workdir: str | None = None
    env: Mapping[str, str] = MappingProxyType({})
    """Values reach the container through docker's own environment, never through argv."""
    timeout_s: float | None = None
    network: str | None = None
    """Overrides ``ContainerOptions.network``."""


class ContainerRunner(Protocol):
    def run(self, spec: ContainerSpec) -> ContainerResult: ...

    def build(self, context: Path, dockerfile: str, tag: str) -> ContainerResult: ...

    def image_exists(self, tag: str) -> bool: ...


def cache_volume(profile: str, index: int) -> str:
    return f"{CACHE_VOLUME_PREFIX}-{profile}-{index}"


class DockerRunner:
    def __init__(
        self, options: ContainerOptions, base_env: Mapping[str, str], docker: str = "docker"
    ) -> None:
        """``base_env`` is the environment of the docker CLI process (PATH, DOCKER_HOST, ...)."""
        self.options = options
        self.base_env = dict(base_env)
        self.docker = docker

    def run(self, spec: ContainerSpec) -> ContainerResult:
        args, env = docker_run_args(self.docker, spec, self.options)
        log.debug("docker run %s %s", spec.image, " ".join(spec.cmd))
        return _exec(args, spec.timeout_s, {**self.base_env, **env})

    def build(self, context: Path, dockerfile: str, tag: str) -> ContainerResult:
        args = [self.docker, "build", "-q", "-t", tag, "-f", str(context / dockerfile)]
        if self.options.network:
            args += ["--network", self.options.network]
        args.append(str(context))
        return _exec(args, None, self.base_env)

    def image_exists(self, tag: str) -> bool:
        return _exec([self.docker, "image", "inspect", tag], 60, self.base_env).exit_code == 0


def docker_run_args(
    docker: str, spec: ContainerSpec, options: ContainerOptions
) -> tuple[list[str], dict[str, str]]:
    """The ``docker run`` argv and the variables to add to docker's own environment (pure)."""
    args = [docker, "run", "--rm", "--init"]
    net = spec.network or options.network
    if net:
        args += ["--network", net]
    for m in [*options.mounts, *spec.mounts]:
        args += ["-v", m.arg()]
    env = {**options.pass_env, **spec.env}
    for k in env:
        args += ["-e", k]  # the value travels in docker's own environment, not in argv
    if spec.workdir:
        args += ["-w", spec.workdir]
    args.append(spec.image)
    args += with_chown(list(spec.cmd), spec.workdir, spec.mounts, options.host_user)
    return args, env


def with_chown(
    cmd: list[str], workdir: str | None, mounts: Sequence[Mount], host_user: str | None
) -> list[str]:
    """On non-root hosts, hand files written into writable mounts back to the host user."""
    if host_user is None or workdir is None:
        return cmd
    if not any(m.target == workdir and not m.read_only for m in mounts):
        return cmd
    script = f'"$@"; rc=$?; chown -R {host_user} {workdir} 2>/dev/null; exit $rc'
    return ["sh", "-c", script, "sh", *cmd]


def _exec(args: Sequence[str], timeout_s: float | None, env: Mapping[str, str]) -> ContainerResult:
    try:
        proc = subprocess.run(
            list(args),
            env=dict(env),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=timeout_s,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        out = (exc.stdout or b"").decode("utf-8", "replace")
        return ContainerResult(exit_code=-1, output=out[-MAX_OUTPUT_CHARS:], timed_out=True)
    except OSError as exc:
        return ContainerResult(exit_code=-1, output=str(exc))
    out = proc.stdout.decode("utf-8", "replace")
    return ContainerResult(exit_code=proc.returncode, output=out[-MAX_OUTPUT_CHARS:])


def copy_workspace(workspace: Path, scratch: Path) -> Path:
    """Fresh writable copy of a workspace; the original is never mounted writable."""
    scratch = scratch.resolve()
    if scratch.exists():
        shutil.rmtree(scratch)
    shutil.copytree(workspace, scratch, symlinks=True)
    return scratch
