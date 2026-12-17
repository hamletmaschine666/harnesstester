"""Terminal input and output behind one small protocol (design §5.8).

``TerminalIo`` reads with prompt_toolkit (history, completion, inline pickers) and prints with
rich. ``ScriptedIo`` replays a script and records the output, for tests and demos.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Iterable, Sequence
from io import StringIO
from pathlib import Path
from types import MappingProxyType
from typing import Protocol

from prompt_toolkit import PromptSession
from prompt_toolkit.application import Application
from prompt_toolkit.completion import CompleteEvent, Completer, Completion
from prompt_toolkit.document import Document
from prompt_toolkit.formatted_text import FormattedText
from prompt_toolkit.history import FileHistory, History, InMemoryHistory
from prompt_toolkit.input import Input
from prompt_toolkit.key_binding import KeyBindings, KeyPressEvent
from prompt_toolkit.layout import HSplit, Layout, Window
from prompt_toolkit.layout.controls import FormattedTextControl
from prompt_toolkit.output import Output
from rich.console import Console, RenderableType

from harnesstester.tui.core import picker
from harnesstester.tui.core.actions import Action, Answer, Back, EndOfInput, Interrupt, Line
from harnesstester.tui.core.completion import complete
from harnesstester.tui.core.prompt import NO, YES, Option, PromptKind, PromptSpec
from harnesstester.tui.core.prompts import toolbar
from harnesstester.tui.core.state import Session
from harnesstester.tui.views.picker import lines

ESC = "<esc>"
CTRL_C = "<c-c>"
CUSTOM_PROMPT = "value: "


class Io(Protocol):
    console: Console

    def read_line(self, session: Session) -> Action: ...

    def ask(self, spec: PromptSpec) -> Action: ...

    def show(self, renderable: RenderableType) -> None: ...


# --- terminal ------------------------------------------------------------------------------


class SessionCompleter(Completer):
    """prompt_toolkit's view of ``core.completion.complete`` for one session snapshot."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get_completions(self, document: Document, event: CompleteEvent) -> Iterable[Completion]:
        for found in complete(self._session, document.text_before_cursor):
            yield Completion(found.text, start_position=found.start, display_meta=found.meta)


class PickerRun:
    """One picker on screen: holds the current ``PickerState`` while keys replace it."""

    def __init__(self, spec: PromptSpec, state: picker.PickerState) -> None:
        self.spec = spec
        self.state = state

    def bindings(self) -> KeyBindings:
        kb = KeyBindings()
        moves: dict[str, Callable[[picker.PickerState], picker.PickerState]] = {
            "up": lambda s: picker.move(s, -1),
            "down": lambda s: picker.move(s, 1),
            "space": picker.toggle,
        }
        for key, change in moves.items():
            kb.add(key)(self._changer(change))
        kb.add("enter")(self._enter)
        kb.add("escape", eager=True)(lambda e: e.app.exit(result=Back()))
        kb.add("c-c")(lambda e: e.app.exit(result=Interrupt()))
        return kb

    def _changer(
        self, change: Callable[[picker.PickerState], picker.PickerState]
    ) -> Callable[[KeyPressEvent], None]:
        def handle(event: KeyPressEvent) -> None:
            self.state = change(self.state)

        return handle

    def _enter(self, event: KeyPressEvent) -> None:
        if picker.current(self.state) == picker.CUSTOM:
            event.app.exit(result=None)
        else:
            event.app.exit(result=Answer(picker.answer(self.state)))

    def application(self, pipe_in: Input | None, out: Output | None) -> Application[Action | None]:
        control = FormattedTextControl(
            lambda: FormattedText(lines(self.spec, self.state)), show_cursor=False
        )
        window = Window(control, dont_extend_height=True)
        return Application(
            layout=Layout(HSplit([window])),
            key_bindings=self.bindings(),
            full_screen=False,
            erase_when_done=True,
            input=pipe_in,
            output=out,
        )


def as_select(spec: PromptSpec) -> PromptSpec:
    """A yes/no question drawn as a two-row picker."""
    options = (Option(YES, "yes"), Option(NO, "no"))
    return PromptSpec(PromptKind.SELECT, spec.title, options, spec.default, spec.note)


