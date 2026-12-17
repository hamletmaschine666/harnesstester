"""Key-free M1 acceptance checks with real Docker, Harbor, SonarQube and MongoDB.

    uv run pytest -m integration tests/integration/test_m1_acceptance.py

Needs: a running Docker daemon, network access to the image registries, Maven Central and npm,
and SonarQube credentials (SONAR_TOKEN, or SONAR_ADMIN_PASSWORD so the tool can create a token).
SonarQube and MongoDB are started through infra/docker-compose.yml when they are not running.
No API keys: every agent is Harbor's oracle (the task's reference solution).
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from harnesstester.cli import app
from harnesstester.config.yaml_io import load_yaml, write_yaml
from harnesstester.domain.records import Score, ScoreStatus
from harnesstester.infra.sonar import state_dir
from harnesstester.storage.files import FileStore
from tests.conftest import REPO_ROOT

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(shutil.which("docker") is None, reason="docker not installed"),
]

PROFILES = REPO_ROOT / "profiles"
SONAR_METRICS = {
    "bugs",
    "vulnerabilities",
    "code_smells",
    "duplicated_lines_density",
    "cognitive_complexity",
    "ncloc",
    "sqale_rating",
}
runner = CliRunner()


def _require_sonar_credentials() -> None:
    if not (
        os.environ.get("SONAR_TOKEN")
        or os.environ.get("SONAR_ADMIN_PASSWORD")
        or (state_dir(os.environ, Path.home()) / "sonar.env").is_file()
    ):
        pytest.skip("set SONAR_TOKEN or SONAR_ADMIN_PASSWORD for the SonarQube checks")


def _image_available(image: str) -> bool:
    if subprocess.run(["docker", "image", "inspect", image], capture_output=True).returncode == 0:
        return True
    return subprocess.run(["docker", "pull", "-q", image], capture_output=True).returncode == 0


def _copy_experiment(name: str, tmp_path: Path) -> Path:
    """The repo's experiment with an absolute task path and results under tmp_path."""
    data: dict[str, Any] = dict(load_yaml(REPO_ROOT / "experiments" / f"{name}.yaml").data)
    data["task"] = str((REPO_ROOT / "experiments" / data["task"]).resolve())
    data["results_dir"] = str(tmp_path / "results")
    path = tmp_path / f"{name}.yaml"
    write_yaml(data, path)
    return path


def _run(config: Path, *extra: str) -> tuple[int, Path]:
    result = runner.invoke(
        app, ["run", "--yes", "--profiles-dir", str(PROFILES), *extra, str(config)]
    )
    print(result.output)
    runs = sorted((config.parent / "results").glob("*/*/run.json"))
    assert runs, result.output
    return result.exit_code, runs[-1].parent


def _scores(run_dir: Path) -> dict[str, Score]:
    store = FileStore(run_dir)
    [trial] = store.list_trials()
    return {
        f"{ev}.{s.metric}": s
        for ev, scores in store.read_scores(trial.trial_id).items()
        for s in scores
    }


def _mongo_counts(run_dir: Path) -> tuple[int, int]:
    import pymongo

    from harnesstester.infra.services import mongo_uri

    run_id = FileStore(run_dir).read_run().run_id
    db = pymongo.MongoClient(mongo_uri(os.environ), serverSelectionTimeoutMS=5000)["harnesstester"]
    return db.trials.count_documents({"run_id": run_id}), db.scores.count_documents(
        {"run_id": run_id}
    )


def _json_counts(run_dir: Path) -> tuple[int, int]:
    store = FileStore(run_dir)
    trials = store.list_trials()
    scores = sum(len(v) for t in trials for v in store.read_scores(t.trial_id).values())
    return len(trials), scores


def test_ac_m1_6_stock_events_reference_passes_acceptance(tmp_path: Path) -> None:
    code, run_dir = _run(_copy_experiment("stock-events-oracle", tmp_path), "--no-mongo")
    assert code == 0
    scores = _scores(run_dir)
    assert scores["acceptance.acceptance_pass_rate"].value == 1.0
    assert scores["acceptance.acceptance_total"].value == 8.0
    assert scores["build_test.build_ok"].value == 1.0


