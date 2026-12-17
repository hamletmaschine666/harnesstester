"""What the shell keeps between sessions: recently used models and the last draft.

One JSON file in the state folder, written atomically. It never holds secrets: drafts name
API key variables, never their values.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from harnesstester.fs import write_text_atomic
from harnesstester.tui.core.frozen import FrozenDict, freeze_map, thaw

STATE_FILE = "shell.json"
HISTORY_FILE = "shell-history"


@dataclass(frozen=True, slots=True)
class Remembered:
    recent_models: tuple[str, ...] = ()
    last_draft: FrozenDict | None = None


def read_state(path: Path) -> Remembered:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return Remembered()
    if not isinstance(data, dict):
        return Remembered()
    models = data.get("recent_models")
    draft = data.get("last_draft")
    return Remembered(
        recent_models=tuple(m for m in models if isinstance(m, str))
        if isinstance(models, list)
        else (),
        last_draft=freeze_map(draft) if isinstance(draft, dict) and draft else None,
    )


def write_state(path: Path, state: Remembered) -> None:
    data = {
        "recent_models": list(state.recent_models),
        "last_draft": thaw(state.last_draft) if state.last_draft is not None else None,
    }
    write_text_atomic(path, json.dumps(data, indent=2) + "\n")