class TerminalIo:
    def __init__(
        self,
        console: Console,
        history: History | None = None,
        pipe_in: Input | None = None,
        out: Output | None = None,
    ) -> None:
        self.console = console
        self._in, self._out = pipe_in, out
        self._lines: PromptSession[str] = PromptSession(
            history=history or InMemoryHistory(), input=pipe_in, output=out
        )

    @classmethod
    def with_history_file(cls, console: Console, path: Path) -> TerminalIo:
        path.parent.mkdir(parents=True, exist_ok=True)
        return cls(console, FileHistory(str(path)))

    def read_line(self, session: Session) -> Action:
        try:
            text = self._lines.prompt(
                "> ",
                completer=SessionCompleter(session),
                complete_while_typing=True,
                bottom_toolbar=toolbar(session),
            )
        except KeyboardInterrupt:
            return Interrupt()
        except EOFError:
            return EndOfInput()
        return Line(text)

    def ask(self, spec: PromptSpec) -> Action:
        asker = ASKERS[spec.kind]
        action = asker(self, spec)
        if isinstance(action, Answer):
            self.console.print(f"[bold]{spec.title}[/] → {', '.join(action.values) or '-'}")
        return action

    def show(self, renderable: RenderableType) -> None:
        self.console.print(renderable)

    def pick(self, spec: PromptSpec) -> Action:
        run = PickerRun(spec, picker.start(spec))
        while True:
            result = run.application(self._in, self._out).run()
            if result is not None:
                return result
            typed = self._text(CUSTOM_PROMPT, "")
            if isinstance(typed, str):
                run.state = picker.add_custom(run.state, typed.strip())

    def confirm(self, spec: PromptSpec) -> Action:
        return self.pick(as_select(spec))

    def text(self, spec: PromptSpec) -> Action:
        note = f" ({spec.note})" if spec.note else ""
        typed = self._text(f"{spec.title}{note}: ", spec.default[0] if spec.default else "")
        return Answer((typed,)) if isinstance(typed, str) else typed

    def _text(self, message: str, default: str) -> str | Action:
        kb = KeyBindings()
        kb.add("escape", eager=True)(lambda e: e.app.exit(exception=_EscapedError()))
        asker: PromptSession[str] = PromptSession(input=self._in, output=self._out)
        try:
            return asker.prompt(message, default=default, key_bindings=kb)
        except _EscapedError:
            return Back()
        except (KeyboardInterrupt, EOFError):
            return Interrupt()


class _EscapedError(Exception):
    """Esc in a text prompt."""


ASKERS: MappingProxyType[PromptKind, Callable[[TerminalIo, PromptSpec], Action]] = MappingProxyType(
    {
        PromptKind.SELECT: TerminalIo.pick,
        PromptKind.CHECKBOX: TerminalIo.pick,
        PromptKind.CONFIRM: TerminalIo.confirm,
        PromptKind.TEXT: TerminalIo.text,
    }
)


# --- scripted ------------------------------------------------------------------------------


def scripted_answer(token: str, spec: PromptSpec) -> Action:
    """``""`` takes the default, ``<esc>``/``<c-c>`` are the keys, else comma-separated values."""
    if token == ESC:
        return Back()
    if token == CTRL_C:
        return Interrupt()
    if token == "":
        return Answer(spec.default)
    return Answer(tuple(v.strip() for v in token.split(",")))


class ScriptedIo:
    def __init__(self, script: Sequence[str], width: int = 120) -> None:
        self.console = Console(
            file=StringIO(), record=True, width=width, color_system=None, force_terminal=False
        )
        self._script = deque(script)
        self.asked: list[PromptSpec] = []

    def read_line(self, session: Session) -> Action:
        return Line(self._script.popleft()) if self._script else EndOfInput()

    def ask(self, spec: PromptSpec) -> Action:
        self.asked.append(spec)
        if not self._script:
            return EndOfInput()
        return scripted_answer(self._script.popleft(), spec)

    def show(self, renderable: RenderableType) -> None:
        self.console.print(renderable)

    @property
    def text(self) -> str:
        return self.console.export_text(clear=False)
