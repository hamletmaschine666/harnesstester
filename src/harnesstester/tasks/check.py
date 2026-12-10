"""Task folder checks (FR-TASK-1, FR-TASK-4) and the instruction-contract warning (FR-PROF-5)."""

from __future__ import annotations

import tomllib
from pathlib import Path

from pydantic import ValidationError

from harnesstester.config.errors_convert import field_errors
from harnesstester.errors import FieldError
from harnesstester.profiles.models import ToolchainProfile
from harnesstester.tasks.models import RunToml

REQUIRED_FILES = ("task.toml", "instruction.md", "environment/Dockerfile", "tests/test.sh")
ACCEPTANCE_DIR = "acceptance"
RUN_TOML = "run.toml"


def load_run_toml(task_dir: Path) -> RunToml:
    path = task_dir / ACCEPTANCE_DIR / RUN_TOML
    with path.open("rb") as fh:
        return RunToml.model_validate(tomllib.load(fh))


def check_task(task_dir: Path) -> list[FieldError]:
    """Errors that make a task unusable; empty when the task is fine."""
    errors: list[FieldError] = []
    for rel in REQUIRED_FILES:
        if not (task_dir / rel).is_file():
            errors.append(FieldError(task_dir / rel, "", "required task file is missing"))

    acceptance = task_dir / ACCEPTANCE_DIR
    if acceptance.is_dir():
        run_toml = acceptance / RUN_TOML
        if not run_toml.is_file():
            errors.append(FieldError(run_toml, "", "acceptance/ exists but has no run.toml"))
        else:
            try:
                spec = load_run_toml(task_dir)
            except tomllib.TOMLDecodeError as exc:
                errors.append(FieldError(run_toml, "", f"invalid TOML: {exc}"))
            except ValidationError as exc:
                errors.extend(field_errors(exc, file=run_toml))
            else:
                if spec.dockerfile is not None and not (acceptance / spec.dockerfile).is_file():
                    errors.append(
                        FieldError(run_toml, "dockerfile", f"not found: {spec.dockerfile}")
                    )

        env_dir = task_dir / "environment"
        for path in sorted(env_dir.rglob("*")) if env_dir.is_dir() else []:
            if path.is_file() and ACCEPTANCE_DIR in _read_text(path).lower():
                errors.append(
                    FieldError(
                        path,
                        "",
                        "the agent environment must not reference acceptance/ (hidden tests)",
                    )
                )
    return errors


def contract_warnings(task_dir: Path, profile: ToolchainProfile) -> list[FieldError]:
    """Lines of the profile's instruction_contract missing from instruction.md (FR-PROF-5)."""
    path = task_dir / "instruction.md"
    if not path.is_file():
        return []
    text = _read_text(path)
    missing = [
        line.strip()
        for line in profile.instruction_contract.splitlines()
        if line.strip() and line.strip() not in text
    ]
    return [
        FieldError(path, "", f"instruction does not state profile '{profile.name}' rule: {line}")
        for line in missing
    ]


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return ""
