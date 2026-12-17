"""Run evaluator containers through the ``docker`` CLI (FR-EVAL-3, NFR-2).

Evaluators never run generated code on the host: they copy the workspace into a scratch folder
and run tools in containers. ``ContainerRunner`` is a protocol so unit tests use a fake.

Host-specific container settings come from environment variables (all optional):

- ``HARNESSTESTER_DOCKER_NETWORK``: network for evaluator containers (e.g. ``host``).
- ``HARNESSTESTER_CONTAINER_ENV``: comma-separated names of host variables to pass in
  (e.g. ``HTTPS_PROXY,NO_PROXY,JAVA_TOOL_OPTIONS`` behind a corporate proxy).
- ``HARNESSTESTER_CONTAINER_MOUNTS``: comma-separated ``host:container[:ro]`` mounts
  (e.g. a CA bundle).
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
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
    """Host-specific settings, read from the environment by default."""

    network: str | None = None
    pass_env: dict[str, str] = field(default_factory=dict)
    mounts: list[Mount] = field(default_factory=list)

    @classmethod
    def from_environ(cls, environ: Mapping[str, str] | None = None) -> ContainerOptions:
        env = os.environ if environ is None else environ
        names = [n.strip() for n in env.get(PASS_ENV, "").split(",") if n.strip()]
        mounts = []
        for spec in (m.strip() for m in env.get(MOUNTS_ENV, "").split(",")):
            parts = spec.split(":")
            if len(parts) >= 2:
                mounts.append(Mount(parts[0], parts[1], read_only=parts[2:] == ["ro"]))
        return cls(
            network=env.get(NETWORK_ENV) or None,
            pass_env={n: env[n] for n in names if n in env},
            mounts=mounts,
        )


class ContainerRunner(Protocol):
    def run(
        self,
        image: str,
        cmd: Sequence[str],
        *,
        mounts: Sequence[Mount] = (),
        workdir: str | None = None,
        env: Mapping[str, str] | None = None,
        timeout_s: float | None = None,
        network: str | None = None,
    ) -> ContainerResult: ...

    def build(self, context: Path, dockerfile: str, tag: str) -> ContainerResult: ...


def cache_volume(profile: str, index: int) -> str:
    return f"{CACHE_VOLUME_PREFIX}-{profile}-{index}"


class DockerRunner:
    def __init__(self, options: ContainerOptions | None = None, docker: str = "docker") -> None:
        self.options = options or ContainerOptions.from_environ()
        self.docker = docker

    def run(
        self,
        image: str,
        cmd: Sequence[str],
        *,
        mounts: Sequence[Mount] = (),
        workdir: str | None = None,
        env: Mapping[str, str] | None = None,
        timeout_s: float | None = None,
        network: str | None = None,
    ) -> ContainerResult:
        args = [self.docker, "run", "--rm", "--init"]
        net = network or self.options.network
        if net:
            args += ["--network", net]
        for m in [*self.options.mounts, *mounts]:
            args += ["-v", m.arg()]
        child_env = dict(os.environ)
        for k, v in {**self.options.pass_env, **(env or {})}.items():
            args += ["-e", k]  # the value travels in docker's own environment, not in argv
            child_env[k] = v
        if workdir:
            args += ["-w", workdir]
        args.append(image)
        args += _with_chown(list(cmd), workdir, mounts)
        log.debug("docker run %s %s", image, " ".join(cmd))
        return _exec(args, timeout_s, child_env)

    def build(self, context: Path, dockerfile: str, tag: str) -> ContainerResult:
        args = [self.docker, "build", "-q", "-t", tag, "-f", str(context / dockerfile)]
        if self.options.network:
            args += ["--network", self.options.network]
        args.append(str(context))
        return _exec(args, None)

    def image_exists(self, tag: str) -> bool:
        return _exec([self.docker, "image", "inspect", tag], 60).exit_code == 0


def _with_chown(cmd: list[str], workdir: str | None, mounts: Sequence[Mount]) -> list[str]:
    """On non-root hosts, hand files written into writable mounts back to the host user."""
    if os.name != "posix" or os.getuid() == 0 or workdir is None:
        return cmd
    if not any(m.target == workdir and not m.read_only for m in mounts):
        return cmd
    owner = f"{os.getuid()}:{os.getgid()}"
    script = f'"$@"; rc=$?; chown -R {owner} {workdir} 2>/dev/null; exit $rc'
    return ["sh", "-c", script, "sh", *cmd]


def _exec(
    args: Sequence[str], timeout_s: float | None, env: Mapping[str, str] | None = None
) -> ContainerResult:
    try:
        proc = subprocess.run(
            list(args),
            env=dict(env) if env is not None else None,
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
