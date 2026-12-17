"""Gather the facts the core works with (design §5.4): one small reader per part.

Everything here reads; nothing decides. Paths in the facts are written relative to the
current folder when they are below it, so messages stay short.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from ruamel.yaml.error import YAMLError

from harnesstester.config.yaml_io import load_yaml
from harnesstester.domain.layout import RESOLVED_CONFIG, RUN_RECORD
from harnesstester.domain.records import RunRecord
from harnesstester.errors import ConfigError
from harnesstester.profiles.loader import list_profiles, load_profile
from harnesstester.storage.jsonio import read_model
from harnesstester.tui.core.facts import (
    ExperimentInfo,
    Facts,
    Machine,
    ModelInfo,
    ProfileInfo,
    RunInfo,
    ServiceStatus,
    TaskInfo,
)
from harnesstester.tui.core.frozen import EMPTY, FrozenDict, freeze_map
from harnesstester.tui.core.model import task_name
from harnesstester.tui.core.suggest.evaluators import JUDGE
from harnesstester.tui.shell.persist import Remembered

PRICE_TABLE = "model_prices_and_context_window_backup.json"
EXCLUDED_MODEL_WORDS = re.compile(
    r"preview|audio|realtime|search|image|tts|transcribe|computer-use|embedding|latest|"
    r"-exp|vision|robotics|deep-research|voxtral|mamba|moderation|:"
)
DATED_MODEL = re.compile(r"-\d{4,8}(-|$)|\d{4}-\d{2}-\d{2}")
DOCKERFILE = Path("environment") / "Dockerfile"
RUBRIC = Path("prompts") / "arch_judge.md"


@dataclass(frozen=True)
class Probes:
    """Service checks; each returns quickly (short timeouts) and never raises."""

    docker: Callable[[], bool] = lambda: False
    sonar: Callable[[], bool] = lambda: False
    mongo: Callable[[], bool] = lambda: False


@dataclass(frozen=True)
class Sources:
    cwd: Path
    experiments_dir: Path
    tasks_dir: Path
    profiles_dir: Path
    results_dir: Path
    provider_keys: Mapping[str, str]
    """Provider -> API key variable (``judges.client.PROVIDER_KEYS``)."""
    environ: Mapping[str, str]
    """Where keys are looked up; only their presence is recorded."""
    harnesses: tuple[str, ...]
    harness_versions: Mapping[str, str | None]
    evaluator_types: tuple[str, ...]
    version: str
    price_table: Path | None = None
    probes: Probes = field(default_factory=Probes)


def short(path: Path, cwd: Path) -> str:
    """``path`` relative to ``cwd`` when it is below it, else absolute (POSIX form)."""
    resolved = path.resolve()
    try:
        return resolved.relative_to(cwd.resolve()).as_posix()
    except ValueError:
        return resolved.as_posix()


def relative_ref(target: Path, base: Path) -> str:
    return Path(os.path.relpath(target.resolve(), base.resolve())).as_posix()


# --- tasks and profiles --------------------------------------------------------------------


def first_from(dockerfile: Path) -> str | None:
    try:
        lines = dockerfile.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return None
    words = next((ln.split() for ln in lines if ln.strip().upper().startswith("FROM ")), [])
    return words[1] if len(words) > 1 else None


def read_instruction(task_dir: Path) -> str:
    try:
        return (task_dir / "instruction.md").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


def task_info(task_dir: Path, experiments_dir: Path) -> TaskInfo:
    return TaskInfo(
        name=task_dir.name,
        ref=relative_ref(task_dir, experiments_dir),
        dockerfile_from=first_from(task_dir / DOCKERFILE),
        instruction=read_instruction(task_dir),
        has_acceptance=(task_dir / "acceptance").is_dir(),
        has_arch_rules=(task_dir / "arch_rules").is_dir(),
        has_solution=(task_dir / "solution").is_dir(),
    )


def gather_tasks(sources: Sources) -> tuple[TaskInfo, ...]:
    if not sources.tasks_dir.is_dir():
        return ()
    folders = sorted(p for p in sources.tasks_dir.iterdir() if (p / "instruction.md").is_file())
    return tuple(task_info(p, sources.experiments_dir) for p in folders)


def gather_profiles(sources: Sources) -> tuple[ProfileInfo, ...]:
    found = []
    for name in list_profiles(sources.profiles_dir):
        try:
            profile = load_profile(sources.profiles_dir, name)
        except ConfigError:
            continue
        found.append(
            ProfileInfo(
                name=profile.name,
                language=profile.language,
                agent_base_image=profile.agent_base_image,
                has_arch_rules_tool=profile.arch_rules is not None,
                contract=profile.instruction_contract,
            )
        )
    return tuple(found)


# --- experiments and runs ------------------------------------------------------------------


def judge_settings(data: Mapping[str, object]) -> FrozenDict | None:
    evaluators = data.get("evaluators")
    items = evaluators if isinstance(evaluators, list) else []
    judge = next((e for e in items if isinstance(e, dict) and e.get("type") == JUDGE), None)
    settings = judge.get("settings") if judge is not None else None
    return freeze_map(settings) if isinstance(settings, dict) else None


def experiment_info(path: Path, cwd: Path) -> ExperimentInfo | None:
    try:
        data = load_yaml(path).data
    except (OSError, YAMLError):  # an unreadable file is simply not offered
        return None
    if not isinstance(data, dict):
        return None
    task = data.get("task")
    return ExperimentInfo(
        name=str(data.get("name") or path.stem),
        path=short(path, cwd),
        task=task_name(task) if isinstance(task, str) else None,
        judge_settings=judge_settings(data),
    )


def gather_experiments(sources: Sources) -> tuple[ExperimentInfo, ...]:
    if not sources.experiments_dir.is_dir():
        return ()
    files = sorted(
        sources.experiments_dir.glob("*.yaml"), key=lambda p: p.stat().st_mtime, reverse=True
    )
    found = (experiment_info(p, sources.cwd) for p in files)
    return tuple(e for e in found if e is not None)


def resolved_evaluators(run_dir: Path) -> tuple[str, ...]:
    try:
        data = load_yaml(run_dir / RESOLVED_CONFIG).data
    except (OSError, YAMLError):  # a run without a readable config lists no evaluators
        return ()
    items = data.get("evaluators") if isinstance(data, dict) else None
    names = (e.get("name") or e.get("type") for e in items or () if isinstance(e, dict))
    return tuple(str(n) for n in names if n)


def run_info(record_path: Path, cwd: Path) -> tuple[datetime, RunInfo] | None:
    try:
        record = read_model(RunRecord, record_path)
    except (OSError, ValueError):
        return None
    run_dir = record_path.parent
    info = RunInfo(
        experiment=record.experiment,
        run_id=record.run_id,
        path=short(run_dir, cwd),
        profile=record.profile,
        status="finished" if record.finished_at else "incomplete",
        trials=len(record.trials),
        failed=sum(1 for s in record.trials.values() if s.failed),
        evaluator_errors=record.evaluator_errors,
        evaluators=resolved_evaluators(run_dir),
    )
    return record.started_at, info


def gather_runs(sources: Sources) -> tuple[RunInfo, ...]:
    found = (run_info(p, sources.cwd) for p in sources.results_dir.glob(f"*/*/{RUN_RECORD}"))
    dated = sorted((f for f in found if f is not None), key=lambda f: f[0], reverse=True)
    return tuple(info for _, info in dated)


# --- models and keys -----------------------------------------------------------------------


def price_table() -> Path | None:
    """LiteLLM's bundled price table, found without importing LiteLLM."""
    spec = importlib.util.find_spec("litellm")
    if spec is None or spec.origin is None:
        return None
    path = Path(spec.origin).parent / PRICE_TABLE
    return path if path.is_file() else None


