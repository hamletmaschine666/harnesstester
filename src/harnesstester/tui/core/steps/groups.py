"""Names for several steps at once, e.g. ``/edit agents``."""

from __future__ import annotations

from types import MappingProxyType

GROUPS = MappingProxyType(
    {
        "agents": ("harnesses", "models", "effort"),
        "run": ("repeats", "concurrency"),
    }
)
