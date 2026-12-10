"""Path types that resolve relative paths against the config file's directory.

The directory comes from the pydantic validation context (``ValidationContext.base_dir``).
Without a context, paths are only made absolute against the current directory.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

from pydantic import AfterValidator, ValidationInfo

from harnesstester.config.context import get_context


def _resolve(value: Path, info: ValidationInfo) -> Path:
    ctx = get_context(info)
    if not value.is_absolute() and ctx is not None and ctx.base_dir is not None:
        value = ctx.base_dir / value
    return value.expanduser().resolve()


def _resolve_existing(value: Path, info: ValidationInfo) -> Path:
    resolved = _resolve(value, info)
    ctx = get_context(info)
    if (ctx is None or ctx.check_paths) and not resolved.exists():
        raise ValueError(f"path does not exist: {resolved}")
    return resolved


ResolvedPath = Annotated[Path, AfterValidator(_resolve)]
"""A path made absolute against the config directory; need not exist."""

ExistingPath = Annotated[Path, AfterValidator(_resolve_existing)]
"""A path made absolute against the config directory; must exist."""
