"""Report aggregation and rendering, CSV, DuckDB index, Mongo sink and sync."""

from __future__ import annotations

import csv
import io
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from harnesstester.config.models import AgentSpec
from harnesstester.domain.records import (
    RunRecord,
    Score,
    ScoreStatus,
    TrialPaths,
    TrialRecord,
    TrialStatus,
)
from harnesstester.errors import InfraError
from harnesstester.report.aggregate import aggregate, distribution
from harnesstester.report.csv_export import render_csv
from harnesstester.report.markdown import render
from harnesstester.run.pipeline import sync_run
from harnesstester.storage.duckdb_index import build_index
from harnesstester.storage.files import FileStore, load_report_inputs
from harnesstester.storage.mongo import MongoSink, open_mongo_sink

T0 = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
JA, JB = "anthropic/judge-a", "openai/judge-b"
AGENTS = [
    AgentSpec(harness="opencode", model="anthropic/m1"),
    AgentSpec(harness="goose", model="openai/m2"),
]


def score(trial: str, evaluator: str, metric: str, **kw: Any) -> Score:
    return Score(trial_id=trial, evaluator=evaluator, evaluator_version="1", metric=metric, **kw)


def make_run(tmp_path: Path) -> Path:
    """2 agents x 3 repeats; the goose r3 trial failed."""
    run_dir = tmp_path / "run"
    store = FileStore(run_dir)
    trials: dict[str, TrialStatus] = {}
    for agent in AGENTS:
        for r in (1, 2, 3):
            tid = f"{agent.slug}__r{r}"
            failed = agent.harness == "goose" and r == 3
            status = TrialStatus.TIMEOUT if failed else TrialStatus.SUCCEEDED
            trials[tid] = status
            trial = TrialRecord(
                trial_id=tid,
                run_id="run1",
                experiment="exp",
                profile="java-maven",
                agent=agent,
                repeat=r,
                status=status,
                harbor_version="0.28.0",
                paths=TrialPaths(workspace=Path("w"), trajectory=Path("t"), logs=Path("l")),
                message="agent timed out" if failed else None,
            )
            store.write_trial(trial)
            if failed:
                continue
            store.write_scores(
                trial,
                "build_test",
                [
                    score(tid, "build_test", "build_ok", value=1.0),
                    score(tid, "build_test", "test_pass_rate", value=r / 4),
                    score(tid, "build_test", "line_coverage", value=0.5),
                ],
            )
            store.write_scores(
                trial,
                "sonarqube",
                [
                    score(tid, "sonarqube", "code_smells", value=float(r)),
                    score(tid, "sonarqube", "sqale_rating", value=1.0, label="A"),
                ],
            )
            style_b = "layered" if r < 3 else "event_sourcing"
            store.write_scores(
                trial,
                "arch_judge",
                [
                    score(
                        tid,
                        "arch_judge",
                        "architecture_style",
                        label="layered",
                        value=0.9,
                        judge=JA,
                        rationale="layers | everywhere",
                    ),
                    score(
                        tid,
                        "arch_judge",
                        "architecture_style",
                        label=style_b,
                        value=0.7,
                        judge=JB,
                        rationale="looks so",
                    ),
                    score(tid, "arch_judge", "decision.event_store", value=0.0, judge=JA),
                    score(tid, "arch_judge", "agreement", value=1.0 if r < 3 else 0.0),
                ],
            )
            store.write_scores(
                trial,
                "acceptance",
                [
                    score(
                        tid,
                        "acceptance",
                        "acceptance_pass_rate",
                        status=ScoreStatus.ERROR,
                        message="build failed",
                    ),
                ],
            )
    store.write_run(
        RunRecord(
            run_id="run1",
            experiment="exp",
            profile="java-maven",
            tool_version="0.1.0",
            executor="harbor",
            started_at=T0,
            finished_at=T0,
            trials=trials,
        )
    )
    return run_dir


def test_aggregate(tmp_path: Path) -> None:
    report = aggregate(*load_report_inputs(FileStore(make_run(tmp_path))))
    [group] = report.groups
    assert group.profile == "java-maven"
    oc, goose = group.rows
    assert (oc.slug, len(oc.trials), oc.failed) == ("opencode__anthropic-m1", 3, 0)
    assert (len(goose.trials), goose.failed) == (3, 1)
    stats = oc.stats("test_pass_rate")
    assert stats is not None and (stats.n, stats.min, stats.max) == (3, 0.25, 0.75)
    assert stats.mean == pytest.approx(0.5)
    assert oc.stats("acceptance_pass_rate") is None  # errors are not averaged
    assert oc.errors == 3
    assert oc.style_distribution() == {"layered": 5, "event_sourcing": 1}
    assert distribution(oc.style_distribution()) == "layered 5/6, event_sourcing 1/6"
    decision = [k for k in oc.numeric if k.metric == "decision.event_store"]
    assert decision[0].judge == JA


