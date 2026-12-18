#!/usr/bin/env bash
# Reference solution (Harbor oracle agent): a minimal uv project in /app.
set -euo pipefail
cd "${WORKDIR:-/app}"
mkdir -p app

cat > pyproject.toml <<'TOML'
[project]
name = "app"
version = "1.0.0"
requires-python = ">=3.12"
dependencies = []

[tool.uv]
package = false
TOML

cat > app/__init__.py <<'PY'
"""Says hello."""
PY

cat > app/__main__.py <<'PY'
print("Hello, World!")
PY
