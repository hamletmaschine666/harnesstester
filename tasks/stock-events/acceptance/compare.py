"""Run the app on every fixture and compare its JSON output with the expected JSON.

Numbers match within 0.01; ``rejected`` is compared in order. Writes {"passed": n, "total": m}.
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any

TOLERANCE = 0.01
TIMEOUT_S = 60


def same(actual: Any, expected: Any, path: str = "$") -> list[str]:
    if isinstance(expected, bool) or expected is None:
        return [] if actual == expected else [f"{path}: expected {expected!r}, got {actual!r}"]
    if isinstance(expected, int | float):
        if isinstance(actual, bool) or not isinstance(actual, int | float):
            return [f"{path}: expected number {expected}, got {actual!r}"]
        return [] if abs(actual - expected) <= TOLERANCE else [f"{path}: {actual} != {expected}"]
    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            return [f"{path}: expected object, got {type(actual).__name__}"]
        problems = []
        if set(actual) != set(expected):
            problems.append(f"{path}: keys {sorted(actual)} != {sorted(expected)}")
        for key in sorted(set(actual) & set(expected)):
            problems += same(actual[key], expected[key], f"{path}.{key}")
        return problems
    if isinstance(expected, list):
        if not isinstance(actual, list) or len(actual) != len(expected):
            return [f"{path}: expected list of {len(expected)}, got {actual!r}"]
        problems = []
        for i, (a, e) in enumerate(zip(actual, expected, strict=True)):
            problems += same(a, e, f"{path}[{i}]")
        return problems
    return [] if actual == expected else [f"{path}: expected {expected!r}, got {actual!r}"]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--fixtures", type=Path, required=True)
    parser.add_argument("--expected", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    app_cmd = shlex.split(os.environ["APP_CMD"])
    passed = total = 0
    for fixture in sorted(args.fixtures.glob("*.jsonl")):
        total += 1
        expected = json.loads((args.expected / f"{fixture.stem}.json").read_text())
        try:
            proc = subprocess.run(
                [*app_cmd, str(fixture)], capture_output=True, text=True, timeout=TIMEOUT_S
            )
            actual = json.loads(proc.stdout)
            problems = same(actual, expected)
        except subprocess.TimeoutExpired:
            problems = ["timeout"]
        except json.JSONDecodeError as exc:
            problems = [f"stdout is not JSON: {exc}"]
        if problems:
            print(f"FAIL {fixture.stem}: " + "; ".join(problems[:5]))
        else:
            passed += 1
            print(f"PASS {fixture.stem}")
    args.out.write_text(json.dumps({"passed": passed, "total": total}) + "\n")
    print(f"{passed}/{total} passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
