from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from harnesstester.profiles.loader import load_profile
from harnesstester.tasks.check import check_task, contract_warnings, load_run_toml
from tests.conftest import REPO_ROOT

TASKS = sorted(p for p in (REPO_ROOT / "tasks").iterdir() if (p / "task.toml").is_file())
CANONICAL_TEST_SH = REPO_ROOT / "tasks" / "stock-events" / "tests" / "test.sh"


@pytest.mark.parametrize("task", TASKS, ids=lambda p: p.name)
def test_repo_tasks_pass_checks(task: Path) -> None:
    assert check_task(task) == []


@pytest.mark.parametrize("task", TASKS, ids=lambda p: p.name)
def test_task_toml_is_valid_for_pinned_harbor(task: Path) -> None:
    from harbor.models.task.config import TaskConfig, VerifierEnvironmentMode

    with (task / "task.toml").open("rb") as fh:
        config = TaskConfig.model_validate(tomllib.load(fh))
    assert config.verifier.environment_mode == VerifierEnvironmentMode.SHARED


@pytest.mark.parametrize("task", TASKS, ids=lambda p: p.name)
def test_every_task_uses_the_canonical_export_script(task: Path) -> None:
    assert (task / "tests" / "test.sh").read_bytes() == CANONICAL_TEST_SH.read_bytes()


def test_stock_events_acceptance_contract() -> None:
    spec = load_run_toml(REPO_ROOT / "tasks" / "stock-events")
    assert spec.dockerfile == "Dockerfile" and spec.result_format == "json"
    fixtures = REPO_ROOT / "tasks" / "stock-events" / "acceptance" / "fixtures"
    expected = REPO_ROOT / "tasks" / "stock-events" / "acceptance" / "expected"
    names = {p.stem for p in fixtures.glob("*.jsonl")}
    assert len(names) >= 6
    assert names == {p.stem for p in expected.glob("*.json")}


def _task(tmp_path: Path) -> Path:
    task = tmp_path / "t"
    for rel in ("task.toml", "instruction.md", "environment/Dockerfile", "tests/test.sh"):
        (task / rel).parent.mkdir(parents=True, exist_ok=True)
        (task / rel).write_text("x\n", encoding="utf-8")
    return task


def test_missing_files(tmp_path: Path) -> None:
    task = _task(tmp_path)
    (task / "instruction.md").unlink()
    errors = check_task(task)
    assert len(errors) == 1 and "missing" in errors[0].message


def test_acceptance_without_run_toml(tmp_path: Path) -> None:
    task = _task(tmp_path)
    (task / "acceptance").mkdir()
    assert "no run.toml" in check_task(task)[0].message


def test_invalid_run_toml(tmp_path: Path) -> None:
    task = _task(tmp_path)
    (task / "acceptance").mkdir()
    (task / "acceptance" / "run.toml").write_text(
        'image = "a"\ndockerfile = "D"\ncommand = []\nresult_file = "r"\nresult_format = "xml"\n'
    )
    paths = {e.path for e in check_task(task)}
    assert {"command", "result_format"} <= paths


def test_environment_must_not_reference_acceptance(tmp_path: Path) -> None:
    task = _task(tmp_path)
    (task / "acceptance").mkdir()
    (task / "acceptance" / "run.toml").write_text(
        'image = "a"\ncommand = ["x"]\nresult_file = "r"\nresult_format = "json"\n'
    )
    (task / "environment" / "Dockerfile").write_text("COPY acceptance/ /x\n")
    assert any("must not reference" in e.message for e in check_task(task))


def test_contract_warnings(tmp_path: Path) -> None:
    profile = load_profile(REPO_ROOT / "profiles", "java-maven")
    task = _task(tmp_path)
    (task / "instruction.md").write_text(
        "- Java 21 and Maven. `mvn package` must produce `target/app.jar`.\n"
    )
    warnings = contract_warnings(task, profile)
    assert len(warnings) == 1 and "JUnit 5" in warnings[0].message
    assert contract_warnings(REPO_ROOT / "tasks" / "stock-events", profile) == []
