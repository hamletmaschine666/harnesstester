"""Task folder checks (FR-TASK-1, FR-TASK-4) and the instruction-contract warning (FR-PROF-5).

``read_task`` takes one snapshot of the files the checks need; the checks themselves are pure
functions of that snapshot, so they are tested with plain values and reused for drafts.
"""

from __future__ import annotations

import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType

from pydantic import ValidationError

from harnesstester.config.errors_convert import field_errors
from harnesstester.errors import FieldError
from harnesstester.profiles.models import ToolchainProfile
from harnesstester.tasks.models import RunToml

REQUIRED_FILES = ("task.toml", "instruction.md", "environment/Dockerfile", "tests/test.sh")
ACCEPTANCE_DIR = "acceptance"
RUN_TOML = "run.toml"
ENVIRONMENT_DIR = "environment"
INSTRUCTION = "instruction.md"
LEAK_MESSAGE = "the agent environment must not reference acceptance/ (hidden tests)"


@dataclass(frozen=True)
class TaskSnapshot:
    """What the task checks read from a task folder."""

    root: Path
    files: frozenset[str] = frozenset()
    """Relative POSIX paths of all files."""
    has_acceptance: bool = False
    """Whether ``acceptance/`` exists (even when empty)."""
    run_toml: str | None = None
    """Text of ``acceptance/run.toml``; ``None`` when it does not exist."""
    environment: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))
    """Text of every file under ``environment/`` (empty for non-UTF-8 files)."""
    instruction: str | None = None


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return ""


def read_task(task_dir: Path) -> TaskSnapshot:
    """One snapshot of ``task_dir`` (the only file-system access of the task checks)."""
    if not task_dir.is_dir():
        return TaskSnapshot(task_dir)
    files = frozenset(
        p.relative_to(task_dir).as_posix() for p in task_dir.rglob("*") if p.is_file()
    )
    run_toml = f"{ACCEPTANCE_DIR}/{RUN_TOML}"
    env_prefix = f"{ENVIRONMENT_DIR}/"
    return TaskSnapshot(
        root=task_dir,
        files=files,
        has_acceptance=(task_dir / ACCEPTANCE_DIR).is_dir(),
        run_toml=_read_text(task_dir / run_toml) if run_toml in files else None,
        environment=MappingProxyType(
            {rel: _read_text(task_dir / rel) for rel in sorted(files) if rel.startswith(env_prefix)}
        ),
        instruction=_read_text(task_dir / INSTRUCTION) if INSTRUCTION in files else None,
    )


def parse_run_toml(text: str) -> RunToml:
    return RunToml.model_validate(tomllib.loads(text))


def load_run_toml(task_dir: Path) -> RunToml:
    return parse_run_toml((task_dir / ACCEPTANCE_DIR / RUN_TOML).read_text(encoding="utf-8"))


def missing_files(task: TaskSnapshot) -> list[FieldError]:
    return [
        FieldError(task.root / rel, "", "required task file is missing")
        for rel in REQUIRED_FILES
        if rel not in task.files
    ]


def run_toml_errors(task: TaskSnapshot) -> list[FieldError]:
    """``acceptance/run.toml`` must exist, parse, validate and name an existing Dockerfile."""
    path = task.root / ACCEPTANCE_DIR / RUN_TOML
    if task.run_toml is None:
        return [FieldError(path, "", "acceptance/ exists but has no run.toml")]
    try:
        spec = parse_run_toml(task.run_toml)
    except tomllib.TOMLDecodeError as exc:
        return [FieldError(path, "", f"invalid TOML: {exc}")]
    except ValidationError as exc:
        return field_errors(exc, file=path)
    if spec.dockerfile is not None and f"{ACCEPTANCE_DIR}/{spec.dockerfile}" not in task.files:
        return [FieldError(path, "dockerfile", f"not found: {spec.dockerfile}")]
    return []


def hidden_test_leaks(task: TaskSnapshot) -> list[FieldError]:
    """Environment files that mention the hidden acceptance tests (FR-TASK-4)."""
    return [
        FieldError(task.root / rel, "", LEAK_MESSAGE)
        for rel, text in task.environment.items()
        if ACCEPTANCE_DIR in text.lower()
    ]


def task_errors(task: TaskSnapshot) -> list[FieldError]:
    """Errors that make a task unusable; empty when the task is fine (pure)."""
    errors = missing_files(task)
    if task.has_acceptance:
        errors += run_toml_errors(task) + hidden_test_leaks(task)
    return errors


def check_task(task_dir: Path) -> list[FieldError]:
    return task_errors(read_task(task_dir))


def missing_contract_lines(task: TaskSnapshot, profile: ToolchainProfile) -> list[FieldError]:
    """Lines of the profile's instruction_contract missing from instruction.md (FR-PROF-5)."""
    if task.instruction is None:
        return []
    path = task.root / INSTRUCTION
    lines = (line.strip() for line in profile.instruction_contract.splitlines())
    return [
        FieldError(path, "", f"instruction does not state profile '{profile.name}' rule: {line}")
        for line in lines
        if line and line not in task.instruction
    ]


def contract_warnings(task_dir: Path, profile: ToolchainProfile) -> list[FieldError]:
    return missing_contract_lines(read_task(task_dir), profile)
