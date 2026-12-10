"""Workspace-relative glob matching with ``**`` (any number of directories)."""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Sequence
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=512)
def compile_glob(pattern: str) -> re.Pattern[str]:
    """``*`` and ``?`` stay inside one path segment; ``**`` spans segments."""
    out: list[str] = []
    i = 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif pattern[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pattern[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    return re.compile("".join(out) + r"\Z")


def matches(rel: str, patterns: Iterable[str]) -> bool:
    return any(compile_glob(p).match(rel) for p in patterns)


def first_match(rel: str, patterns: Sequence[str]) -> int | None:
    """Index of the first pattern that matches, or None."""
    for i, p in enumerate(patterns):
        if compile_glob(p).match(rel):
            return i
    return None


def walk_files(root: Path, exclude: Iterable[str] = ()) -> Iterator[str]:
    """Workspace-relative POSIX paths of regular files, sorted, without symlinks or excludes."""
    excluded = list(exclude)
    for path in sorted(root.rglob("*")):
        if path.is_symlink() or not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        if not matches(rel, excluded):
            yield rel