def test_markdown_report(tmp_path: Path) -> None:
    text = render(aggregate(*load_report_inputs(FileStore(make_run(tmp_path)))))
    assert "## Profile `java-maven`" in text
    summary = text.split("### Summary")[1].split("###")[0]
    rows = [
        ln for ln in summary.splitlines() if ln.startswith("| opencode") or ln.startswith("| goose")
    ]
    assert len(rows) == 2  # one row per agent spec (AC-M1-4)
    expected = (
        "| opencode / anthropic/m1 | 3 | 0 | 1 (n=3) | 0.5 (0.25..0.75, n=3) | 0.5 (n=3) | - "
        "| 2 (1..3, n=3) | layered 5/6, event_sourcing 1/6 | 3 |"
    )
    assert rows[0] == expected
    assert "| goose / openai/m2 | 3 | 1 |" in rows[1]
    assert "decision.event_store [anthropic-judge-a]" in text
    assert "| sqale_rating | A 3/3 | A 2/2 |" in text
    assert "layers \\| everywhere" not in text  # rationale lives in the per-trial section
    assert "- **anthropic/judge-a**: `layered`, confidence 0.9. layers | everywhere" in text
    assert "Status: timeout — agent timed out" in text
    assert "error in `acceptance` / `acceptance_pass_rate`: build failed" in text


def test_csv_export(tmp_path: Path) -> None:
    rows = list(
        csv.DictReader(
            io.StringIO(render_csv(aggregate(*load_report_inputs(FileStore(make_run(tmp_path))))))
        )
    )
    assert len(rows) == 5 * 10
    first = rows[0]
    assert first["harness"] in {"opencode", "goose"} and first["run_id"] == "run1"
    assert {r["status"] for r in rows} == {"ok", "error"}


def test_duckdb_index(tmp_path: Path) -> None:
    import duckdb

    run_dir = make_run(tmp_path)
    path = build_index(run_dir)
    build_index(run_dir)  # rebuilds cleanly
    con = duckdb.connect(str(path), read_only=True)
    assert con.execute("select count(*) from trials").fetchone() == (6,)
    assert con.execute("select count(*) from scores").fetchone() == (50,)
    mean = con.execute(
        "select avg(value) from scores where metric='code_smells' and harness='opencode'"
    ).fetchone()
    assert mean == (2.0,)
    con.close()


class FakeCollection:
    def __init__(self) -> None:
        self.docs: list[dict[str, Any]] = []
        self.indexes: list[Any] = []

    def create_index(self, keys: Any, unique: bool = False) -> None:
        self.indexes.append(keys)

    def _match(self, doc: dict[str, Any], query: dict[str, Any]) -> bool:
        return all(doc.get(k) == v for k, v in query.items())

    def replace_one(self, query: dict[str, Any], doc: dict[str, Any], upsert: bool = False) -> None:
        self.docs = [d for d in self.docs if not self._match(d, query)] + [doc]

    def delete_many(self, query: dict[str, Any]) -> None:
        self.docs = [d for d in self.docs if not self._match(d, query)]

    def insert_many(self, docs: list[dict[str, Any]]) -> None:
        self.docs += docs


class FakeDb:
    def __init__(self) -> None:
        self.runs, self.trials, self.scores = FakeCollection(), FakeCollection(), FakeCollection()


def test_mongo_sink_and_sync_counts_match_json(tmp_path: Path) -> None:
    """AC-M1-9 logic: document counts equal the JSON files, also after a second sync."""
    run_dir = make_run(tmp_path)
    db = FakeDb()
    sink = MongoSink(db)
    assert sync_run(run_dir, [sink]) == (6, 50)
    assert sync_run(run_dir, [sink]) == (6, 50)  # idempotent
    assert (len(db.runs.docs), len(db.trials.docs), len(db.scores.docs)) == (1, 6, 50)
    doc = db.scores.docs[0]
    assert doc["run_id"] == "run1" and doc["experiment"] == "exp"
    assert isinstance(doc["created_at"], str)


def test_mongo_sink_keys_scores_by_the_trial_record(tmp_path: Path) -> None:
    run_dir = make_run(tmp_path)
    db = FakeDb()
    trial = FileStore(run_dir).list_trials()[0]
    score_ = score(trial.trial_id, "e", "m", value=1.0)
    MongoSink(db).write_scores(trial, "e", [score_])
    MongoSink(db).write_scores(trial, "e", [score_])  # replaces, never appends
    [doc] = db.scores.docs
    assert (doc["run_id"], doc["experiment"], doc["evaluator"]) == ("run1", "exp", "e")


def test_mongo_sink_failure_mid_run_is_logged_not_raised(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    from pymongo.errors import AutoReconnect

    class Broken(FakeCollection):
        def replace_one(self, *a: Any, **k: Any) -> None:
            raise AutoReconnect("gone")

    db = FakeDb()
    db.runs = Broken()
    sink = MongoSink(db)
    sink.write_run(
        RunRecord(
            run_id="r",
            experiment="e",
            profile="p",
            tool_version="0",
            executor="fake",
            started_at=T0,
        )
    )
    assert sink.failed
    sink.write_scores(FileStore(make_run(tmp_path)).list_trials()[0], "e", [])  # skipped now
    assert "harnesstester sync" in caplog.text


def test_open_mongo_sink_unreachable() -> None:
    from pymongo.errors import ServerSelectionTimeoutError

    class Admin:
        def command(self, name: str) -> None:
            raise ServerSelectionTimeoutError("no server")

    class Client:
        admin = Admin()

        def __getitem__(self, name: str) -> Any:
            return FakeDb()

    with pytest.raises(InfraError, match="not reachable"):
        open_mongo_sink(
            {"HARNESSTESTER_MONGODB_URI": "mongodb://db.example:27017"},
            Path("unused.yml"),
            client=Client(),
        )
