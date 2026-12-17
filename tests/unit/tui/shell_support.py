"""A shell context over a temp project, with the fake executor and fake services."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from harnesstester import evaluators
from harnesstester.executors.fake import FakeExecutor
from harnesstester.run.services import Services
from harnesstester.tui.shell.context import Context
from harnesstester.tui.shell.gather import Sources
from harnesstester.tui.shell.io import Io

from ..fakes import fake_services

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)
KEYS = {"anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY"}


def make_sources(root: Path, price_table: Path | None = None) -> Sources:
    return Sources(
        cwd=root,
        experiments_dir=root / "experiments",
        tasks_dir=root / "tasks",
        profiles_dir=root / "profiles",
        results_dir=root / "results",
        provider_keys=KEYS,
        environ={"ANTHROPIC_API_KEY": "set"},
        harnesses=("goose", "opencode", "oracle"),
        harness_versions={"opencode": "1.0"},
        evaluator_types=tuple(evaluators.known_types()),
        version="9.9",
        price_table=price_table,
    )


def make_context(root: Path, io: Io) -> Context:
    return Context(
        io=io,
        sources=make_sources(root),
        state_file=root / "state" / "shell.json",
        harnesses=None,
        executor=FakeExecutor,
        services=lambda: Services(fake_services()),
        clock=lambda: NOW,
    )
