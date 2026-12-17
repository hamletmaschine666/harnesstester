"""Aggregate one run's scores per profile and agent spec (FR-REP-1, FR-PROF-6).

Numeric scores become n / mean / min / max over the repeats (status ``ok`` only); labels become
distributions. Scores from LLM judges keep their judge as part of the metric key, so judges are
never averaged together, except for the combined style distribution.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from statistics import fmean

from harnesstester.config.slugs import model_slug
from harnesstester.domain.records import RunRecord, Score, ScoreStatus, TrialRecord

STYLE = "architecture_style"


@dataclass(frozen=True, order=True)
class MetricKey:
    evaluator: str
    metric: str
    judge: str | None = None

    def display(self, ambiguous: Collection[str] = frozenset()) -> str:
        """The column label; qualified by evaluator when its metric name is in ``ambiguous``."""
        name = f"{self.evaluator}.{self.metric}" if self.metric in ambiguous else self.metric
        return f"{name} [{model_slug(self.judge)}]" if self.judge else name


@dataclass(frozen=True)
class Stats:
    n: int
    mean: float
    min: float
    max: float

    @classmethod
    def of(cls, values: Sequence[float]) -> Stats:
        return cls(len(values), fmean(values), min(values), max(values))


@dataclass(frozen=True)
class AgentRow:
    slug: str
    harness: str
    model: str
    label: str | None
    trials: tuple[TrialRecord, ...] = ()
    numeric: Mapping[MetricKey, Stats] = field(default_factory=dict)
    labels: Mapping[MetricKey, Counter[str]] = field(default_factory=dict)
    errors: int = 0
    skipped: int = 0

    @property
    def failed(self) -> int:
        return sum(1 for t in self.trials if t.status.failed)

    def stats(self, metric: str) -> Stats | None:
        """Stats of a metric reported without a judge, whichever evaluator produced it."""
        found = [s for k, s in self.numeric.items() if k.metric == metric and k.judge is None]
        return found[0] if len(found) == 1 else None

    def style_distribution(self) -> Counter[str]:
        """Style labels over all repeats and judges combined."""
        total: Counter[str] = Counter()
        for key, counts in self.labels.items():
            if key.metric == STYLE:
                total.update(counts)
        return total


@dataclass(frozen=True)
class ProfileGroup:
    profile: str
    rows: tuple[AgentRow, ...]

    def metric_keys(self) -> list[MetricKey]:
        return sorted({k for r in self.rows for k in r.numeric})

    def label_keys(self) -> list[MetricKey]:
        return sorted({k for r in self.rows for k in r.labels})


@dataclass(frozen=True)
class RunReport:
    run: RunRecord
    groups: tuple[ProfileGroup, ...]
    scores: Mapping[str, Sequence[Score]]
    """All scores per trial ID."""
    trials: tuple[TrialRecord, ...]

    def ambiguous_metrics(self) -> set[str]:
        """Metric names produced by more than one evaluator."""
        owners: dict[str, set[str]] = defaultdict(set)
        for scores in self.scores.values():
            for s in scores:
                owners[s.metric].add(s.evaluator)
        return {m for m, evs in owners.items() if len(evs) > 1}


def distribution(counts: Counter[str]) -> str:
    total = sum(counts.values())
    if not total:
        return ""
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    return ", ".join(f"{label or '(none)'} {n}/{total}" for label, n in ranked)


def build_row(trials: Sequence[TrialRecord], scores: Sequence[Score]) -> AgentRow:
    """One agent spec's row from its trials (same agent) and all their scores."""
    agent = trials[0].agent
    values: dict[MetricKey, list[float]] = defaultdict(list)
    labels: dict[MetricKey, Counter[str]] = defaultdict(Counter)
    for s in scores:
        if s.status != ScoreStatus.OK:
            continue
        key = MetricKey(s.evaluator, s.metric, s.judge)
        if s.value is not None and s.metric != STYLE:
            values[key].append(s.value)
        if s.label is not None:
            labels[key][s.label] += 1
    return AgentRow(
        slug=agent.slug,
        harness=agent.harness,
        model=agent.model,
        label=agent.label,
        trials=tuple(trials),
        numeric={k: Stats.of(v) for k, v in values.items()},
        labels=dict(labels),
        errors=sum(1 for s in scores if s.status == ScoreStatus.ERROR),
        skipped=sum(1 for s in scores if s.status == ScoreStatus.SKIPPED),
    )


def aggregate(
    run: RunRecord, trials: Sequence[TrialRecord], scores: Mapping[str, Sequence[Score]]
) -> RunReport:
    """Group trials by profile and agent spec (config order) and summarise their scores."""
    order = {tid: i for i, tid in enumerate(run.trials)}  # expansion order = config order
    ordered = sorted(
        trials, key=lambda t: (t.profile, order.get(t.trial_id, len(order)), t.trial_id)
    )
    grouped: dict[str, dict[str, list[TrialRecord]]] = defaultdict(dict)
    for t in ordered:
        grouped[t.profile].setdefault(t.agent.slug, []).append(t)
    groups = tuple(
        ProfileGroup(
            profile,
            tuple(
                build_row(ts, [s for t in ts for s in scores.get(t.trial_id, ())])
                for ts in by_slug.values()
            ),
        )
        for profile, by_slug in sorted(grouped.items())
    )
    return RunReport(run, groups, scores, tuple(trials))
