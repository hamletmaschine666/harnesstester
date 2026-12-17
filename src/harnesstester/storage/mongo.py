"""MongoDB result sink (FR-STORE-3).

Receives every trial and score document as it is written. The JSON files stay the source of
truth: if MongoDB goes away mid-run the sink logs a warning and stops writing, and
``harnesstester sync <run-dir>`` pushes the run again later.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, Protocol

from harnesstester.domain.records import RunRecord, Score, TrialRecord
from harnesstester.errors import InfraError
from harnesstester.infra.services import (
    DEFAULT_MONGO_URI,
    ServiceSpec,
    ensure_service,
    mongo_uri,
    tcp_is_open,
)

log = logging.getLogger(__name__)
DB_NAME = "harnesstester"


class MongoCollection(Protocol):
    def create_index(self, keys: Any, *, unique: bool = ...) -> Any: ...

    def replace_one(
        self, query: Mapping[str, Any], doc: Mapping[str, Any], *, upsert: bool = ...
    ) -> Any: ...

    def delete_many(self, query: Mapping[str, Any]) -> Any: ...

    def insert_many(self, docs: list[dict[str, Any]]) -> Any: ...


class MongoDatabase(Protocol):
    @property
    def runs(self) -> MongoCollection: ...

    @property
    def trials(self) -> MongoCollection: ...

    @property
    def scores(self) -> MongoCollection: ...


class MongoSink:
    """Writes ``runs``, ``trials`` and ``scores`` by key, so every write can be repeated.

    ``failed`` is a circuit breaker (documented adapter state, ADR 0001 R3): after the first
    failed write the sink stops trying, and ``harnesstester sync`` pushes the run again later.
    """

    def __init__(self, db: MongoDatabase) -> None:
        self.db = db
        self.failed = False

    def ensure_indexes(self) -> None:
        self.db.runs.create_index("run_id", unique=True)
        self.db.trials.create_index([("run_id", 1), ("trial_id", 1)], unique=True)
        self.db.scores.create_index([("run_id", 1), ("trial_id", 1), ("evaluator", 1)])
        self.db.scores.create_index([("experiment", 1), ("metric", 1)])

    def _guard(self, what: str, fn: Callable[[], object]) -> None:
        if self.failed:
            return
        from pymongo.errors import PyMongoError

        try:
            fn()
        except PyMongoError as exc:
            self.failed = True
            log.warning(
                "MongoDB write failed (%s): %s; later documents are kept in JSON only, "
                "push them with `harnesstester sync <run-dir>`",
                what,
                exc,
            )

    def write_run(self, record: RunRecord) -> None:
        doc = record.model_dump(mode="json")
        self._guard(
            "run", lambda: self.db.runs.replace_one({"run_id": record.run_id}, doc, upsert=True)
        )

    def write_trial(self, record: TrialRecord) -> None:
        doc = record.model_dump(mode="json")
        key = {"run_id": record.run_id, "trial_id": record.trial_id}
        self._guard("trial", lambda: self.db.trials.replace_one(key, doc, upsert=True))

    def write_scores(self, trial: TrialRecord, evaluator: str, scores: Sequence[Score]) -> None:
        key = {"run_id": trial.run_id, "trial_id": trial.trial_id, "evaluator": evaluator}
        docs = [score_document(s, trial) for s in scores]

        def replace() -> None:
            self.db.scores.delete_many(key)
            if docs:
                self.db.scores.insert_many(docs)

        self._guard("scores", replace)


def score_document(score: Score, trial: TrialRecord) -> dict[str, Any]:
    return {**score.model_dump(mode="json"), "run_id": trial.run_id, "experiment": trial.experiment}


def open_mongo_sink(
    environ: Mapping[str, str], compose_file: Path, client: Any = None
) -> MongoSink:
    """Connect (starting the Compose service for the default URI); ``InfraError`` if down."""
    uri = mongo_uri(environ)
    if client is None:
        import pymongo

        if uri == DEFAULT_MONGO_URI:
            ensure_service(ServiceSpec("mongodb", compose_file, 120), lambda: tcp_is_open(uri))
        client = pymongo.MongoClient(uri, serverSelectionTimeoutMS=5000, connectTimeoutMS=5000)
    from pymongo.errors import PyMongoError

    try:
        client.admin.command("ping")
        sink = MongoSink(client[DB_NAME])
        sink.ensure_indexes()
    except PyMongoError as exc:
        raise InfraError(f"MongoDB at {uri} is not reachable: {exc}") from exc
    return sink
