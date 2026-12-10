"""Convert pydantic validation errors into located ``FieldError`` objects."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from pydantic import ValidationError

from harnesstester.config.yaml_io import YamlDocument
from harnesstester.errors import FieldError


def dotted(loc: Sequence[str | int]) -> str:
    return ".".join(str(p) for p in loc)


def _clean_message(msg: str) -> str:
    prefix = "Value error, "
    return msg[len(prefix) :] if msg.startswith(prefix) else msg


def field_errors(
    exc: ValidationError,
    *,
    file: Path | None,
    doc: YamlDocument | None = None,
    prefix: Sequence[str | int] = (),
) -> list[FieldError]:
    """One ``FieldError`` per pydantic error; ``prefix`` re-roots nested validations."""
    out: list[FieldError] = []
    for err in exc.errors():
        loc: list[str | int] = [*prefix, *err["loc"]]
        pos = doc.locate(loc) if doc is not None else None
        out.append(
            FieldError(
                file=file,
                path=dotted(loc),
                message=_clean_message(err["msg"]),
                line=pos[0] if pos else None,
                col=pos[1] if pos else None,
            )
        )
    return out
