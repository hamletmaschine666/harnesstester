"""Aggregate one run's scores per profile and agent spec (FR-REP-1, FR-PROF-6).

Numeric scores become n / mean / min / max over the repeats (status ``ok`` only); labels become
distributions. Scores from LLM judges keep their judge as part of the metric key, so judges are
never averaged together, except for the combined style distribution.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from statistics import fmean

from harnesstester.config.slugs import model_slug
from harnesstester.domain.records import RunRecord, Score, ScoreStatus, TrialRecord
from harnesstester.storage.files import FileStore

STYLE = "architecture_style"


@dataclass(frozen=True, order=True)
class MetricKey:
    evaluator: str
    metric: str
    judge: str | None = None

    def display(self, ambiguous: bool = False) -> str:
        name = f"{self.evaluator}.{self.metric}" if ambiguous else self.metric
        return f"{name} [{model_slug(self.judge)}]" if self.judge else name


@dataclass(frozen=True)
class Stats:
    n: int
    mean: float
    min: float
    max: float

    @classmethod
    def of(cls, values: list[float]) -> Stats:
        return cls(len(values), fmean(values), min(values), max(values))


@dataclass
class AgentRow:
    slug: str
    harness: str
    model: str
    label: str | None
    trials: list[TrialRecord] = field(default_factory=list)
    numeric: dict[MetricKey, Stats] = field(default_factory=dict)
    labels: dict[MetricKey, Counter[str]] = field(default_factory=dict)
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


@dataclass
class ProfileGroup:
    profile: str
    rows: list[AgentRow]

    def metric_keys(self) -> list[MetricKey]:
        return sorted({k for r in self.rows for k in r.numeric})

    def label_keys(self) -> list[MetricKey]:
        return sorted({k for r in self.rows for k in r.labels})


@dataclass
class RunReport:
    run: RunRecord
    groups: list[ProfileGroup]
    scores: dict[str, list[Score]]
    """All scores per trial ID."""
    trials: list[TrialRecord]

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


def aggregate(store: FileStore) -> RunReport:
    run = store.read_run()
    trials = store.list_trials()
    scores = {
        t.trial_id: [s for group in store.read_scores(t.trial_id).values() for s in group]
        for t in trials
    }
    by_profile: dict[str, dict[str, AgentRow]] = defaultdict(dict)
    values: dict[tuple[str, str], dict[MetricKey, list[float]]] = defaultdict(
        lambda: defaultdict(list)
    )
    order = {tid: i for i, tid in enumerate(run.trials)}  # expansion order = config order
    for t in sorted(
        trials, key=lambda t: (t.profile, order.get(t.trial_id, len(order)), t.trial_id)
    ):
        row = by_profile[t.profile].setdefault(
            t.agent.slug, AgentRow(t.agent.slug, t.agent.harness, t.agent.model, t.agent.label)
        )
        row.trials.append(t)
        for s in scores[t.trial_id]:
            if s.status == ScoreStatus.ERROR:
                row.errors += 1
                continue
            if s.status == ScoreStatus.SKIPPED:
                row.skipped += 1
                continue
            key = MetricKey(s.evaluator, s.metric, s.judge)
            if s.value is not None and s.metric != STYLE:
                values[(t.profile, t.agent.slug)][key].append(s.value)
            if s.label is not None:
                row.labels.setdefault(key, Counter())[s.label] += 1
    for (profile, slug), metrics in values.items():
        row = by_profile[profile][slug]
        row.numeric = {k: Stats.of(v) for k, v in metrics.items()}
    groups = [
        ProfileGroup(profile, list(rows.values())) for profile, rows in sorted(by_profile.items())
    ]
    return RunReport(run, groups, scores, trials)
