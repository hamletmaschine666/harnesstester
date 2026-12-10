"""Validation context passed to pydantic via ``model_validate(..., context=...)``.

It carries everything semantic validation needs (known profiles, evaluator types, harnesses,
the config directory) so a single validation pass reports schema and semantic errors together.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import ValidationInfo


@dataclass(frozen=True)
class ValidationContext:
    base_dir: Path | None = None
    profiles: Collection[str] | None = None
    """Names of available profiles; ``None`` skips the profile check."""
    evaluator_types: Collection[str] | None = None
    """Registered evaluator types; ``None`` skips the type check."""
    harnesses: Collection[str] | None = None
    """Harnesses the executor supports; ``None`` means any harness is accepted."""
    check_paths: bool = True
    extra: dict[str, object] = field(default_factory=dict)


def get_context(info: ValidationInfo) -> ValidationContext | None:
    ctx = info.context
    return ctx if isinstance(ctx, ValidationContext) else None