@pytest.mark.parametrize("profile", ["java-maven", "typescript-npm", "python-uv"])
def test_ac_m1_8_smoke_tasks_and_ac_m1_9_mongo_counts(profile: str, tmp_path: Path) -> None:
    _require_sonar_credentials()
    image = load_yaml(PROFILES / f"{profile}.yaml").data["eval_image"]
    if not _image_available(image):
        pytest.skip(f"image {image} cannot be pulled from this machine")
    code, run_dir = _run(_copy_experiment(f"smoke-{profile}", tmp_path))
    assert code == 0
    scores = _scores(run_dir)
    assert scores["build_test.build_ok"].value == 1.0
    assert (scores["build_test.tests_run"].value or 0) >= 1
    assert (scores["build_test.line_coverage"].value or 0) > 0
    assert scores["acceptance.acceptance_pass_rate"].value == 1.0
    sonar = {k.split(".", 1)[1]: s for k, s in scores.items() if k.startswith("sonarqube.")}
    assert set(sonar) == SONAR_METRICS
    assert all(s.status is ScoreStatus.OK for s in sonar.values())
    # AC-M1-9: MongoDB received exactly the documents of the JSON tree
    assert _mongo_counts(run_dir) == _json_counts(run_dir)


BROKEN_EXPERIMENT = """\
name: broken-workspace
task: {task}
results_dir: {results}
profile: java-maven
agents:
  - {{ harness: oracle, model: reference }}
evaluators:
  - type: build_test
  - type: acceptance
  - type: sonarqube
"""


def test_ac_m1_2_non_compiling_trial(tmp_path: Path) -> None:
    """build_ok = 0 with status ok, sonarqube error scores, the good trial unaffected, exit 2."""
    _require_sonar_credentials()
    task = REPO_ROOT / "tasks" / "stock-events"
    config = tmp_path / "broken.yaml"
    config.write_text(
        BROKEN_EXPERIMENT.format(task=task, results=tmp_path / "results"), encoding="utf-8"
    )
    code, run_dir = _run(config, "--no-mongo", "--no-eval")
    assert code == 0
    store = FileStore(run_dir)
    [good] = store.list_trials()

    # a second trial: the same workspace with a compile error
    bad_id = good.trial_id.replace("__r1", "__r2")
    bad_dir = run_dir / "trials" / bad_id
    shutil.copytree(
        run_dir / "trials" / good.trial_id, bad_dir, ignore=shutil.ignore_patterns("scores")
    )
    bad = good.model_copy(
        update={
            "trial_id": bad_id,
            "repeat": 2,
            "paths": good.paths.model_copy(
                update={
                    "workspace": Path("trials") / bad_id / "workspace",
                    "trajectory": Path("trials") / bad_id / "trajectory.json",
                    "logs": Path("trials") / bad_id / "logs",
                }
            ),
        }
    )
    store.write_trial(bad)
    main = next((bad_dir / "workspace").rglob("Main.java"))
    main.write_text(main.read_text() + "\nthis does not compile\n")
    run = store.read_run()
    run.trials[bad_id] = bad.status
    store.write_run(run)

    result = runner.invoke(app, ["evaluate", "--no-mongo", str(run_dir)])
    print(result.output)
    assert result.exit_code == 2
    scores_bad = store.read_scores(bad_id)
    build_ok = {s.metric: s for s in scores_bad["build_test"]}["build_ok"]
    assert (build_ok.value, build_ok.status) == (0.0, ScoreStatus.OK)
    assert {s.status for s in scores_bad["sonarqube"]} == {ScoreStatus.ERROR}
    scores_good = store.read_scores(good.trial_id)
    assert {s.metric: s for s in scores_good["build_test"]}["build_ok"].value == 1.0
    assert {s.status for s in scores_good["sonarqube"]} == {ScoreStatus.OK}
    assert {s.metric: s for s in scores_good["acceptance"]}["acceptance_pass_rate"].value == 1.0
