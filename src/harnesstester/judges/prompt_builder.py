"""Builds the architecture-judge prompt from a workspace (FR-EV-ARCH-3/4).

Order: rubric (with taxonomy and checklist), file tree, then file contents in ``include`` priority
order until the token budget is spent. Harness-specific files never reach the judge, so the
prompt does not reveal which harness or model wrote the code.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from harnesstester.globs import first_match, matches, walk_files

HARNESS_FILES = [
    "AGENTS.md",
    "**/AGENTS.md",
    "CLAUDE.md",
    ".goosehints",
    ".opencode/**",
    ".goose/**",
    ".openhands/**",
    ".claude/**",
    ".git/**",
]
"""Always excluded from the judge input (they stay in the workspace)."""

MAX_TREE_LINES = 1000
MIN_PARTIAL_TOKENS = 256
"""A file is truncated to fit only if at least this many tokens remain; else it is skipped."""
TRUNCATED_MARK = "\n... [truncated by harnesstester: token budget reached]\n"

PLACEHOLDERS = ("{taxonomy}", "{decisions}", "{file_tree}", "{files}")

Counter = Callable[[str], int]


@dataclass
class BuiltPrompt:
    text: str
    tokens: int
    included: list[str] = field(default_factory=list)
    truncated: list[str] = field(default_factory=list)
    skipped: list[dict[str, str]] = field(default_factory=list)
    excluded: list[str] = field(default_factory=list)

    def manifest(self, budget: int) -> dict[str, Any]:
        return {
            "token_budget": budget,
            "prompt_tokens": self.tokens,
            "included": self.included,
            "truncated": self.truncated,
            "skipped": self.skipped,
            "excluded": self.excluded,
        }


def _bullets(values: Sequence[str]) -> str:
    return "\n".join(f"- {v}" for v in values) if values else "- (none)"


def _fence(text: str) -> str:
    ticks = "```"
    while ticks in text:
        ticks += "`"
    return ticks


def _file_block(rel: str, content: str) -> str:
    fence = _fence(content)
    return f"### {rel}\n{fence}\n{content.rstrip()}\n{fence}\n\n"


def _render(template: str, taxonomy: str, decisions: str, tree: str, files: str) -> str:
    text = template.replace("{taxonomy}", taxonomy).replace("{decisions}", decisions)
    text = text.replace("{file_tree}", tree)
    if "{files}" in text:
        return text.replace("{files}", files)
    return f"{text}\n\n## Files\n\n{files}"


def build_prompt(
    workspace: Path,
    template: str,
    *,
    taxonomy: Sequence[str],
    decisions: Sequence[str],
    include: Sequence[str],
    exclude: Sequence[str],
    budget: int,
    count: Counter,
) -> BuiltPrompt:
    exclude_all = [*HARNESS_FILES, *exclude]
    every = list(walk_files(workspace))
    visible = [rel for rel in every if not matches(rel, exclude_all)]
    shown = set(visible)
    excluded = [r for r in every if r not in shown and first_match(r, include) is not None]

    tree_lines = visible[:MAX_TREE_LINES]
    if len(visible) > MAX_TREE_LINES:
        tree_lines.append(f"... ({len(visible) - MAX_TREE_LINES} more files)")
    tree = "\n".join(tree_lines) or "(empty workspace)"
    tax, dec = _bullets(taxonomy), _bullets(decisions)

    ranked = sorted(
        ((idx, rel) for rel in visible if (idx := first_match(rel, include)) is not None),
    )
    result = BuiltPrompt(text="", tokens=0, excluded=excluded)
    remaining = budget - count(_render(template, tax, dec, tree, ""))
    blocks: list[str] = []
    for _, rel in ranked:
        try:
            content = (workspace / rel).read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            result.skipped.append({"path": rel, "reason": "not a UTF-8 text file"})
            continue
        block = _file_block(rel, content)
        tokens = count(block)
        if tokens <= remaining:
            blocks.append(block)
            result.included.append(rel)
            remaining -= tokens
            continue
        if remaining >= MIN_PARTIAL_TOKENS:
            cut = content
            for _ in range(8):
                cut = cut[: int(len(cut) * remaining / max(tokens, 1) * 0.9)]
                block = _file_block(rel, cut + TRUNCATED_MARK)
                tokens = count(block)
                if tokens <= remaining:
                    break
            if tokens <= remaining:
                blocks.append(block)
                result.truncated.append(rel)
                remaining = 0
                continue
        result.skipped.append({"path": rel, "reason": "token budget"})
    result.text = _render(template, tax, dec, tree, "".join(blocks))
    result.tokens = count(result.text)
    return result
