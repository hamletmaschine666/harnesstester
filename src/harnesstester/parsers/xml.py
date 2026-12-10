"""Safe XML loading: reports come from agent-written builds, so parse defensively."""

from __future__ import annotations

from pathlib import Path
from xml.etree.ElementTree import Element

from defusedxml import ElementTree


class ReportParseError(ValueError):
    pass


def load(path: Path) -> Element:
    try:
        root = ElementTree.parse(path).getroot()
    except Exception as exc:  # defusedxml raises several unrelated types
        raise ReportParseError(f"{path.name}: {exc}") from exc
    if root is None:
        raise ReportParseError(f"{path.name}: empty document")
    return root
