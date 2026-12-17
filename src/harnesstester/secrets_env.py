"""Environment variables and secrets (spec 2.5, FR-RUN-8, NFR-3).

Values come from the process environment or a gitignored ``.env`` file; the process
environment wins. Values are only ever handed to child processes, never written to results.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable, Mapping
from pathlib import Path

from harnesstester.fs import write_bytes_atomic

ENV_FILE_VAR = "HARNESSTESTER_ENV_FILE"
SECRET_NAME = re.compile(r"(_API_KEY|_TOKEN|_SECRET|_PASSWORD)$|^SONAR_TOKEN$")
MIN_SECRET_LEN = 8
"""Shorter values are not masked: they would corrupt ordinary text."""


def load_dotenv(path: Path) -> dict[str, str]:
    """Parse KEY=VALUE lines; ignores comments, blank lines and an ``export`` prefix."""
    if not path.is_file():
        return {}
    out: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.removeprefix("export ").partition("=")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        out[key.strip()] = value
    return out


def default_env_file() -> Path:
    return Path(os.environ.get(ENV_FILE_VAR, ".env"))


def merged_environ(
    environ: Mapping[str, str] | None = None, env_file: Path | None = None
) -> dict[str, str]:
    """``.env`` values overlaid by the real environment."""
    base = load_dotenv(env_file or default_env_file())
    base.update(environ if environ is not None else os.environ)
    return base


def secret_values(names: Iterable[str], environ: Mapping[str, str]) -> set[str]:
    """Values to mask: the named variables plus every secret-looking variable."""
    wanted = set(names) | {k for k in environ if SECRET_NAME.search(k)}
    return {v for k in wanted if len(v := environ.get(k, "")) >= MIN_SECRET_LEN}


MAX_MASK_BYTES = 50 * 1024 * 1024


def _text_files(root: Path) -> Iterable[Path]:
    for path in root.rglob("*"):
        if path.is_file() and not path.is_symlink() and path.stat().st_size <= MAX_MASK_BYTES:
            yield path


def mask_tree(root: Path, values: set[str], placeholder: str = "***") -> int:
    """Replace every secret value in text files under ``root``; returns files changed."""
    if not values or not root.exists():
        return 0
    changed = 0
    encoded = [(v.encode(), placeholder.encode()) for v in values]
    for path in _text_files(root):
        data = path.read_bytes()
        new = data
        for value, ph in encoded:
            new = new.replace(value, ph)
        if new != data:
            write_bytes_atomic(path, new)
            changed += 1
    return changed


def find_secrets(root: Path, values: set[str]) -> list[Path]:
    """Files under ``root`` that still contain a secret value (AC-M1-5 self-check)."""
    if not values or not root.exists():
        return []
    encoded = [v.encode() for v in values]
    return [p for p in _text_files(root) if any(v in p.read_bytes() for v in encoded)]
