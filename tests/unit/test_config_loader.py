from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from harnesstester.errors import ConfigError, FieldError
from harnesstester.loading.experiment import load_experiment
from tests.conftest import EXAMPLE_CONFIG, REPO_ROOT

MakeConfig = Callable[..., Path]


def _errors(path: Path) -> list[FieldError]:
    with pytest.raises(ConfigError) as exc:
        load_experiment(path)
    return exc.value.errors


def _by_path(errors: list[FieldError]) -> dict[str, FieldError]:
    return {e.path: e for e in errors}


def test_ac_m0_1_example_config_validates() -> None:
    loaded = load_experiment(EXAMPLE_CONFIG)
    assert loaded.config.name == "stock-events-m1"
    assert loaded.profile.name == "java-maven"
    assert loaded.config.task == (REPO_ROOT / "tasks" / "stock-events").resolve()
    assert set(loaded.settings) == {
        "build_test",
        "acceptance",
        "arch_rules",
        "trajectory_stats",
        "arch_judge",
        "sonarqube",
        "loc_by_package",
    }


def test_ac_m0_2_repeats_zero_and_unknown_evaluator(make_config: MakeConfig) -> None:
    path = make_config(repeats=0, evaluators=[{"type": "build_test"}, {"type": "no_such"}])
    errors = _by_path(_errors(path))
    assert "repeats" in errors
    assert "evaluators.1.type" in errors
    assert "unknown evaluator type 'no_such'" in errors["evaluators.1.type"].message
    assert errors["repeats"].file == path
    assert errors["repeats"].line is not None


def test_ac_m0_6_unknown_profile(make_config: MakeConfig) -> None:
    errors = _by_path(_errors(make_config(profile="cobol-ant")))
    assert "profile" in errors
    assert "cobol-ant" in errors["profile"].message


def test_unknown_harness(make_config: MakeConfig) -> None:
    errors = _by_path(_errors(make_config(agents=[{"harness": "nope", "model": "a/b"}])))
    assert "agents.0.harness" in errors


def test_any_harness_when_executor_accepts_all(make_config: MakeConfig) -> None:
    path = make_config(agents=[{"harness": "nope", "model": "a/b"}])
    assert load_experiment(path, harnesses=None).config.agents[0].harness == "nope"


def test_duplicate_agents_rejected(make_config: MakeConfig) -> None:
    agent = {"harness": "opencode", "model": "a/b"}
    errors = _by_path(_errors(make_config(agents=[agent, {**agent, "args": {"x": 1}}])))
    assert "duplicates agents.0" in errors["agents"].message


def test_duplicate_evaluator_names(make_config: MakeConfig) -> None:
    errors = _by_path(_errors(make_config(evaluators=[{"type": "acceptance"}] * 2)))
    assert "same name" in errors["evaluators"].message


def test_same_type_twice_with_names_ok(make_config: MakeConfig) -> None:
    evs = [{"type": "acceptance"}, {"type": "acceptance", "name": "acceptance2"}]
    assert len(load_experiment(make_config(evaluators=evs)).settings) == 2


def test_evaluator_settings_errors_have_paths(make_config: MakeConfig) -> None:
    evs = [
        {"type": "build_test", "settings": {"imagee": "x"}},
        {"type": "arch_judge", "settings": {"judges": [], "rubric": "missing.md"}},
    ]
    errors = _by_path(_errors(make_config(evaluators=evs)))
    assert "evaluators.0.settings.imagee" in errors
    assert "evaluators.1.settings.judges" in errors
    assert "evaluators.1.settings.rubric" in errors
    assert "evaluators.1.settings.taxonomy" in errors


def test_relative_paths_resolve_against_config_dir(make_config: MakeConfig, workdir: Path) -> None:
    evs = [
        {
            "type": "arch_judge",
            "settings": {"judges": ["a/b"], "rubric": "../rubric.md", "taxonomy": ["other"]},
        }
    ]
    loaded = load_experiment(make_config(evaluators=evs))
    assert loaded.config.task == (workdir / "tasks" / "t").resolve()
    assert loaded.config.results_dir == (workdir / "results").resolve()
    assert getattr(loaded.settings["arch_judge"], "rubric") == (workdir / "rubric.md").resolve()  # noqa: B009


def test_missing_task_folder(make_config: MakeConfig) -> None:
    errors = _by_path(_errors(make_config(task="../tasks/missing")))
    assert "does not exist" in errors["task"].message


def test_extra_keys_and_bad_name(make_config: MakeConfig) -> None:
    errors = _by_path(_errors(make_config(name="Bad Name", repetas=2)))
    assert {"name", "repetas"} <= set(errors)


def test_not_a_mapping(workdir: Path) -> None:
    path = workdir / "experiments" / "list.yaml"
    path.write_text("- a\n- b\n", encoding="utf-8")
    assert "mapping" in _errors(path)[0].message


def test_yaml_syntax_error(workdir: Path) -> None:
    path = workdir / "experiments" / "bad.yaml"
    path.write_text("name: [unclosed\n", encoding="utf-8")
    assert "cannot read config" in _errors(path)[0].message


def test_resolved_dict_has_env_names_and_resolved_settings(make_config: MakeConfig) -> None:
    loaded = load_experiment(make_config(evaluators=[{"type": "build_test"}]))
    data = loaded.resolved_dict()
    assert data["agents"][0]["env"] == ["ANTHROPIC_API_KEY"]
    assert data["evaluators"][0]["settings"]["image"] == loaded.profile.eval_image
    assert Path(data["task"]).is_absolute()


def test_error_format() -> None:
    err = FieldError(Path("x.yaml"), "repeats", "too small", line=3, col=10)
    assert err.format() == "x.yaml:3:10: repeats: too small"


def test_validate_experiment_is_repeatable_on_one_snapshot(
    make_config: Callable[..., Path],
) -> None:
    from harnesstester.loading.experiment import read_experiment, validate_experiment

    source = read_experiment(make_config())
    first = validate_experiment(source, harnesses=None)
    second = validate_experiment(source, harnesses=None)
    assert first.loaded is not None and first.errors == ()
    assert first.loaded.config == second.loaded.config  # type: ignore[union-attr]


def test_task_checks_are_pure_functions_of_a_snapshot(tmp_path: Path) -> None:
    from harnesstester.tasks.check import TaskSnapshot, task_errors

    snapshot = TaskSnapshot(
        tmp_path,
        files=frozenset({"task.toml", "instruction.md", "environment/Dockerfile"}),
        has_acceptance=True,
        run_toml=(
            'command = ["sh", "run.sh"]\nresult_file = "r.xml"\n'
            'result_format = "junit"\ndockerfile = "Dockerfile"\n'
        ),
        environment={"environment/Dockerfile": "COPY acceptance /x"},
    )
    messages = [e.message for e in task_errors(snapshot)]
    assert messages[0] == "required task file is missing"  # tests/test.sh
    assert "not found: Dockerfile" in messages
    assert any("must not reference" in m for m in messages)
