"""DuckDB index over one run's JSON files (FR-STORE-2): ``<run-dir>/index.duckdb``.

Rebuilt from scratch on each call, so it is always consistent with the JSON source of truth.
Tables: ``trials`` (one row per trial, agent fields flattened) and ``scores`` (one row per score,
joined with the trial's harness, model and agent slug).
"""

from __future__ import annotations

import json
from pathlib import Path

from harnesstester.storage.files import FileStore

INDEX_FILE = "index.duckdb"

TRIALS_DDL = """
CREATE TABLE trials (
  run_id VARCHAR, experiment VARCHAR, profile VARCHAR, trial_id VARCHAR,
  harness VARCHAR, model VARCHAR, agent_slug VARCHAR, agent_label VARCHAR, repeat INTEGER,
  status VARCHAR, harness_version VARCHAR, duration_s DOUBLE,
  tokens_in BIGINT, tokens_out BIGINT, cost_usd DOUBLE, message VARCHAR
)"""
SCORES_DDL = """
CREATE TABLE scores (
  run_id VARCHAR, trial_id VARCHAR, harness VARCHAR, model VARCHAR, agent_slug VARCHAR,
  evaluator VARCHAR, evaluator_version VARCHAR, metric VARCHAR, value DOUBLE, label VARCHAR,
  judge VARCHAR, status VARCHAR, message VARCHAR, rationale VARCHAR, evidence VARCHAR,
  created_at TIMESTAMPTZ
)"""


def build_index(run_dir: Path) -> Path:
    import duckdb

    store = FileStore(run_dir)
    trials = store.list_trials()
    path = run_dir / INDEX_FILE
    path.unlink(missing_ok=True)
    con = duckdb.connect(str(path))
    try:
        con.execute(TRIALS_DDL)
        con.execute(SCORES_DDL)
        trial_rows = [
            (
                t.run_id,
                t.experiment,
                t.profile,
                t.trial_id,
                t.agent.harness,
                t.agent.model,
                t.agent.slug,
                t.agent.label,
                t.repeat,
                str(t.status),
                t.harness_version,
                t.duration_s,
                t.tokens_in,
                t.tokens_out,
                t.cost_usd,
                t.message,
            )
            for t in trials
        ]
        if trial_rows:
            con.executemany(f"INSERT INTO trials VALUES ({', '.join('?' * 16)})", trial_rows)
        score_rows = []
        for t in trials:
            for scores in store.read_scores(t.trial_id).values():
                for s in scores:
                    score_rows.append(
                        (
                            t.run_id,
                            t.trial_id,
                            t.agent.harness,
                            t.agent.model,
                            t.agent.slug,
                            s.evaluator,
                            s.evaluator_version,
                            s.metric,
                            s.value,
                            s.label,
                            s.judge,
                            str(s.status),
                            s.message,
                            s.rationale,
                            json.dumps(s.evidence),
                            s.created_at,
                        )
                    )
        if score_rows:
            con.executemany(f"INSERT INTO scores VALUES ({', '.join('?' * 16)})", score_rows)
    finally:
        con.close()
    return path
