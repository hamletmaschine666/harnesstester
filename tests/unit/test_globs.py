from __future__ import annotations

import pytest

from harnesstester.globs import first_match, matches


@pytest.mark.parametrize(
    ("pattern", "path", "expected"),
    [
        ("src/main/**", "src/main/java/a/B.java", True),
        ("src/main/**", "src/test/java/A.java", False),
        ("pom.xml", "pom.xml", True),
        ("pom.xml", "sub/pom.xml", False),
        ("**/__pycache__/**", "app/__pycache__/x.pyc", True),
        ("**/__pycache__/**", "__pycache__/x.pyc", True),
        ("**/AGENTS.md", "AGENTS.md", True),
        ("**/AGENTS.md", "a/b/AGENTS.md", True),
        ("*.md", "docs/a.md", False),
        ("src/*.ts", "src/a.ts", True),
        ("src/*.ts", "src/x/a.ts", False),
        ("a?c", "abc", True),
        ("a.b", "axb", False),  # dots are literal
    ],
)
def test_glob(pattern: str, path: str, expected: bool) -> None:
    assert matches(path, [pattern]) is expected


def test_first_match_gives_priority() -> None:
    patterns = ["README.md", "src/**", "**"]
    assert first_match("src/A.java", patterns) == 1
    assert first_match("README.md", patterns) == 0
    assert first_match("x", ["y"]) is None
