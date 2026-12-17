"""What the terminal knows about the machine and the project: a snapshot gathered once by the
shell (``shell/gather.py``). Types only; the core never reads anything itself (design §5.4)."""

from __future__ import annotations

from dataclasses import dataclass, field

from harnesstester.tui.core.frozen import EMPTY, FrozenDict


@dataclass(frozen=True, slots=True)
class TaskInfo:
    name: str
    ref: str
    """Path to write into an experiment in ``Facts.experiments_dir``."""
    dockerfile_from: str | None = None
    instruction: str = ""
    has_acceptance: bool = False
    has_arch_rules: bool = False
    has_solution: bool = False


@dataclass(frozen=True, slots=True)
class ProfileInfo:
    name: str
    language: str
    agent_base_image: str
    has_arch_rules_tool: bool = False
    contract: str = ""


@dataclass(frozen=True, slots=True)
class ModelInfo:
    id: str
    """``provider/model`` as used in experiment configs."""
    provider: str
    input_per_mtok: float
    output_per_mtok: float


@dataclass(frozen=True, slots=True)
class ExperimentInfo:
    name: str
    path: str
    task: str | None = None
    """Task folder name."""
    judge_settings: FrozenDict | None = None
    """Settings of its first ``arch_judge``, if any."""


@dataclass(frozen=True, slots=True)
class RunInfo:
    experiment: str
    run_id: str
    path: str
    profile: str = "?"
    status: str = "?"
    trials: int = 0
    failed: int = 0
    evaluator_errors: int = 0
    evaluators: tuple[str, ...] = ()
    """Evaluator instance names of the run's resolved config."""


@dataclass(frozen=True, slots=True)
class ServiceStatus:
    docker: bool = False
    sonar: bool = False
    mongo: bool = False


@dataclass(frozen=True, slots=True)
class Machine:
    cpus: int = 1
    memory_gb: float = 0.0


@dataclass(frozen=True, slots=True)
class Facts:
    root: str = "."
    experiments_dir: str = "experiments"
    tasks: tuple[TaskInfo, ...] = ()
    profiles: tuple[ProfileInfo, ...] = ()
    experiments: tuple[ExperimentInfo, ...] = ()
    """Newest file first."""
    runs: tuple[RunInfo, ...] = ()
    """Newest run first."""
    models: tuple[ModelInfo, ...] = ()
    provider_keys: FrozenDict = EMPTY
    """Provider -> name of its API key variable."""
    keys_present: frozenset[str] = frozenset()
    """Providers whose key is set (values are never gathered)."""
    harnesses: tuple[str, ...] = ()
    harness_versions: FrozenDict = EMPTY
    evaluator_types: tuple[str, ...] = ()
    services: ServiceStatus = field(default_factory=ServiceStatus)
    machine: Machine = field(default_factory=Machine)
    recent_models: tuple[str, ...] = ()
    """Most recently used first."""
    last_draft: FrozenDict | None = None
    rubric_ref: str | None = None
    """Default judge rubric, relative to ``experiments_dir``."""
    version: str = ""
    gathered_at: str = ""

    def task(self, name: str | None) -> TaskInfo | None:
        return next((t for t in self.tasks if t.name == name), None)

    def profile(self, name: str | None) -> ProfileInfo | None:
        return next((p for p in self.profiles if p.name == name), None)

    def model(self, model_id: str) -> ModelInfo | None:
        return next((m for m in self.models if m.id == model_id), None)

    def run(self, path: str | None) -> RunInfo | None:
        return next((r for r in self.runs if r.path == path), None)

    def key_var(self, model_id: str) -> str | None:
        value = self.provider_keys.get(provider_of(model_id))
        return value if isinstance(value, str) else None

    def has_key(self, model_id: str) -> bool:
        return provider_of(model_id) in self.keys_present


def provider_of(model_id: str) -> str:
    return model_id.split("/", 1)[0] if "/" in model_id else ""
