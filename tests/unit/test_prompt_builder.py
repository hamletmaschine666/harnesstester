from __future__ import annotations

from pathlib import Path
from typing import Any

from harnesstester.judges.client import approx_tokens
from harnesstester.judges.prompt_builder import (
    TRUNCATED_MARK,
    BuiltPrompt,
    PromptInputs,
    build_prompt,
)
from tests.conftest import REPO_ROOT

TEMPLATE = (REPO_ROOT / "prompts" / "arch_judge.md").read_text()


def _ws(tmp_path: Path, files: dict[str, str | bytes]) -> Path:
    for rel, content in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            p.write_bytes(content)
        else:
            p.write_text(content)
    return tmp_path


def _build(ws: Path, budget: int = 100_000, **kw: Any) -> BuiltPrompt:
    args: dict[str, Any] = {
        "taxonomy": ["layered", "other"],
        "decisions": ["event_store"],
        "include": ["README.md", "src/main/**", "pom.xml"],
        "exclude": ["target/**"],
        "budget": budget,
        "count": approx_tokens,
    }
    args.update(kw)
    count = args.pop("count")
    return build_prompt(ws, PromptInputs(template=TEMPLATE, **args), count)


def test_tree_files_and_placeholders(tmp_path: Path) -> None:
    ws = _ws(
        tmp_path,
        {
            "src/main/java/a/App.java": "class App { /* ``` fence */ }",
            "src/test/java/a/AppTest.java": "class AppTest {}",
            "pom.xml": "<project/>",
            "README.md": "# Readme",
            "target/app.jar": b"\x00\x01",
        },
    )
    built = _build(ws)
    text = built.text
    for placeholder in ("{taxonomy}", "{decisions}", "{file_tree}", "{files}"):
        assert placeholder not in text
    assert "- layered" in text and "- event_store" in text
    assert "src/test/java/a/AppTest.java" in text  # in the tree...
    assert "class AppTest" not in text  # ...but its content is not included
    assert "target/app.jar" not in text  # excluded
    # priority order: README first, then src/main, then pom.xml
    assert built.included == ["README.md", "src/main/java/a/App.java", "pom.xml"]
    assert "````\nclass App" in text  # longer fence when the file contains ```


def test_never_names_harness_or_model(tmp_path: Path) -> None:
    """FR-EV-ARCH-4: harness files are excluded, so the prompt reveals neither harness nor model."""
    ws = _ws(
        tmp_path,
        {
            "src/main/java/App.java": "class App {}",
            "AGENTS.md": "written by opencode with anthropic/claude-x",
            "src/main/AGENTS.md": "opencode notes",
            ".opencode/config.json": '{"model": "anthropic/claude-x"}',
            ".goose/session.jsonl": "goose",
            ".openhands/state": "openhands",
            ".git/HEAD": "ref: refs/heads/main",
        },
    )
    built = _build(ws, include=["**"])
    text = built.text.lower()
    for name in ("opencode", "goose", "openhands", "claude-x", "agents.md", ".git/"):
        assert name not in text
    assert "src/main/AGENTS.md" in built.excluded


def test_budget_truncates_then_skips(tmp_path: Path) -> None:
    big = "x" * 40_000
    ws = _ws(
        tmp_path,
        {
            "README.md": "r",
            "src/main/A.java": big,
            "src/main/B.java": "class B {}",
            "pom.xml": "<p/>",
        },
    )
    base = _build(ws, include=["README.md"]).tokens
    built = _build(ws, budget=base + 3000)
    assert built.included == ["README.md"]
    assert built.truncated == ["src/main/A.java"]
    assert [s["path"] for s in built.skipped] == ["src/main/B.java", "pom.xml"]
    assert TRUNCATED_MARK.strip() in built.text
    assert built.tokens <= base + 3000
    manifest = built.manifest(base + 3000)
    assert manifest["truncated"] == ["src/main/A.java"]


def test_binary_file_is_skipped(tmp_path: Path) -> None:
    ws = _ws(tmp_path, {"src/main/logo.png": b"\x89PNG\xff\xfe"})
    built = _build(ws)
    assert built.skipped == [{"path": "src/main/logo.png", "reason": "not a UTF-8 text file"}]
