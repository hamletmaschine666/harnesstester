"""Entry points: bare ``harnesstester``, ``harnesstester shell`` and the shell's wiring."""

from __future__ import annotations

import logging
import subprocess
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from harnesstester.cli import app
from harnesstester.compose import HostEnvironment, MongoMode
from harnesstester.tui.shell import main as shell_main
from harnesstester.tui.shell.io import ScriptedIo

runner = CliRunner()


def host(root: Path, *, interactive: bool = False) -> HostEnvironment:
    environ = {"HARNESSTESTER_STATE_DIR": str(root / "state")}
    return HostEnvironment(environ, environ, root, root, None, interactive=interactive)


def test_bare_command_prints_help_when_not_in_a_terminal() -> None:
    result = runner.invoke(app, [])
    assert result.exit_code == 0 and "shell" in result.output and "Usage" in result.output


def test_bare_command_opens_the_shell_in_a_terminal(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    started: list[tuple[str, MongoMode]] = []
    monkeypatch.setattr(
        HostEnvironment, "capture", classmethod(lambda cls: host(tmp_path, interactive=True))
    )
    monkeypatch.setattr(
        shell_main, "start", lambda h, executor, mongo: started.append((executor, mongo))
    )
    assert runner.invoke(app, []).exit_code == 0
    assert runner.invoke(app, ["shell", "--executor", "fake", "--no-mongo"]).exit_code == 0
    assert started == [("harbor", MongoMode.USE), ("fake", MongoMode.OFF)]
    result = runner.invoke(app, ["shell", "--executor", "nope"])
    assert result.exit_code == 1 and "unknown executor 'nope'" in result.output


def test_context_and_sources_come_from_the_host(tmp_path: Path) -> None:
    ctx = shell_main.build_context(host(tmp_path), ScriptedIo([]), "fake", MongoMode.OFF)
    assert ctx.sources.experiments_dir == tmp_path / "experiments"
    assert ctx.sources.profiles_dir == tmp_path / "profiles"
    assert ctx.state_file == tmp_path / "state" / "shell.json"
    assert ctx.harnesses is None and ctx.executor().name == "fake"
    assert ctx.services().sinks == ()
    harbor = shell_main.build_context(host(tmp_path), ScriptedIo([]), "harbor", MongoMode.OFF)
    assert harbor.harnesses is not None and "oracle" in harbor.harnesses


def test_run_shell_with_a_script(tmp_path: Path) -> None:
    io = ScriptedIo(["/help", "/quit"])
    shell_main.run_shell(shell_main.build_context(host(tmp_path), io, "fake", MongoMode.OFF))
    assert "/new [--resume]" in io.text and (tmp_path / "state" / "shell.json").is_file()


def test_probes(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(shell_main.shutil, "which", lambda name: None)
    assert not shell_main.docker_is_up()
    monkeypatch.setattr(shell_main.shutil, "which", lambda name: "/usr/bin/docker")

    def fake_run(*args: Any, **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(shell_main.subprocess, "run", fake_run)
    assert shell_main.docker_is_up()

    def slow(*args: Any, **kwargs: Any) -> Any:
        raise subprocess.TimeoutExpired("docker", 5)

    monkeypatch.setattr(shell_main.subprocess, "run", slow)
    assert not shell_main.docker_is_up()
    probes = shell_main.probes(host(tmp_path))
    monkeypatch.setattr(shell_main, "sonar_is_up", lambda url: url.startswith("http"))
    monkeypatch.setattr(shell_main, "tcp_is_open", lambda uri: uri.startswith("mongodb"))
    assert probes.sonar() and probes.mongo()


def test_progress_goes_to_the_console_while_the_shell_runs() -> None:
    io = ScriptedIo([])
    logger = logging.getLogger("harnesstester")
    before = (logger.level, logger.propagate, list(logger.handlers))
    with shell_main.progress_to(io.console):
        logging.getLogger("harnesstester.run").info("trial %s: %s", "t1", "succeeded")
    assert "trial t1: succeeded" in io.text
    assert (logger.level, logger.propagate, list(logger.handlers)) == before


def test_start_uses_the_terminal(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    seen: list[object] = []
    monkeypatch.setattr(shell_main, "run_shell", seen.append)
    shell_main.start(host(tmp_path), "fake", MongoMode.OFF)
    assert len(seen) == 1 and (tmp_path / "state").is_dir()
