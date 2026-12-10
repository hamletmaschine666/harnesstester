"""harnesstester: run one coding task across agent harnesses x models and score the results."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("harnesstester")
except PackageNotFoundError:  # pragma: no cover - only when run from a bare source tree
    __version__ = "0.0.0"

__all__ = ["__version__"]
