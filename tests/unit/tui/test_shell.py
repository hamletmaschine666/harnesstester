"""The shell: gathering facts, files, performers, the runtime and the terminal Io."""

from __future__ import annotations

import json
from dataclasses import replace
from functools import partial
from io import StringIO
from pathlib import Path

import pytest
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput
from rich.console import Console

from harnesstester.config.yaml_io import load_yaml, write_yaml
from harnesstester.tui.core.actions import (
    Answer,
    Back,
    EndOfInput,
    EvaluationFinished,
    FactsGathered,
    Failed,
    Interrupt,
    Line,
    Loaded,
    Notify,
    RunFinished,
    Saved,
    Validated,
)
from harnesstester.tui.core.display import DiffView, TextBlock, ok
from harnesstester.tui.core.document import fingerprint, from_document
from harnesstester.tui.core.effects import (
    Diff,
    EvaluateRun,
    GatherFacts,
    LoadExperiment,
    Persist,
    Purpose,
    RunExperiment,
    SaveDraft,
    Show,
    Validate,
    WriteReport,
)
from harnesstester.tui.core.frozen import FrozenDict, freeze_map
from harnesstester.tui.core.issues import Severity
from harnesstester.tui.core.prompt import Option, PromptKind, PromptSpec, confirm
from harnesstester.tui.core.state import initial
from harnesstester.tui.shell import gather, yamlfile
from harnesstester.tui.shell.io import ScriptedIo, TerminalIo, scripted_answer
from harnesstester.tui.shell.performers import perform
from harnesstester.tui.shell.persist import Remembered, read_state, write_state
from harnesstester.tui.shell.runtime import drain, run_loop, safely
from harnesstester.tui.views.render import render
from tests.conftest import base_config

from .factories import make_facts
from .shell_support import NOW, make_context, make_sources

FAKE_EVAL = [{"type": "fake", "settings": {"metrics": [{"metric": "m", "value": 1}]}}]
ORACLE = [{"harness": "oracle", "model": "reference"}]


@pytest.fixture
def project(workdir: Path) -> Path:
    task = workdir / "tasks" / "t"
    (task / "solution").mkdir()
    (task / "environment" / "Dockerfile").write_text("# base\nFROM maven:3.9-eclipse-temurin-21\n")
    (workdir / "prompts").mkdir()
    (workdir / "prompts" / "arch_judge.md").write_text("rubric\n")
    return workdir


def write_experiment(root: Path, name: str = "exp", **overrides: object) -> Path:
    path = root / "experiments" / f"{name}.yaml"
    data = base_config(
        **{"name": name, "agents": ORACLE, "evaluators": FAKE_EVAL, "repeats": 1, **overrides}
    )
    write_yaml(data, path)
    return path


# --- gather --------------------------------------------------------------------------------


def test_gather_reads_tasks_profiles_experiments_and_models(project: Path, tmp_path: Path) -> None:
    write_experiment(
        project, evaluators=[{"type": "arch_judge", "settings": {"taxonomy": ["other"]}}]
    )
    (project / "experiments" / "broken.yaml").write_text("- a list\n")
    (project / "experiments" / "unreadable.yaml").write_text("a: [\n")
    prices = tmp_path / "prices.json"
    prices.write_text(
        json.dumps(
            {
                "claude-sonnet-5-5": {
                    "mode": "chat",
                    "litellm_provider": "anthropic",
                    "input_cost_per_token": 2e-6,
                    "output_cost_per_token": 1e-5,
                },
                "openai/gpt-x": {
                    "mode": "chat",
                    "litellm_provider": "openai",
                    "input_cost_per_token": 1e-6,
                    "output_cost_per_token": 2e-6,
                },
                "claude-old-20240101": {
                    "mode": "chat",
                    "litellm_provider": "anthropic",
                    "input_cost_per_token": 1e-6,
                    "output_cost_per_token": 1e-6,
                },
                "gpt-audio": {
                    "mode": "chat",
                    "litellm_provider": "openai",
                    "input_cost_per_token": 1e-6,
                    "output_cost_per_token": 1e-6,
                },
                "embed": {"mode": "embedding", "litellm_provider": "openai"},
                "x": {"mode": "chat", "litellm_provider": "nobody"},
                "free": {"mode": "chat", "litellm_provider": "openai"},
                "sample_spec": "not a model",
            }
        )
    )
    sources = replace(make_sources(project, prices), probes=gather.Probes(docker=lambda: True))
    facts = gather.gather_facts(sources, Remembered(("a/b",)), NOW)
    task = facts.task("t")
    assert (
        task is not None
        and task.ref == "../tasks/t"
        and task.has_solution
        and not task.has_acceptance
    )
    assert task.dockerfile_from == "maven:3.9-eclipse-temurin-21" and task.instruction == "do it\n"
    assert [p.name for p in facts.profiles] == ["java-maven", "python-uv", "typescript-npm"]
    assert [e.name for e in facts.experiments] == ["exp"]
    assert facts.experiments[0].judge_settings == {"taxonomy": ("other",)}
    assert [m.id for m in facts.models] == ["anthropic/claude-sonnet-5-5", "openai/gpt-x"]
    assert facts.models[0].input_per_mtok == pytest.approx(2.0)
    assert facts.keys_present == {"anthropic"} and facts.services.docker
    assert facts.rubric_ref == "../prompts/arch_judge.md" and facts.recent_models == ("a/b",)
    assert facts.experiments_dir == "experiments" and facts.gathered_at == "12:00"


