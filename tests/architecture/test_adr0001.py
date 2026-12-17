"""ADR 0001 rules that ruff, mypy and import-linter cannot check (part of the quality gate).

Each test names the rule it enforces. An exception is added to the allowlist only with the
reason next to it.
"""

from __future__ import annotations

import ast
import dataclasses
import importlib
import inspect
import pkgutil
from collections.abc import Iterator
from pathlib import Path

from pydantic import BaseModel

import harnesstester

PACKAGE_DIR = Path(harnesstester.__file__).parent

HOST_READERS = {
    "compose.py": "the composition root captures the host environment once",
    "judges/client.py": "sets LITELLM_LOCAL_MODEL_COST_MAP before the lazy litellm import",
}
"""R2: modules allowed to touch os.environ, Path.cwd(), Path.home() or os.getuid()."""

DIRECT_WRITERS = {
    "fs.py": "the atomic write helpers themselves",
    "executors/harbor.py": "Harbor's log is the subprocess's stdout, streamed into a file",
}
"""R4: modules allowed to write files without fs.write_text_atomic / write_bytes_atomic."""

HOST_ATTRIBUTES = {("os", "environ"), ("os", "getenv"), ("os", "getuid"), ("os", "getgid")}
HOST_CALLS = {("Path", "cwd"), ("Path", "home")}
WRITE_METHODS = {"write_text", "write_bytes"}


def _modules() -> Iterator[tuple[str, ast.Module]]:
    for path in sorted(PACKAGE_DIR.rglob("*.py")):
        rel = path.relative_to(PACKAGE_DIR).as_posix()
        yield rel, ast.parse(path.read_text(encoding="utf-8"), filename=rel)


def _attribute_pairs(tree: ast.Module) -> Iterator[tuple[int, str, str]]:
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            yield node.lineno, node.value.id, node.attr


def test_r2_only_the_composition_root_reads_the_host() -> None:
    found = [
        f"{rel}:{line} {obj}.{attr}"
        for rel, tree in _modules()
        if rel not in HOST_READERS
        for line, obj, attr in _attribute_pairs(tree)
        if (obj, attr) in HOST_ATTRIBUTES | HOST_CALLS
    ]
    assert not found, "pass host values in from harnesstester.compose instead:\n" + "\n".join(found)


def _is_write_open(node: ast.Call) -> bool:
    """``open(..., "w")`` or ``path.open("w")`` (any mode with w, a or x)."""
    func = node.func
    is_open = (isinstance(func, ast.Name) and func.id == "open") or (
        isinstance(func, ast.Attribute) and func.attr in {"open", "fdopen"}
    )
    modes = [a.value for a in node.args if isinstance(a, ast.Constant)]
    modes += [
        k.value.value
        for k in node.keywords
        if k.arg == "mode" and isinstance(k.value, ast.Constant)
    ]
    return is_open and any(isinstance(m, str) and set(m) & set("wax") for m in modes)


def test_r4_files_are_written_atomically() -> None:
    found = []
    for rel, tree in _modules():
        if rel in DIRECT_WRITERS:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            method = node.func.attr if isinstance(node.func, ast.Attribute) else None
            if method in WRITE_METHODS or _is_write_open(node):
                found.append(f"{rel}:{node.lineno}")
    assert not found, "write through harnesstester.fs instead:\n" + "\n".join(found)


def _own_classes() -> Iterator[type]:
    for info in pkgutil.walk_packages(harnesstester.__path__, "harnesstester."):
        if info.name == "harnesstester.__main__":
            continue
        module = importlib.import_module(info.name)
        for _, cls in inspect.getmembers(module, inspect.isclass):
            if cls.__module__ == module.__name__:
                yield cls


def test_r3_models_and_dataclasses_are_frozen() -> None:
    mutable = [
        f"{cls.__module__}.{cls.__qualname__}"
        for cls in _own_classes()
        if (dataclasses.is_dataclass(cls) and not cls.__dataclass_params__.frozen)  # type: ignore[attr-defined]
        or (issubclass(cls, BaseModel) and not cls.model_config.get("frozen", False))
    ]
    assert not mutable, "add frozen=True:\n" + "\n".join(sorted(mutable))


def test_allowlists_name_existing_modules() -> None:
    for rel in [*HOST_READERS, *DIRECT_WRITERS]:
        assert (PACKAGE_DIR / rel).is_file(), rel


PURE_TERMINAL = ("tui/core/", "tui/views/")
"""Design §5.1: the terminal's core and views decide and render; only tui/shell does I/O."""
IO_MODULES = frozenset(
    {"os", "sys", "io", "subprocess", "shutil", "socket", "pathlib", "tempfile", "threading"}
)
IO_BUILTINS = frozenset({"open", "print", "input"})


def _io_uses(tree: ast.Module) -> Iterator[tuple[int, str]]:
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names = [node.module]
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            names = [node.func.id] if node.func.id in IO_BUILTINS else []
        else:
            names = []
        for name in names:
            if name.split(".")[0] in IO_MODULES | IO_BUILTINS:
                yield node.lineno, name


def test_terminal_core_and_views_do_no_io() -> None:
    found = [
        f"{rel}:{line} {name}"
        for rel, tree in _modules()
        if rel.startswith(PURE_TERMINAL)
        for line, name in _io_uses(tree)
    ]
    assert not found, "move I/O into harnesstester.tui.shell:\n" + "\n".join(found)