def model_id(key: str, provider: str) -> str:
    return key if key.startswith(f"{provider}/") else f"{provider}/{key}"


def is_offered(key: str) -> bool:
    return not EXCLUDED_MODEL_WORDS.search(key) and not DATED_MODEL.search(key)


def model_info(
    key: str, entry: Mapping[str, object], providers: Mapping[str, str]
) -> ModelInfo | None:
    provider = entry.get("litellm_provider")
    cost_in, cost_out = entry.get("input_cost_per_token"), entry.get("output_cost_per_token")
    if entry.get("mode") != "chat" or not isinstance(provider, str) or provider not in providers:
        return None
    if not isinstance(cost_in, int | float) or not isinstance(cost_out, int | float):
        return None
    if not is_offered(key):
        return None
    return ModelInfo(model_id(key, provider), provider, cost_in * 1e6, cost_out * 1e6)


def read_models(path: Path | None, providers: Mapping[str, str]) -> Iterator[ModelInfo]:
    try:
        table = json.loads(path.read_text(encoding="utf-8")) if path is not None else {}
    except (OSError, ValueError):
        return
    for key, entry in table.items() if isinstance(table, dict) else ():
        info = model_info(key, entry, providers) if isinstance(entry, dict) else None
        if info is not None:
            yield info


def gather_models(sources: Sources) -> tuple[ModelInfo, ...]:
    unique = {m.id: m for m in read_models(sources.price_table, sources.provider_keys)}
    return tuple(sorted(unique.values(), key=lambda m: m.id))


def keys_present(sources: Sources) -> frozenset[str]:
    return frozenset(p for p, var in sources.provider_keys.items() if sources.environ.get(var))


# --- machine and services ------------------------------------------------------------------


def memory_gb(meminfo: Path = Path("/proc/meminfo")) -> float:
    try:
        first = meminfo.read_text(encoding="utf-8").splitlines()[0].split()
        return int(first[1]) / 1024 / 1024
    except (OSError, IndexError, ValueError):
        return 0.0


def machine() -> Machine:
    return Machine(cpus=os.cpu_count() or 1, memory_gb=round(memory_gb(), 1))


def services(probes: Probes) -> ServiceStatus:
    return ServiceStatus(docker=probes.docker(), sonar=probes.sonar(), mongo=probes.mongo())


# --- all of it -----------------------------------------------------------------------------


def gather_facts(sources: Sources, remembered: Remembered, now: datetime) -> Facts:
    rubric = sources.cwd / RUBRIC
    return Facts(
        root=short(sources.cwd, sources.cwd),
        experiments_dir=short(sources.experiments_dir, sources.cwd),
        tasks=gather_tasks(sources),
        profiles=gather_profiles(sources),
        experiments=gather_experiments(sources),
        runs=gather_runs(sources),
        models=gather_models(sources),
        provider_keys=freeze_map(dict(sources.provider_keys)),
        keys_present=keys_present(sources),
        harnesses=sources.harnesses,
        harness_versions=freeze_map(dict(sources.harness_versions)) or EMPTY,
        evaluator_types=sources.evaluator_types,
        services=services(sources.probes),
        machine=machine(),
        recent_models=remembered.recent_models,
        last_draft=remembered.last_draft,
        rubric_ref=relative_ref(rubric, sources.experiments_dir) if rubric.is_file() else None,
        version=sources.version,
        gathered_at=now.strftime("%H:%M"),
    )