def test_gather_copes_with_missing_folders(tmp_path: Path) -> None:
    facts = gather.gather_facts(make_sources(tmp_path, tmp_path / "none.json"), Remembered(), NOW)
    assert facts.tasks == facts.profiles == facts.experiments == facts.runs == facts.models == ()
    assert facts.rubric_ref is None
    assert gather.first_from(tmp_path / "missing") is None
    assert gather.memory_gb(tmp_path / "missing") == 0.0
    assert gather.machine().cpus >= 1
    assert gather.short(Path("/elsewhere"), tmp_path) == "/elsewhere"


def test_price_table_is_found_without_importing_litellm() -> None:
    found = gather.price_table()
    assert found is None or found.name == gather.PRICE_TABLE


# --- persist and yaml files ----------------------------------------------------------------


def test_state_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "state" / "shell.json"
    assert read_state(path) == Remembered()
    path.parent.mkdir()
    state = Remembered(("a/b",), FrozenDict({"name": "x", "agents": ({"harness": "h"},)}))
    write_state(path, state)
    assert read_state(path) == Remembered(
        ("a/b",), freeze_map({"name": "x", "agents": [{"harness": "h"}]})
    )
    path.write_text("[1]")
    assert read_state(path) == Remembered()
    path.write_text('{"recent_models": "x", "last_draft": {}}')
    assert read_state(path) == Remembered()


def test_save_keeps_comments_and_skips_identical_files(tmp_path: Path) -> None:
    path = tmp_path / "e.yaml"
    path.write_text("# header\nname: e  # the name\nrepeats: 2\nold: 1\n")
    doc = FrozenDict({"name": "e", "repeats": 3, "agents": ({"harness": "oracle"},)})
    assert yamlfile.save(path, doc)
    text = path.read_text()
    assert text.startswith("# header\nname: e  # the name\nrepeats: 3\n") and "old" not in text
    assert "agents:\n- harness: oracle\n" in text
    assert not yamlfile.save(path, doc)
    fresh = tmp_path / "new" / "f.yaml"
    assert yamlfile.save(fresh, FrozenDict({"name": "f"})) and fresh.read_text() == "name: f\n"
    broken = tmp_path / "broken.yaml"
    broken.write_text("a: [\n")
    assert yamlfile.render(broken, FrozenDict({"a": 1})) == "a: 1\n"
    assert yamlfile.current_text(tmp_path / "none") is None


# --- performers ----------------------------------------------------------------------------


def performed(project: Path, effect: object) -> tuple[object, ...]:
    return perform(effect, make_context(project, ScriptedIo([])))  # type: ignore[arg-type]


def test_validate_reports_errors_and_warnings(project: Path) -> None:
    path = str(project / "experiments" / "draft.yaml")
    good = freeze_map(base_config(agents=ORACLE, evaluators=FAKE_EVAL))
    (result,) = performed(project, Validate(good, path, "fp", Purpose.REPORT))
    assert isinstance(result, Validated) and result.fingerprint == "fp"
    assert all(i.severity is Severity.WARNING for i in result.issues)
    bad = good.with_item("repeats", 0).with_item("profile", "nope")
    (result,) = performed(project, Validate(bad, path, "fp", Purpose.STEP, "repeats"))
    assert isinstance(result, Validated) and result.step == "repeats"
    assert {i.path for i in result.issues} >= {"repeats", "profile"}
    (result,) = performed(project, Validate(FrozenDict(), path, "fp", Purpose.QUIET))
    assert isinstance(result, Validated) and result.issues


