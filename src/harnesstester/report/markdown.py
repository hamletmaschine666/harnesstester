"""``report.md`` (FR-REP-1/3)."""

from __future__ import annotations

from collections import Counter

from harnesstester.domain.records import ScoreStatus
from harnesstester.report.aggregate import (
    STYLE,
    AgentRow,
    ProfileGroup,
    RunReport,
    Stats,
    distribution,
)

SUMMARY_METRICS = [
    "build_ok",
    "test_pass_rate",
    "line_coverage",
    "acceptance_pass_rate",
    "code_smells",
]


def fmt(value: float) -> str:
    return f"{value:.4g}"


def fmt_stats(stats: Stats | None) -> str:
    if stats is None:
        return "-"
    if stats.n == 1 or stats.min == stats.max:
        return f"{fmt(stats.mean)} (n={stats.n})"
    return f"{fmt(stats.mean)} ({fmt(stats.min)}..{fmt(stats.max)}, n={stats.n})"


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def _table(header: list[str], rows: list[list[str]]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(_cell(c) for c in row) + " |" for row in rows]
    return lines


def _agent(row: AgentRow) -> str:
    name = f"{row.harness} / {row.model}"
    return f"{row.label} ({name})" if row.label else name


def _summary(group: ProfileGroup) -> list[str]:
    header = ["agent", "trials", "failed", *SUMMARY_METRICS, "architecture style", "eval errors"]
    rows = [
        [
            _agent(r),
            str(len(r.trials)),
            str(r.failed),
            *(fmt_stats(r.stats(m)) for m in SUMMARY_METRICS),
            distribution(r.style_distribution()) or "-",
            str(r.errors),
        ]
        for r in group.rows
    ]
    return _table(header, rows)


def _all_metrics(group: ProfileGroup, ambiguous: set[str]) -> list[str]:
    header = ["metric", *(_agent(r) for r in group.rows)]
    rows = [
        [key.display(key.metric in ambiguous), *(fmt_stats(r.numeric.get(key)) for r in group.rows)]
        for key in group.metric_keys()
    ]
    return _table(header, rows) if rows else ["(no numeric scores)"]


def _labels(group: ProfileGroup, ambiguous: set[str]) -> list[str]:
    keys = group.label_keys()
    if not keys:
        return ["(no label scores)"]
    header = ["metric", *(_agent(r) for r in group.rows)]
    rows = [
        [
            key.display(key.metric in ambiguous),
            *(distribution(r.labels.get(key, Counter())) or "-" for r in group.rows),
        ]
        for key in keys
    ]
    return _table(header, rows)


def _per_trial(report: RunReport) -> list[str]:
    lines: list[str] = []
    for t in sorted(report.trials, key=lambda t: t.trial_id):
        styles = [s for s in report.scores.get(t.trial_id, []) if s.metric == STYLE]
        problems = [s for s in report.scores.get(t.trial_id, []) if s.status == ScoreStatus.ERROR]
        lines.append(f"### {t.trial_id}")
        lines.append("")
        lines.append(f"Status: {t.status}" + (f" — {t.message}" if t.message else ""))
        lines.append("")
        for s in styles:
            judge = s.judge or s.evaluator
            if s.status != ScoreStatus.OK:
                lines.append(f"- **{judge}**: {s.status}: {s.message}")
                continue
            confidence = f", confidence {fmt(s.value)}" if s.value is not None else ""
            lines.append(f"- **{judge}**: `{s.label}`{confidence}. {s.rationale or ''}".rstrip())
        for s in problems:
            if s.metric != STYLE:
                lines.append(f"- error in `{s.evaluator}` / `{s.metric}`: {s.message}")
        lines.append("")
    return lines


def render(report: RunReport) -> str:
    run = report.run
    ambiguous = report.ambiguous_metrics()
    lines = [
        f"# Report: {run.experiment}",
        "",
        f"- Run: `{run.run_id}` (executor {run.executor}, Harbor {run.harbor_version or '-'}, "
        f"harnesstester {run.tool_version})",
        f"- Started {run.started_at:%Y-%m-%d %H:%M} UTC"
        + (f", finished {run.finished_at:%Y-%m-%d %H:%M} UTC" if run.finished_at else ""),
        "- Numbers: mean (min..max, n = scored repeats). Errors and skipped scores are not "
        "averaged; style labels are counted over repeats and judges.",
        "",
    ]
    if run.harness_versions:
        versions = ", ".join(
            f"{h} {v.get('installed') or v.get('pinned') or '?'}"
            for h, v in sorted(run.harness_versions.items())
        )
        lines += [f"- Harness versions: {versions}", ""]
    for group in report.groups:
        lines += [f"## Profile `{group.profile}`", "", "### Summary", ""]
        lines += _summary(group)
        lines += ["", "### All numeric metrics", ""]
        lines += _all_metrics(group, ambiguous)
        lines += ["", "### Labels", ""]
        lines += _labels(group, ambiguous)
        lines.append("")
    lines += ["## Trials", ""]
    lines += _per_trial(report)
    return "\n".join(lines).rstrip() + "\n"
