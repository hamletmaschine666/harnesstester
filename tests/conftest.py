from __future__ import annotations

import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from harnesstester.config.yaml_io import write_yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).resolve().parent / "fixtures"
EXAMPLE_CONFIG = REPO_ROOT / "experiments" / "stock-events-m1.yaml"


@pytest.fixture(autouse=True)
def _no_profiles_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HARNESSTESTER_PROFILES_DIR", raising=False)


@pytest.fixture(autouse=True)
def _no_services_in_unit_tests(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Unit tests must never start Docker services: fail loudly if one tries to."""
    if request.node.get_closest_marker("integration") is not None:
        return

    def refuse(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("a unit test tried to open MongoDB; pass --no-mongo or a fake sink")

    monkeypatch.setattr("harnesstester.storage.mongo.open_mongo_sink", refuse)
    monkeypatch.delenv("HARNESSTESTER_JUDGE_REPLY", raising=False)


@pytest.fixture
def workdir(tmp_path: Path) -> Path:
    """A throwaway project: profiles/ (copied from the repo), tasks/t/, experiments/."""
    shutil.copytree(REPO_ROOT / "profiles", tmp_path / "profiles")
    task = tmp_path / "tasks" / "t"
    (task / "environment").mkdir(parents=True)
    (task / "tests").mkdir()
    (task / "task.toml").write_text("", encoding="utf-8")
    (task / "instruction.md").write_text("do it\n", encoding="utf-8")
    (task / "environment" / "Dockerfile").write_text("FROM scratch\n", encoding="utf-8")
    (task / "tests" / "test.sh").write_text("#!/bin/sh\n", encoding="utf-8")
    (tmp_path / "experiments").mkdir()
    (tmp_path / "rubric.md").write_text("rubric\n", encoding="utf-8")
    return tmp_path


def base_config(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "name": "exp",
        "task": "../tasks/t",
        "profile": "java-maven",
        "repeats": 3,
        "agents": [
            {"harness": "opencode", "model": "anthropic/model-a", "env": ["ANTHROPIC_API_KEY"]},
            {"harness": "goose", "model": "openai/model-b", "env": ["OPENAI_API_KEY"]},
        ],
        "evaluators": [],
        "results_dir": "../results",
    }
    data.update(overrides)
    return data


@pytest.fixture
def make_config(workdir: Path) -> Callable[..., Path]:
    def _make(filename: str = "exp.yaml", **overrides: Any) -> Path:
        path = workdir / "experiments" / filename
        write_yaml(base_config(**overrides), path)
        return path

    return _make
