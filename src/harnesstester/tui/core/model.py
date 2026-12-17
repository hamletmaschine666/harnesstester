"""The experiment draft the terminal edits: a typed, frozen mirror of ``ExperimentConfig``.

``None`` means "not set yet"; such fields are left out of the written YAML. Keys the model does
not know, or values of the wrong type, are kept in ``extra`` so validation can report them
instead of the terminal dropping them silently.
"""

from __future__ import annotations

from dataclasses import dataclass

from harnesstester.config.slugs import agent_slug
from harnesstester.tui.core.frozen import EMPTY, FrozenDict

ORACLE = "oracle"
ORACLE_MODEL = "reference"


@dataclass(frozen=True, slots=True)
class AgentDraft:
    harness: str
    model: str
    args: FrozenDict = EMPTY
    env: tuple[str, ...] = ()
    label: str | None = None
    extra: FrozenDict = EMPTY

    @property
    def slug(self) -> str:
        return agent_slug(self.harness, self.model)


@dataclass(frozen=True, slots=True)
class EvaluatorDraft:
    type: str
    name: str | None = None
    settings: FrozenDict = EMPTY
    extra: FrozenDict = EMPTY

    @property
    def instance_name(self) -> str:
        return self.name or self.type


@dataclass(frozen=True, slots=True)
class Draft:
    name: str | None = None
    description: str | None = None
    task: str | None = None
    """Task folder as written in the YAML: relative to the experiment file's folder."""
    profile: str | None = None
    agents: tuple[AgentDraft, ...] = ()
    repeats: int | None = None
    concurrency: int | None = None
    timeout_minutes: int | None = None
    evaluators: tuple[EvaluatorDraft, ...] = ()
    results_dir: str | None = None
    extra: FrozenDict = EMPTY
    source_path: str | None = None
    """The file this draft was loaded from or last saved to."""

    @property
    def is_empty(self) -> bool:
        return self == Draft(source_path=self.source_path)


def task_name(ref: str | None) -> str | None:
    """Folder name of a task reference such as ``../tasks/stock-events``."""
    if not ref:
        return None
    return ref.rstrip("/").rsplit("/", 1)[-1] or None
