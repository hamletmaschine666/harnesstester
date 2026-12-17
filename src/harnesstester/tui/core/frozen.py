"""Immutable JSON-like values, so state never holds a list or dict that someone can change."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping

type JsonValue = str | int | float | bool | tuple[JsonValue, ...] | FrozenDict | None


class FrozenDict(Mapping[str, JsonValue]):
    """An insertion-ordered mapping that cannot be changed and can be hashed."""

    __slots__ = ("_items",)

    def __init__(
        self, items: Mapping[str, JsonValue] | Iterable[tuple[str, JsonValue]] = ()
    ) -> None:
        pairs = items.items() if isinstance(items, Mapping) else items
        self._items: tuple[tuple[str, JsonValue], ...] = tuple(pairs)

    def __getitem__(self, key: str) -> JsonValue:
        for k, v in self._items:
            if k == key:
                return v
        raise KeyError(key)

    def __iter__(self) -> Iterator[str]:
        return (k for k, _ in self._items)

    def __len__(self) -> int:
        return len(self._items)

    def __hash__(self) -> int:
        return hash(frozenset(self._items))

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Mapping):
            return NotImplemented
        return dict(self._items) == dict(other.items())

    def __repr__(self) -> str:
        return f"FrozenDict({dict(self._items)!r})"

    def with_item(self, key: str, value: JsonValue) -> FrozenDict:
        """A copy with ``key`` set (kept in place when present, else appended)."""
        if key in self:
            return FrozenDict((k, value if k == key else v) for k, v in self._items)
        return FrozenDict((*self._items, (key, value)))

    def without(self, key: str) -> FrozenDict:
        return FrozenDict((k, v) for k, v in self._items if k != key)


EMPTY = FrozenDict()


def freeze(value: object) -> JsonValue:
    """Plain data (dicts, lists, scalars) as frozen values; other objects become strings."""
    if isinstance(value, Mapping):
        return FrozenDict((str(k), freeze(v)) for k, v in value.items())
    if isinstance(value, list | tuple):
        return tuple(freeze(v) for v in value)
    if value is None or isinstance(value, str | int | float | bool):
        return value
    return str(value)


def freeze_map(value: object) -> FrozenDict:
    frozen = freeze(value)
    return frozen if isinstance(frozen, FrozenDict) else EMPTY


def thaw(value: JsonValue) -> object:
    """Frozen values back to plain dicts and lists (for YAML and JSON)."""
    if isinstance(value, FrozenDict):
        return {k: thaw(v) for k, v in value.items()}
    if isinstance(value, tuple):
        return [thaw(v) for v in value]
    return value
