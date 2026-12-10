"""Long-format CSV export, one row per score (FR-REP-2)."""

from __future__ import annotations

import csv
import io
import json

from harnesstester.report.aggregate import RunReport

COLUMNS = [
    "run_id",
    "experiment",
    "profile",
    "trial_id",
    "harness",
    "model",
    "agent_slug",
    "repeat",
    "trial_status",
    "evaluator",
    "evaluator_version",
    "metric",
    "value",
    "label",
    "judge",
    "status",
    "message",
    "evidence",
]


def render_csv(report: RunReport) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(COLUMNS)
    for t in sorted(report.trials, key=lambda t: t.trial_id):
        for s in report.scores.get(t.trial_id, []):
            writer.writerow(
                [
                    t.run_id,
                    t.experiment,
                    t.profile,
                    t.trial_id,
                    t.agent.harness,
                    t.agent.model,
                    t.agent.slug,
                    t.repeat,
                    t.status,
                    s.evaluator,
                    s.evaluator_version,
                    s.metric,
                    "" if s.value is None else s.value,
                    s.label or "",
                    s.judge or "",
                    s.status,
                    s.message or "",
                    json.dumps(s.evidence) if s.evidence else "",
                ]
            )
    return out.getvalue()
