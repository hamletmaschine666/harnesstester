"""Evaluator registry keyed by ``type`` (FR-EVAL-2).

Adding an evaluator = one new module with a ``@register``-decorated class, plus one import
line in ``harnesstester/evaluators/__init__.py``.
"""

from __future__ import annotations

from harnesstester.evaluators.base import Evaluator

_REGISTRY: dict[str, type[Evaluator]] = {}


class UnknownEvaluatorError(KeyError):
    pass


def register[E: type[Evaluator]](cls: E) -> E:
    key = cls.type
    existing = _REGISTRY.get(key)
    if existing is not None and existing is not cls:
        raise ValueError(f"evaluator type '{key}' is already registered by {existing.__name__}")
    _REGISTRY[key] = cls
    return cls


def get(evaluator_type: str) -> type[Evaluator]:
    try:
        return _REGISTRY[evaluator_type]
    except KeyError:
        raise UnknownEvaluatorError(evaluator_type) from None


def known_types() -> list[str]:
    return sorted(_REGISTRY)


def unregister(evaluator_type: str) -> None:
    """For tests."""
    _REGISTRY.pop(evaluator_type, None)
