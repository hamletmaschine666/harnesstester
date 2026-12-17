"""MongoDB result sink (FR-STORE-3).

Receives every trial and score document as it is written. The JSON files stay the source of
truth: if MongoDB goes away mid-run the sink logs a warning and stops writing, and
``harnesstester sync <run-dir>`` pushes the run again later.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from typing import Any

from harnesstester.domain.records import RunRecord, Score, TrialRecord
from harnesstester.errors import InfraError
from harnesstester.infra.services import DEFAULT_MONGO_URI, ensure_service, mongo_uri, tcp_is_open

log = logging.getLogger(__name__)
DB_NAME = "harnesstester"


class MongoSink:
    """Writes ``runs``, ``trials`` and ``scores``; ``write_run`` sets run ID and experiment."""

    def __init__(self, db: Any) -> None:
        self.db = db
        self.run_id: str | None = None
        self.experiment: str | None = None
        self.failed = False

    def ensure_indexes(self) -> None:
        self.db.runs.create_index("run_id", unique=True)
        self.db.trials.create_index([("run_id", 1), ("trial_id", 1)], unique=True)
        self.db.scores.create_index([("run_id", 1), ("trial_id", 1), ("evaluator", 1)])
        self.db.scores.create_index([("experiment", 1), ("metric", 1)])

    def _guard(self, what: str, fn: Any) -> None:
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
        self.run_id, self.experiment = record.run_id, record.experiment
        doc = record.model_dump(mode="json")
        self._guard(
            "run", lambda: self.db.runs.replace_one({"run_id": record.run_id}, doc, upsert=True)
        )

    def write_trial(self, record: TrialRecord) -> None:
        doc = record.model_dump(mode="json")
        key = {"run_id": record.run_id, "trial_id": record.trial_id}
        self._guard("trial", lambda: self.db.trials.replace_one(key, doc, upsert=True))

    def write_scores(self, trial_id: str, evaluator: str, scores: Sequence[Score]) -> None:
        if self.run_id is None:
            raise RuntimeError("MongoSink.write_run must be called before write_scores")
        key = {"run_id": self.run_id, "trial_id": trial_id, "evaluator": evaluator}
        docs = [
            {**s.model_dump(mode="json"), "run_id": self.run_id, "experiment": self.experiment}
            for s in scores
        ]

        def replace() -> None:
            self.db.scores.delete_many(key)
            if docs:
                self.db.scores.insert_many(docs)

        self._guard("scores", replace)


def open_mongo_sink(environ: Mapping[str, str] | None = None, client: Any = None) -> MongoSink:
    """Connect (starting the Compose service for the default URI); ``InfraError`` if down."""
    uri = mongo_uri(environ)
    if client is None:
        import pymongo

        if uri == DEFAULT_MONGO_URI:
            ensure_service("mongodb", lambda: tcp_is_open(uri), timeout_s=120)
        client = pymongo.MongoClient(uri, serverSelectionTimeoutMS=5000, connectTimeoutMS=5000)
    from pymongo.errors import PyMongoError

    try:
        client.admin.command("ping")
        sink = MongoSink(client[DB_NAME])
        sink.ensure_indexes()
    except PyMongoError as exc:
        raise InfraError(f"MongoDB at {uri} is not reachable: {exc}") from exc
    return sink
