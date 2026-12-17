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


@dataclass(frozen=True, slots=True)
class PromptInputs:
    """Everything the prompt depends on besides the workspace files."""

    template: str
    taxonomy: Sequence[str]
    decisions: Sequence[str]
    include: Sequence[str]
    exclude: Sequence[str]
    budget: int


@dataclass(frozen=True)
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


@dataclass(frozen=True, slots=True)
class Selection:
    visible: tuple[str, ...]
    """Workspace files the judge may see, in walk order (the file tree)."""
    ranked: tuple[str, ...]
    """Visible files matching ``include``, in priority order (the file contents)."""
    excluded: tuple[str, ...]
    """Files ``include`` asked for that the exclusions removed."""


@dataclass(frozen=True, slots=True)
class Fitted:
    blocks: tuple[str, ...]
    included: tuple[str, ...]
    truncated: tuple[str, ...]
    skipped: tuple[dict[str, str], ...]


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


def select_files(paths: Sequence[str], include: Sequence[str], exclude: Sequence[str]) -> Selection:
    exclude_all = [*HARNESS_FILES, *exclude]
    visible = [rel for rel in paths if not matches(rel, exclude_all)]
    shown = set(visible)
    excluded = [r for r in paths if r not in shown and first_match(r, include) is not None]
    ranked = sorted((idx, rel) for rel in visible if (idx := first_match(rel, include)) is not None)
    return Selection(tuple(visible), tuple(rel for _, rel in ranked), tuple(excluded))


def file_tree(visible: Sequence[str]) -> str:
    lines = list(visible[:MAX_TREE_LINES])
    if len(visible) > MAX_TREE_LINES:
        lines.append(f"... ({len(visible) - MAX_TREE_LINES} more files)")
    return "\n".join(lines) or "(empty workspace)"


def truncate_to_fit(rel: str, content: str, remaining: int, count: Counter) -> str | None:
    """A truncated block of ``content`` within ``remaining`` tokens, or ``None``."""
    if remaining < MIN_PARTIAL_TOKENS:
        return None
    cut, tokens = content, count(_file_block(rel, content))
    for _ in range(8):
        cut = cut[: int(len(cut) * remaining / max(tokens, 1) * 0.9)]
        block = _file_block(rel, cut + TRUNCATED_MARK)
        tokens = count(block)
        if tokens <= remaining:
            return block
    return None


def fit_files(sources: Sequence[tuple[str, str | None]], budget: int, count: Counter) -> Fitted:
    """Whole files in priority order while they fit, then one truncated file, then skips.

    ``sources`` pairs a path with its text, or ``None`` when it is not UTF-8 text.
    """
    blocks: list[str] = []
    included: list[str] = []
    truncated: list[str] = []
    skipped: list[dict[str, str]] = []
    remaining = budget
    for rel, content in sources:
        if content is None:
            skipped.append({"path": rel, "reason": "not a UTF-8 text file"})
            continue
        block = _file_block(rel, content)
        tokens = count(block)
        if tokens <= remaining:
            blocks.append(block)
            included.append(rel)
            remaining -= tokens
        elif (partial := truncate_to_fit(rel, content, remaining, count)) is not None:
            blocks.append(partial)
            truncated.append(rel)
            remaining = 0
        else:
            skipped.append({"path": rel, "reason": "token budget"})
    return Fitted(tuple(blocks), tuple(included), tuple(truncated), tuple(skipped))


def compose_prompt(
    inputs: PromptInputs,
    selection: Selection,
    sources: Sequence[tuple[str, str | None]],
    count: Counter,
) -> BuiltPrompt:
    """The prompt from already-read files: pure, so it is tested without a workspace."""
    tree = file_tree(selection.visible)
    tax, dec = _bullets(inputs.taxonomy), _bullets(inputs.decisions)
    frame_tokens = count(_render(inputs.template, tax, dec, tree, ""))
    fitted = fit_files(sources, inputs.budget - frame_tokens, count)
    text = _render(inputs.template, tax, dec, tree, "".join(fitted.blocks))
    return BuiltPrompt(
        text=text,
        tokens=count(text),
        included=list(fitted.included),
        truncated=list(fitted.truncated),
        skipped=list(fitted.skipped),
        excluded=list(selection.excluded),
    )


def read_text_or_none(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return None


def build_prompt(workspace: Path, inputs: PromptInputs, count: Counter) -> BuiltPrompt:
    """Read the workspace, then compose the prompt."""
    selection = select_files(list(walk_files(workspace)), inputs.include, inputs.exclude)
    sources = [(rel, read_text_or_none(workspace / rel)) for rel in selection.ranked]
    return compose_prompt(inputs, selection, sources, count)
