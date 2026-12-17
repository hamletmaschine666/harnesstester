"""Start the shell: build the context from the host, gather facts, run the loop.

The only place in ``tui`` that knows the host (folders, environment, executors, services).
"""

from __future__ import annotations

import logging
import shutil
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from functools import partial
from pathlib import Path

from rich.console import Console
from rich.logging import RichHandler

from harnesstester import __version__, evaluators
from harnesstester.compose import EXECUTORS, HostEnvironment, MongoMode, state_folder
from harnesstester.compose import profiles_dir as resolve_profiles_dir
from harnesstester.compose import services as build_services
from harnesstester.executors.harbor_defaults import HARNESS_VERSIONS, SUPPORTED_HARNESSES
from harnesstester.infra.services import mongo_uri, sonar_is_up, sonar_url, tcp_is_open
from harnesstester.judges.client import PROVIDER_KEYS
from harnesstester.tui.core.state import initial
from harnesstester.tui.shell.context import Context
from harnesstester.tui.shell.gather import Probes, Sources, gather_facts, price_table
from harnesstester.tui.shell.io import Io, TerminalIo
from harnesstester.tui.shell.performers import perform
from harnesstester.tui.shell.persist import HISTORY_FILE, STATE_FILE, read_state
from harnesstester.tui.shell.runtime import run_loop

DOCKER_TIMEOUT_S = 5


def docker_is_up() -> bool:
    docker = shutil.which("docker")
    if docker is None:
        return False
    try:
        done = subprocess.run(
            [docker, "info", "--format", "{{.ServerVersion}}"],
            capture_output=True,
            timeout=DOCKER_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 0


def probes(host: HostEnvironment) -> Probes:
    return Probes(
        docker=docker_is_up,
        sonar=lambda: sonar_is_up(sonar_url(host.merged)),
        mongo=lambda: tcp_is_open(mongo_uri(host.merged)),
    )


def sources(host: HostEnvironment) -> Sources:
    experiments = host.cwd / "experiments"
    return Sources(
        cwd=host.cwd,
        experiments_dir=experiments,
        tasks_dir=host.cwd / "tasks",
        profiles_dir=resolve_profiles_dir(host, experiments / "draft.yaml", None),
        results_dir=host.cwd / "results",
        provider_keys=PROVIDER_KEYS,
        environ=host.merged,
        harnesses=tuple(sorted(SUPPORTED_HARNESSES)),
        harness_versions=HARNESS_VERSIONS,
        evaluator_types=tuple(evaluators.known_types()),
        version=__version__,
        price_table=price_table(),
        probes=probes(host),
    )


def build_context(host: HostEnvironment, io: Io, executor: str, mongo: MongoMode) -> Context:
    """``executor`` must be a key of ``compose.EXECUTORS`` (the CLI checks it)."""
    factory = EXECUTORS[executor]
    return Context(
        io=io,
        sources=sources(host),
        state_file=state_folder(host) / STATE_FILE,
        harnesses=factory(host).SUPPORTED_HARNESSES,
        executor=partial(factory, host),
        services=partial(build_services, host, mongo),
        clock=datetime.now,
    )


@contextmanager
def progress_to(console: Console) -> Iterator[None]:
    """Show the pipeline's INFO log lines (trial and evaluator progress) on the console."""
    logger = logging.getLogger("harnesstester")
    handler = RichHandler(console=console, show_path=False, markup=False)
    saved = (logger.level, logger.propagate)
    logger.addHandler(handler)
    logger.setLevel(min(logger.getEffectiveLevel(), logging.INFO))
    logger.propagate = False
    try:
        yield
    finally:
        logger.removeHandler(handler)
        logger.setLevel(saved[0])
        logger.propagate = saved[1]


def run_shell(ctx: Context) -> None:
    facts = gather_facts(ctx.sources, read_state(ctx.state_file), ctx.clock())
    with progress_to(ctx.io.console):
        run_loop(initial(facts), ctx.io, partial(perform, ctx=ctx))


def start(
    host: HostEnvironment, executor: str = "harbor", mongo: MongoMode = MongoMode.USE
) -> None:
    console = Console()
    history: Path = state_folder(host) / HISTORY_FILE
    io = TerminalIo.with_history_file(console, history)
    console.print("[dim]gathering facts…[/]")
    run_shell(build_context(host, io, executor, mongo))
