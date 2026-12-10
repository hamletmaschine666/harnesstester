"""Shared error types and CLI exit codes (spec section 3.1)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
from pathlib import Path


class ExitCode(IntEnum):
    OK = 0
    VALIDATION_ERROR = 1
    TRIALS_FAILED = 2
    INFRA_ERROR = 3


@dataclass(frozen=True)
class FieldError:
    """One validation error, located by file, dotted field path and (when known) line/column."""

    file: Path | None
    path: str
    message: str
    line: int | None = None
    col: int | None = None

    def format(self) -> str:
        where = str(self.file) if self.file is not None else "<config>"
        if self.line is not None:
            where += f":{self.line}"
            if self.col is not None:
                where += f":{self.col}"
        field = self.path or "<root>"
        return f"{where}: {field}: {self.message}"


class ConfigError(Exception):
    """Raised when a config or profile fails validation; carries every error found."""

    def __init__(self, errors: list[FieldError]) -> None:
        self.errors = errors
        super().__init__("\n".join(e.format() for e in errors))


class InfraError(Exception):
    """Docker, Harbor or a required service is unavailable (exit code 3)."""