def test_save_load_and_diff(project: Path) -> None:
    path = project / "experiments" / "new.yaml"
    doc = freeze_map(base_config(name="new"))
    (saved,) = performed(project, SaveDraft(str(path), doc, "fp", (Line("/x"),)))
    assert saved == Saved(str(path), "fp", True, (Line("/x"),))
    (loaded,) = performed(project, LoadExperiment(str(path)))
    assert (
        isinstance(loaded, Loaded) and loaded.path == "experiments/new.yaml" and loaded.data == doc
    )
    (shown,) = performed(project, Diff(str(path), doc.with_item("repeats", 1)))
    assert isinstance(shown, Notify) and isinstance(shown.view, DiffView)
    assert "-repeats: 3" in shown.view.lines and "+repeats: 1" in shown.view.lines
    (failed,) = performed(project, LoadExperiment(str(project / "missing.yaml")))
    assert isinstance(failed, Failed) and "cannot read" in failed.message
    (project / "list.yaml").write_text("- 1\n")
    (failed,) = performed(project, LoadExperiment(str(project / "list.yaml")))
    assert isinstance(failed, Failed) and "not a YAML mapping" in failed.message
    (failed,) = performed(
        project, SaveDraft(str(project / "tasks" / "t" / "instruction.md" / "x"), doc, "fp")
    )
    assert isinstance(failed, Failed) and "cannot write" in failed.message


def test_run_evaluate_report(project: Path) -> None:
    path = write_experiment(project)
    fp = fingerprint(from_document(load_yaml(path).data))
    (changed,) = performed(project, RunExperiment(str(path), "other"))
    assert isinstance(changed, Failed) and "changed since you confirmed" in changed.message
    (done,) = performed(project, RunExperiment(str(path), fp))
    assert isinstance(done, RunFinished) and done.ok and done.run_dir is not None
    assert done.run_dir.startswith("results/exp/") and "1 trials, 0 failed" in done.message
    run_dir = str(project / done.run_dir)
    (evaluated,) = performed(project, EvaluateRun(run_dir, ("fake",), force=True))
    assert (
        isinstance(evaluated, EvaluationFinished)
        and evaluated.ok
        and "1 scores written" in evaluated.message
    )
    (unknown,) = performed(project, EvaluateRun(run_dir, ("nope",), force=True))
    assert isinstance(unknown, Failed)
    text, note = performed(project, WriteReport(run_dir, "md"))
    assert isinstance(text, Notify) and isinstance(text.view, TextBlock) and text.view.markdown
    assert note == Notify(ok(f"wrote {done.run_dir}/report.md"))
    (csv,) = performed(project, WriteReport(run_dir, "csv"))
    assert csv == Notify(ok(f"wrote {done.run_dir}/scores.csv"))
    (bad,) = performed(project, WriteReport(run_dir, "pdf"))
    assert isinstance(bad, Failed)
    (gathered,) = performed(project, GatherFacts(Purpose.REPORT))
    assert isinstance(gathered, FactsGathered) and gathered.facts.runs[0].evaluators == ("fake",)


def test_run_reports_invalid_configs(project: Path) -> None:
    path = write_experiment(project, profile="nope")
    fp = fingerprint(from_document(load_yaml(path).data))
    (failed,) = performed(project, RunExperiment(str(path), fp))
    assert isinstance(failed, Failed) and "profile" in failed.message


def test_show_and_persist(project: Path) -> None:
    io = ScriptedIo([])
    ctx = make_context(project, io)
    assert perform(Show(ok("hello")), ctx) == ()
    assert "✓ hello" in io.text
    (project / "state").mkdir()
    assert perform(Persist(("a/b",), None), ctx) == ()
    assert read_state(ctx.state_file).recent_models == ("a/b",)


# --- runtime -------------------------------------------------------------------------------


def test_failing_performers_do_not_stop_the_shell() -> None:
    def boom(effect: object) -> tuple[()]:
        raise RuntimeError("bad")

    def interrupted(effect: object) -> tuple[()]:
        raise KeyboardInterrupt

    gather_facts = GatherFacts(Purpose.QUIET)
    assert safely(boom, gather_facts) == (Failed("RuntimeError: bad"),)
    assert safely(interrupted, gather_facts) == (Failed("interrupted"),)
    assert safely(boom, Show(ok("x"))) == ()
    session = drain(replace(initial(make_facts()), running=True), (gather_facts,), boom)
    assert not session.running


def run_script(project: Path, *script: str) -> ScriptedIo:
    io = ScriptedIo(script)
    ctx = make_context(project, io)
    facts = gather.gather_facts(ctx.sources, Remembered(), NOW)
    run_loop(initial(facts), io, partial(perform, ctx=ctx))
    return io


