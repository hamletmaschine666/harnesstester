"""Edit operations on a draft (design §5.3). Each op states the target value, never a delta,
so ``apply(apply(d, op), op) == apply(d, op)`` and replaying ops is deterministic."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace

from harnesstester.tui.core.document import SCALARS
from harnesstester.tui.core.frozen import FrozenDict
from harnesstester.tui.core.model import AgentDraft, Draft, EvaluatorDraft

type Scalar = str | int | None

SCALAR_FIELDS = frozenset(name for name, _ in SCALARS)


@dataclass(frozen=True, slots=True)
class SetField:
    field: str
    """One of ``SCALAR_FIELDS``."""
    value: Scalar


@dataclass(frozen=True, slots=True)
class SetAgents:
    agents: tuple[AgentDraft, ...]


@dataclass(frozen=True, slots=True)
class SetEvaluators:
    evaluators: tuple[EvaluatorDraft, ...]


@dataclass(frozen=True, slots=True)
class SetEvaluatorSettings:
    name: str
    """Instance name of the evaluator."""
    settings: FrozenDict


@dataclass(frozen=True, slots=True)
class LoadDraft:
    draft: Draft


type Op = SetField | SetAgents | SetEvaluators | SetEvaluatorSettings | LoadDraft


def apply(draft: Draft, op: Op) -> Draft:
    match op:
        case SetField():
            return _set_field(draft, op)
        case SetAgents():
            return replace(draft, agents=op.agents)
        case SetEvaluators():
            return replace(draft, evaluators=op.evaluators)
        case SetEvaluatorSettings():
            return _set_settings(draft, op)
        case LoadDraft():
            return op.draft


def apply_all(draft: Draft, ops: tuple[Op, ...]) -> Draft:
    for op in ops:
        draft = apply(draft, op)
    return draft


def _text(value: Scalar) -> str | None:
    return None if value is None else str(value)


def _count(value: Scalar) -> int | None:
    return value if isinstance(value, int) else None


_SETTERS: dict[str, Callable[[Draft, Scalar], Draft]] = {
    "name": lambda d, v: replace(d, name=_text(v)),
    "description": lambda d, v: replace(d, description=_text(v)),
    "task": lambda d, v: replace(d, task=_text(v)),
    "profile": lambda d, v: replace(d, profile=_text(v)),
    "repeats": lambda d, v: replace(d, repeats=_count(v)),
    "concurrency": lambda d, v: replace(d, concurrency=_count(v)),
    "timeout_minutes": lambda d, v: replace(d, timeout_minutes=_count(v)),
    "results_dir": lambda d, v: replace(d, results_dir=_text(v)),
}


def _set_field(draft: Draft, op: SetField) -> Draft:
    setter = _SETTERS.get(op.field)
    if setter is None:
        raise ValueError(f"unknown field '{op.field}'")
    return setter(draft, op.value)


def _set_settings(draft: Draft, op: SetEvaluatorSettings) -> Draft:
    evaluators = tuple(
        replace(ev, settings=op.settings) if ev.instance_name == op.name else ev
        for ev in draft.evaluators
    )
    return replace(draft, evaluators=evaluators)
