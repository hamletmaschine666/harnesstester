"""Tab completion and the pure picker state."""

from __future__ import annotations

from harnesstester.tui.core import picker
from harnesstester.tui.core.completion import Completion, complete
from harnesstester.tui.core.prompt import Option, PromptKind, PromptSpec, confirm, is_yes
from harnesstester.tui.core.state import Session

from .factories import make_draft, make_facts

SESSION = Session(make_facts(), make_draft())


def texts(found: tuple[Completion, ...]) -> list[str]:
    return [c.text for c in found]


def test_command_names_complete_with_their_summary() -> None:
    found = complete(SESSION, "/r")
    assert texts(found) == ["/run", "/runs", "/report"]
    assert all(c.start == -2 and c.meta for c in found)
    assert complete(SESSION, "plain") == ()
    assert complete(SESSION, "/nope x") == ()


def test_arguments_complete_from_the_facts() -> None:
    assert texts(complete(SESSION, "/set re")) == ["repeats", "results_dir"]
    assert texts(complete(SESSION, "/set profile ")) == ["java-maven", "python-uv"]
    assert texts(complete(SESSION, "/set task ../tasks/sm")) == ["../tasks/smoke-python"]
    assert texts(complete(SESSION, "/set repeats ")) == []
    assert texts(complete(SESSION, "/run --only ")) == [
        "opencode__anthropic-claude-sonnet-5-5",
        "goose__anthropic-claude-sonnet-5-5",
    ]
    assert texts(complete(SESSION, "/run ")) == ["--only"]
    assert texts(complete(SESSION, "/edit ag")) == ["agents"]
    assert texts(complete(SESSION, "/open ")) == [
        "experiments/stock-events-1.yaml",
        "experiments/smoke-python.yaml",
    ]
    assert texts(complete(SESSION, "/report ")) == ["latest", "md", "csv"]
    assert texts(complete(SESSION, "/new ")) == ["--resume"]
    assert texts(complete(SESSION, "/evaluate ")) == ["--missing"]
    assert complete(SESSION, "/show ") == ()
    assert texts(complete(SESSION, "/set repeats")) == []  # exact match is not offered again


OPTIONS = (Option("a", "A"), Option("b", "B"), Option("c", "C"))


def test_single_choice_picker() -> None:
    state = picker.start(PromptSpec(PromptKind.SELECT, "t", OPTIONS, ("b",)))
    assert picker.current(state) == "b"
    assert picker.answer(picker.move(state, 1)) == ("c",)
    assert picker.answer(picker.move(state, 2)) == ("a",)  # wraps
    assert picker.toggle(state) == state


def test_checkbox_picker_and_custom_values() -> None:
    spec = PromptSpec(PromptKind.CHECKBOX, "t", OPTIONS, ("x/kept", "c"), custom="other…")
    state = picker.start(spec)
    assert [o.value for o in state.options] == ["x/kept", "a", "b", "c", picker.CUSTOM]
    assert state.chosen == ("x/kept", "c") and picker.current(state) == "x/kept"
    state = picker.toggle(picker.move(state, 1))
    assert picker.answer(state) == ("x/kept", "a", "c")
    on_custom = picker.move(state, 3)
    assert picker.current(on_custom) == picker.CUSTOM and picker.toggle(on_custom) == on_custom
    added = picker.add_custom(on_custom, "y/new")
    assert picker.answer(added) == ("x/kept", "a", "c", "y/new")
    assert picker.add_custom(added, "y/new") == added and picker.add_custom(added, "") == added


def test_custom_value_in_a_single_choice_picker() -> None:
    spec = PromptSpec(PromptKind.SELECT, "t", (), (), custom="other…")
    state = picker.start(spec)
    assert picker.answer(state) == ()
    assert picker.answer(picker.add_custom(state, "z")) == ("z",)
    empty = picker.start(PromptSpec(PromptKind.SELECT, "t"))
    assert picker.move(empty, 1) == empty and picker.answer(empty) == ()


def test_confirm() -> None:
    spec = confirm("ok?", default_yes=False, note="n")
    assert spec.default == ("no",) and spec.kind is PromptKind.CONFIRM
    assert is_yes(("yes",)) and not is_yes(())
