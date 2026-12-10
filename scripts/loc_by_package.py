"""Lines of code per source package, for the `command` evaluator.

Usage: python loc_by_package.py <workspace>

Counts non-blank lines of production source files (tests, build output and dependencies are
left out) and groups them by package: the directory below the source root, dotted
(`src/main/java/com/acme/Foo.java` -> `com.acme`). Prints a JSON list of scores as the last
line: `loc_total`, `loc_packages` and one `loc.<package>` per package.
Standard library only, so it runs in a plain `python:3.12-slim` image.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

EXTENSIONS = {".java", ".kt", ".ts", ".tsx", ".js", ".mjs", ".py", ".go", ".cs"}
SKIP_DIRS = {
    "target",
    "build",
    "dist",
    "out",
    "node_modules",
    "coverage",
    "reports",
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    ".gradle",
    ".idea",
    "test",
    "tests",
    "__tests__",
    "spec",
}
SOURCE_ROOTS = ["src/main/java", "src/main/kotlin", "src", "app", "lib"]


def is_test_file(name: str) -> bool:
    stem = name.split(".")[0]
    return (
        stem.startswith("test_")
        or stem.endswith(("Test", "Tests", "_test", "IT"))
        or ".test." in name
        or ".spec." in name
    )


def package_of(rel: Path) -> str:
    parts = rel.parts
    for root in SOURCE_ROOTS:
        root_parts = Path(root).parts
        if parts[: len(root_parts)] == root_parts and len(parts) > len(root_parts):
            pkg = parts[len(root_parts) : -1]
            return ".".join(pkg) or "(root)"
    return ".".join(parts[:-1]) or "(root)"


def count(workspace: Path) -> Counter[str]:
    loc: Counter[str] = Counter()
    for path in sorted(workspace.rglob("*")):
        rel = path.relative_to(workspace)
        if path.is_symlink() or not path.is_file() or path.suffix not in EXTENSIONS:
            continue
        if any(part in SKIP_DIRS or part.startswith(".") for part in rel.parts[:-1]):
            continue
        if is_test_file(path.name):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        loc[package_of(rel)] += sum(1 for line in text.splitlines() if line.strip())
    return loc


def main() -> None:
    workspace = Path(sys.argv[1] if len(sys.argv) > 1 else ".")
    loc = count(workspace)
    scores = [
        {"metric": "loc_total", "value": sum(loc.values())},
        {"metric": "loc_packages", "value": len(loc)},
        *({"metric": f"loc.{pkg}", "value": n} for pkg, n in sorted(loc.items())),
    ]
    print(json.dumps(scores))


if __name__ == "__main__":
    main()
