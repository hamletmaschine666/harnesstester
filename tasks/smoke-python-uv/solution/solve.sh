#!/usr/bin/env bash
# Reference solution (Harbor oracle agent): a minimal uv project in /app.
set -euo pipefail
cd "${WORKDIR:-/app}"
mkdir -p app tests

cat > pyproject.toml <<'TOML'
[project]
name = "app"
version = "1.0.0"
requires-python = ">=3.12"
dependencies = []

[dependency-groups]
dev = ["pytest>=8"]

[tool.uv]
package = false
TOML

cat > app/__init__.py <<'PY'
"""Adds two integers."""


def add(a: int, b: int) -> int:
    return a + b
PY

cat > app/__main__.py <<'PY'
import sys

from app import add


def main() -> int:
    if len(sys.argv) != 3:
        print("usage: python -m app <a> <b>", file=sys.stderr)
        return 2
    print(add(int(sys.argv[1]), int(sys.argv[2])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
PY

cat > tests/test_add.py <<'PY'
from app import add


def test_adds_two_numbers() -> None:
    assert add(2, 3) == 5


def test_adds_negative_numbers() -> None:
    assert add(-7, 4) == -3
PY
