"""YAML reading with source positions, and plain YAML writing.

ruamel.yaml's round-trip loader keeps line/column information, which lets validation errors
point at the offending line. Loaded data is converted to plain dicts/lists before validation.
"""

from __future__ import annotations

from collections.abc import Sequence
from io import StringIO
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq

from harnesstester.fs import write_text_atomic


class YamlDocument:
    """A parsed YAML document: plain data plus a lookup of source positions by field path."""

    def __init__(self, raw: Any) -> None:
        self._raw = raw
        self.data: Any = _to_plain(raw)

    def locate(self, path: Sequence[str | int]) -> tuple[int, int] | None:
        """Return the 1-based (line, column) of the value at ``path``, or of the nearest parent."""
        node = self._raw
        best: tuple[int, int] | None = None
        for part in path:
            if isinstance(node, CommentedMap) and part in node:
                line, col = node.lc.value(part)
                best = (line + 1, col + 1)
                node = node[part]
            elif isinstance(node, CommentedSeq) and isinstance(part, int) and 0 <= part < len(node):
                line, col = node.lc.item(part)
                best = (line + 1, col + 1)
                node = node[part]
            else:
                break
        return best


def _to_plain(node: Any) -> Any:
    if isinstance(node, dict):
        return {str(k): _to_plain(v) for k, v in node.items()}
    if isinstance(node, list):
        return [_to_plain(v) for v in node]
    return node


def load_yaml(path: Path) -> YamlDocument:
    yaml = YAML(typ="rt")
    with path.open(encoding="utf-8") as fh:
        return YamlDocument(yaml.load(fh))


def dump_yaml(data: Any) -> str:
    yaml = YAML(typ="rt")  # keeps insertion order of plain dicts
    yaml.default_flow_style = False
    buf = StringIO()
    yaml.dump(data, buf)
    return buf.getvalue()


def write_yaml(data: Any, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    write_text_atomic(path, dump_yaml(data))
