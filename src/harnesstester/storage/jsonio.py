"""Atomic JSON reading/writing of pydantic models."""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Sequence
from pathlib import Path

from pydantic import BaseModel, TypeAdapter


def write_text_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        Path(tmp).replace(path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def write_model(model: BaseModel, path: Path) -> None:
    write_text_atomic(path, model.model_dump_json(indent=2) + "\n")


def write_models(models: Sequence[BaseModel], path: Path) -> None:
    data = [m.model_dump(mode="json") for m in models]
    write_text_atomic(path, json.dumps(data, indent=2) + "\n")


def read_model[M: BaseModel](cls: type[M], path: Path) -> M:
    return cls.model_validate_json(path.read_text(encoding="utf-8"))


def read_models[M: BaseModel](cls: type[M], path: Path) -> list[M]:
    return TypeAdapter(list[cls]).validate_json(path.read_text(encoding="utf-8"))  # type: ignore[valid-type]
