"""Path types that resolve relative paths against the config file's directory.

The directory comes from the pydantic validation context (``ValidationContext.base_dir``).
Without a context, paths are only made absolute against the current directory.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

from pydantic import AfterValidator, ValidationInfo

from harnesstester.config.context import get_context


def resolve_path(value: Path, base_dir: Path | None) -> Path:
    """``value`` made absolute against ``base_dir`` (the config's folder)."""
    if not value.is_absolute() and base_dir is not None:
        value = base_dir / value
    return value.expanduser().resolve()


def _resolve(value: Path, info: ValidationInfo) -> Path:
    ctx = get_context(info)
    return resolve_path(value, ctx.base_dir if ctx is not None else None)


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
