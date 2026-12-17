"""Render and save a draft as YAML (design §5.8).

An existing file keeps its layout and comments for every top-level key whose value did not
change; saving the same draft twice writes nothing the second time.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap
from ruamel.yaml.error import YAMLError

from harnesstester.config.yaml_io import YamlDocument, dump_yaml
from harnesstester.fs import write_text_atomic
from harnesstester.tui.core.frozen import JsonValue, thaw


def plain(document: Mapping[str, JsonValue]) -> dict[str, object]:
    return {key: thaw(value) for key, value in document.items()}


def read_existing(path: Path) -> CommentedMap | None:
    try:
        loaded = YAML(typ="rt").load(path.read_text(encoding="utf-8"))
    except (OSError, YAMLError):
        return None
    return loaded if isinstance(loaded, CommentedMap) else None


def merge(existing: CommentedMap, data: Mapping[str, object]) -> CommentedMap:
    """``existing`` with ``data``'s values; unchanged keys keep their nodes (and comments)."""
    for key in [k for k in existing if k not in data]:
        del existing[key]
    for key, value in data.items():
        if key not in existing or YamlDocument(existing[key]).data != value:
            existing[key] = value
    return existing


def render(path: Path, document: Mapping[str, JsonValue]) -> str:
    """The text ``/save`` would write to ``path``."""
    data = plain(document)
    existing = read_existing(path) if path.is_file() else None
    return dump_yaml(data if existing is None else merge(existing, data))


def current_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return None


def save(path: Path, document: Mapping[str, JsonValue]) -> bool:
    """Write the draft; ``False`` when the file already holds exactly this text."""
    text = render(path, document)
    if current_text(path) == text:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    write_text_atomic(path, text)
    return True
