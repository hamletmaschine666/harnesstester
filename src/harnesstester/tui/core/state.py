"""The session: the whole state of the terminal, one frozen value (design §5.2)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from harnesstester.tui.core.document import fingerprint, to_document
from harnesstester.tui.core.facts import Facts
from harnesstester.tui.core.frozen import FrozenDict, freeze_map
from harnesstester.tui.core.issues import Issue
from harnesstester.tui.core.model import Draft
from harnesstester.tui.core.wizard import WizardState

if TYPE_CHECKING:
    from harnesstester.tui.core.pending import Pending


@dataclass(frozen=True, slots=True)
class Session:
    facts: Facts
    draft: Draft = field(default_factory=Draft)
    saved: str | None = None
    """Fingerprint of the draft as it is on disk (``None``: never saved)."""
    wizard: WizardState | None = None
    issues: tuple[Issue, ...] = ()
    validated: str | None = None
    """Fingerprint of the draft that ``issues`` belong to."""
    pending: Pending | None = None
    selected_run: str | None = None
    running: bool = False
    done: bool = False


def initial(facts: Facts) -> Session:
    return Session(facts)


def document(session: Session) -> FrozenDict:
    return freeze_map(to_document(session.draft))


def current_fingerprint(session: Session) -> str:
    return fingerprint(session.draft)


def is_dirty(session: Session) -> bool:
    """Unsaved changes worth keeping (an empty new draft is not)."""
    if session.draft.is_empty and session.saved is None:
        return False
    return current_fingerprint(session) != session.saved


def default_path(facts: Facts, name: str) -> str:
    return f"{facts.experiments_dir.rstrip('/')}/{name}.yaml"


def save_path(session: Session) -> str | None:
    """The file the draft is saved to: where it came from, else ``<experiments>/<name>.yaml``."""
    if session.draft.source_path:
        return session.draft.source_path
    return default_path(session.facts, session.draft.name) if session.draft.name else None


def check_path(session: Session) -> str:
    """Where relative paths in the draft resolve, saved or not."""
    return save_path(session) or default_path(session.facts, "draft")


def issues_are_current(session: Session) -> bool:
    return session.validated == current_fingerprint(session)
