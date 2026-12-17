"""Harness CLI version pins (FR-RUN-10), passed to Harbor as the agent's ``version`` kwarg.

Pinned on 2026-12-10 to the latest releases. ``agents[].args.version`` overrides a pin.
``None`` leaves the choice to Harbor (goose: its "stable" release); the installed version is
recorded in run.json either way.
"""

from __future__ import annotations

HARNESS_VERSIONS: dict[str, str | None] = {
    "opencode": "1.19.6",  # npm opencode-ai
    "openhands": "1.11.0",  # PyPI openhands-ai
    "goose": None,  # GitHub releases were not reachable when pinning; set a tag such as "v1.x.y"
}

SUPPORTED_HARNESSES: frozenset[str] = frozenset({"opencode", "goose", "openhands", "oracle"})
"""Harbor 0.28.0 agent names this tool supports (verified with ``harbor run --help``)."""