def test_new_then_save_end_to_end(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(project)
    io = run_script(
        project,
        "/new",
        "t",
        "",
        "oracle",
        "",
        "",
        "",
        "",
        "yes",
        "back",
        "/quit",
    )
    titles = [spec.title for spec in io.asked]
    assert titles[:2] == ["Task  (1 found in tasks/)", "Profile"] and "Models" not in titles
    saved = load_yaml(project / "experiments" / "t-1.yaml").data
    assert saved["task"] == "../tasks/t" and saved["profile"] == "java-maven"
    assert saved["agents"] == ORACLE and saved["repeats"] == 1
    assert "✓ wrote experiments/t-1.yaml" in io.text
    assert read_state(project / "state" / "shell.json").last_draft is not None


def test_open_set_save_end_to_end(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(project)
    path = write_experiment(project)
    original = path.read_text()
    path.write_text("# keep me\n" + original)
    io = run_script(project, "/open", "", "/set repeats 2", "/save", "/save", "/diff", "/quit")
    text = path.read_text()
    assert text.startswith("# keep me\n") and "repeats: 2" in text
    assert (
        "✓ wrote experiments/exp.yaml" in io.text
        and "experiments/exp.yaml is up to date" in io.text
    )
    assert "the draft equals experiments/exp.yaml" in io.text


def test_run_end_to_end_with_the_fake_executor(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(project)
    write_experiment(project)
    io = run_script(
        project, "/open experiments/exp.yaml", "/run", "", "/runs", "", "/report", "/quit"
    )
    assert "Run 1 trial now?" in [s.title for s in io.asked]
    assert "1 trials, 0 failed, 0 evaluator errors" in io.text
    assert "report.md" in io.text and list((project / "results" / "exp").glob("*/report.md"))


# --- the scripted and the terminal Io ------------------------------------------------------

SELECT = PromptSpec(PromptKind.SELECT, "Pick", (Option("a", "A"), Option("b", "B")), ("a",))
CHECK = PromptSpec(
    PromptKind.CHECKBOX, "Pick", (Option("a", "A"), Option("b", "B")), ("a",), custom="other…"
)


def test_scripted_answers() -> None:
    assert scripted_answer("", SELECT) == Answer(("a",))
    assert scripted_answer("<esc>", SELECT) == Back()
    assert scripted_answer("<c-c>", SELECT) == Interrupt()
    assert scripted_answer("a, b", SELECT) == Answer(("a", "b"))
    io = ScriptedIo([])
    assert io.ask(SELECT) == EndOfInput() and io.read_line(initial(make_facts())) == EndOfInput()


def terminal(keys: str, spec: PromptSpec) -> tuple[object, str]:
    console = Console(record=True, width=80, color_system=None, file=StringIO())
    with create_pipe_input() as pipe:
        pipe.send_text(keys)
        io = TerminalIo(console, pipe_in=pipe, out=DummyOutput())
        return io.ask(spec), console.export_text()


def test_terminal_picker_keys() -> None:
    assert terminal("\r", SELECT)[0] == Answer(("a",))
    answer, echo = terminal("\x1b[B\r", SELECT)
    assert answer == Answer(("b",)) and "Pick → b" in echo
    assert terminal("\x1b[B \r", CHECK)[0] == Answer(("a", "b"))
    assert terminal("\x1b", SELECT)[0] == Back()
    assert terminal("\x03", SELECT)[0] == Interrupt()


def test_terminal_custom_value_text_and_confirm() -> None:
    assert terminal("\x1b[A\rx/new\r\r", CHECK)[0] == Answer(("a", "x/new"))
    text = PromptSpec(PromptKind.TEXT, "Repeats", default=("3",), note="why")
    assert terminal("\r", text)[0] == Answer(("3",))
    assert terminal("\x7f5\r", text)[0] == Answer(("5",))
    assert terminal("\x1b", text)[0] == Back()
    assert terminal("\x03", text)[0] == Interrupt()
    assert terminal("\x1b[B\r", confirm("Go?", default_yes=True))[0] == Answer(("no",))


def test_terminal_reads_lines_with_completion() -> None:
    console = Console(record=True, width=80, color_system=None, file=StringIO())
    session = initial(make_facts())
    with create_pipe_input() as pipe:
        io = TerminalIo(console, pipe_in=pipe, out=DummyOutput())
        pipe.send_text("/help\r")
        assert io.read_line(session) == Line("/help")
        pipe.send_text("\x03")
        assert io.read_line(session) == Interrupt()
        pipe.send_text("\x04")
        assert io.read_line(session) == EndOfInput()
    io.show(render(ok("shown")))
    assert "✓ shown" in console.export_text()


def test_history_file_folder_is_created(tmp_path: Path) -> None:
    io = TerminalIo.with_history_file(Console(file=StringIO()), tmp_path / "s" / "history")
    assert (tmp_path / "s").is_dir() and io.console is not None


def test_try_opens_hello_world_and_runs_it(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(project)
    write_experiment(project, name="hello-world")
    io = run_script(project, "/try", "", "/quit")
    assert "✓ opened experiments/hello-world.yaml" in io.text
    assert "Run 1 trial now?" in [s.title for s in io.asked]
    assert "1 trials, 0 failed, 0 evaluator errors" in io.text
    assert list((project / "results" / "hello-world").iterdir())


def test_try_without_the_experiment_says_so(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(project)
    io = run_script(project, "/try", "/try now", "/quit")
    assert "no hello-world experiment in experiments" in io.text
    assert "usage: /try" in io.text
