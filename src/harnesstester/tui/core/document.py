"""Draft <-> plain YAML data, and the draft's fingerprint. Pure and deterministic.

Equal drafts give equal documents (canonical key order), so saving twice writes the same bytes.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping

from harnesstester.tui.core.frozen import EMPTY, FrozenDict, JsonValue, freeze, freeze_map, thaw
from harnesstester.tui.core.model import AgentDraft, Draft, EvaluatorDraft

SCALARS: tuple[tuple[str, type], ...] = (
    ("name", str),
    ("description", str),
    ("task", str),
    ("profile", str),
    ("repeats", int),
    ("concurrency", int),
    ("timeout_minutes", int),
    ("results_dir", str),
)
"""Scalar fields in the order they are written."""


def to_document(draft: Draft) -> dict[str, object]:
    """The YAML mapping for a draft: set fields only, canonical order, extra keys last."""
    doc: dict[str, object] = {}
    for field, _ in SCALARS:
        value = getattr(draft, field)
        if value is not None:
            doc[field] = value
    if draft.agents:
        doc["agents"] = [_agent_doc(a) for a in draft.agents]
    if draft.evaluators:
        doc["evaluators"] = [_evaluator_doc(e) for e in draft.evaluators]
    for key, value in draft.extra.items():
        doc.setdefault(key, thaw(value))
    return doc


def _agent_doc(agent: AgentDraft) -> dict[str, object]:
    doc: dict[str, object] = {"harness": agent.harness, "model": agent.model}
    if agent.args:
        doc["args"] = thaw(agent.args)
    if agent.env:
        doc["env"] = list(agent.env)
    if agent.label is not None:
        doc["label"] = agent.label
    doc.update({k: thaw(v) for k, v in agent.extra.items() if k not in doc})
    return doc


def _evaluator_doc(ev: EvaluatorDraft) -> dict[str, object]:
    doc: dict[str, object] = {"type": ev.type}
    if ev.name is not None:
        doc["name"] = ev.name
    if ev.settings:
        doc["settings"] = thaw(ev.settings)
    doc.update({k: thaw(v) for k, v in ev.extra.items() if k not in doc})
    return doc


def fingerprint(draft: Draft) -> str:
    """Stable hash of the draft's document (``source_path`` is not part of it)."""
    text = json.dumps(to_document(draft), sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def from_document(data: Mapping[str, object], source_path: str | None = None) -> Draft:
    """A draft from loaded YAML data. Values of the wrong shape go to ``extra``."""
    parsed: dict[str, object] = {}
    extra: dict[str, JsonValue] = {}
    for key, value in data.items():
        parse = _PARSERS.get(key)
        result = parse(value) if parse is not None else None
        if result is None:
            extra[key] = freeze(value)
        else:
            parsed[key] = result
    return Draft(
        name=_str(parsed.get("name")),
        description=_str(parsed.get("description")),
        task=_str(parsed.get("task")),
        profile=_str(parsed.get("profile")),
        agents=tuple(a for a in _seq(parsed.get("agents")) if isinstance(a, AgentDraft)),
        repeats=_int(parsed.get("repeats")),
        concurrency=_int(parsed.get("concurrency")),
        timeout_minutes=_int(parsed.get("timeout_minutes")),
        evaluators=tuple(
            e for e in _seq(parsed.get("evaluators")) if isinstance(e, EvaluatorDraft)
        ),
        results_dir=_str(parsed.get("results_dir")),
        extra=FrozenDict(extra),
        source_path=source_path,
    )


def _str(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _int(value: object) -> int | None:
    return value if isinstance(value, int) else None


def _seq(value: object) -> tuple[object, ...]:
    return value if isinstance(value, tuple) else ()


def _scalar(kind: type) -> Callable[[object], object | None]:
    def parse(value: object) -> object | None:
        if isinstance(value, bool) or not isinstance(value, kind):
            return None
        return value

    return parse


def _agents(value: object) -> tuple[AgentDraft, ...] | None:
    if not isinstance(value, list | tuple) or not value:
        return None
    parsed = [_agent(item) for item in value]
    agents = tuple(a for a in parsed if a is not None)
    return agents if len(agents) == len(parsed) else None


def _agent(item: object) -> AgentDraft | None:
    if not isinstance(item, Mapping):
        return None
    harness, model = item.get("harness"), item.get("model")
    env, label, args = item.get("env", []), item.get("label"), item.get("args", {})
    if not (isinstance(harness, str) and isinstance(model, str)):
        return None
    if not (_is_str_list(env) and isinstance(args, Mapping)):
        return None
    if not isinstance(label, str | None):
        return None
    known = {"harness", "model", "args", "env", "label"}
    rest = FrozenDict((str(k), freeze(v)) for k, v in item.items() if k not in known)
    return AgentDraft(harness, model, freeze_map(args), tuple(str(e) for e in env), label, rest)


def _evaluators(value: object) -> tuple[EvaluatorDraft, ...] | None:
    if not isinstance(value, list | tuple):
        return None
    parsed = [_evaluator(item) for item in value]
    evaluators = tuple(e for e in parsed if e is not None)
    return evaluators if len(evaluators) == len(parsed) else None


def _evaluator(item: object) -> EvaluatorDraft | None:
    if not isinstance(item, Mapping):
        return None
    ev_type, name, settings = item.get("type"), item.get("name"), item.get("settings", {})
    if not isinstance(ev_type, str) or not isinstance(name, str | None):
        return None
    if not isinstance(settings, Mapping):
        return None
    rest = FrozenDict(
        (str(k), freeze(v)) for k, v in item.items() if k not in {"type", "name", "settings"}
    )
    return EvaluatorDraft(ev_type, name, freeze_map(settings), rest)


def _is_str_list(value: object) -> bool:
    return isinstance(value, list | tuple) and all(isinstance(v, str) for v in value)


_PARSERS: dict[str, Callable[[object], object | None]] = {
    **{field: _scalar(kind) for field, kind in SCALARS},
    "agents": _agents,
    "evaluators": _evaluators,
}

__all__ = ["EMPTY", "SCALARS", "fingerprint", "from_document", "to_document"]
