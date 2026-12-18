"""Load and validate an experiment config together with its profile and evaluator settings.

All errors are collected in one ``ConfigError`` (FR-CFG-1): schema errors and semantic errors
(unknown profile, evaluator type or harness — FR-CFG-4) come from a single pydantic pass with a
``ValidationContext``; evaluator settings are then validated against profile defaults.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ValidationError
from ruamel.yaml.error import YAMLError

from harnesstester import evaluators
from harnesstester.config.context import ValidationContext
from harnesstester.config.errors_convert import field_errors
from harnesstester.config.models import ExperimentConfig
from harnesstester.config.paths import resolve_path
from harnesstester.config.yaml_io import YamlDocument, load_yaml
from harnesstester.errors import ConfigError, FieldError
from harnesstester.executors.harbor_defaults import SUPPORTED_HARNESSES
from harnesstester.loading.overrides import with_agents
from harnesstester.loading.settings import resolve_settings
from harnesstester.profiles.loader import find_profiles_dir, list_profiles, load_profile
from harnesstester.profiles.models import ToolchainProfile
from harnesstester.tasks.check import (
    TaskSnapshot,
    missing_contract_lines,
    read_task,
    task_errors,
)

DEFAULT_HARNESSES = SUPPORTED_HARNESSES


@dataclass(frozen=True)
class LoadedExperiment:
    path: Path
    config: ExperimentConfig
    profile: ToolchainProfile
    profiles_dir: Path
    settings: dict[str, BaseModel]
    """Resolved settings per evaluator instance name (profile defaults + overrides)."""
    warnings: list[FieldError] = field(default_factory=list)
    """Non-fatal findings, e.g. instruction-contract lines missing (FR-PROF-5)."""

    def resolved_dict(self) -> dict[str, Any]:
        """The config after defaults and path resolution (FR-CFG-3). Holds env var names only."""
        data = self.config.model_dump(mode="json")
        for ev, spec in zip(data["evaluators"], self.config.evaluators, strict=True):
            ev["name"] = spec.instance_name
            ev["settings"] = self.settings[spec.instance_name].model_dump(mode="json")
        return data


@dataclass(frozen=True)
class ExperimentSource:
    """Everything validation reads from disk, read once by ``read_experiment``."""

    path: Path
    doc: YamlDocument
    data: Mapping[str, Any]
    profiles_dir: Path
    available: tuple[str, ...]
    """Names of the profiles validation may accept."""
    profile: ToolchainProfile | None = None
    """The profile the config names, when it exists and loads."""
    profile_errors: tuple[FieldError, ...] = ()
    task: TaskSnapshot | None = None
    """Snapshot of the task folder the config names, when it is a string path."""


@dataclass(frozen=True)
class ExperimentCheck:
    loaded: LoadedExperiment | None
    errors: tuple[FieldError, ...] = ()


def read_experiment(
    path: Path, *, profiles_dir: Path | None = None, profile: ToolchainProfile | None = None
) -> ExperimentSource:
    """Read the config, the profiles folder, the named profile and the task folder.

    ``profile`` replaces the profiles folder, e.g. a run folder's ``profile.resolved.yaml``.
    Raises ``ConfigError`` when the config cannot be read or is not a mapping.
    """
    path = path.resolve()
    try:
        doc = load_yaml(path)
    except (OSError, YAMLError) as exc:
        raise ConfigError([FieldError(path, "", f"cannot read config: {exc}")]) from exc
    return read_document(path, doc, profiles_dir=profiles_dir, profile=profile)


def read_document(
    path: Path,
    doc: YamlDocument,
    *,
    profiles_dir: Path | None = None,
    profile: ToolchainProfile | None = None,
) -> ExperimentSource:
    """Like ``read_experiment`` for a config that is not (yet) a file, e.g. an unsaved draft.

    ``path`` is where the config would live: relative paths in it resolve against its folder.
    """
    path = path.resolve()
    if not isinstance(doc.data, dict):
        raise ConfigError([FieldError(path, "", "config must be a YAML mapping")])
    data: dict[str, Any] = doc.data
    available: tuple[str, ...]
    if profile is not None:
        pdir, available = path.parent, (profile.name,)
    else:
        pdir = find_profiles_dir(path, profiles_dir)
        available = tuple(list_profiles(pdir))
    chosen, profile_errors = _read_profile(data.get("profile"), pdir, available, profile)
    task = data.get("task")
    return ExperimentSource(
        path=path,
        doc=doc,
        data=data,
        profiles_dir=pdir,
        available=available,
        profile=chosen,
        profile_errors=profile_errors,
        task=read_task(resolve_path(Path(task), path.parent)) if isinstance(task, str) else None,
    )


def _read_profile(
    name: object,
    profiles_dir: Path,
    available: tuple[str, ...],
    fixed: ToolchainProfile | None,
) -> tuple[ToolchainProfile | None, tuple[FieldError, ...]]:
    if fixed is not None:
        return (fixed if name == fixed.name else None), ()
    if not isinstance(name, str) or name not in available:
        return None, ()  # the main validation pass reports the unknown profile
    try:
        return load_profile(profiles_dir, name), ()
    except ConfigError as exc:
        return None, tuple(exc.errors)


def validate_experiment(
    source: ExperimentSource, harnesses: Collection[str] | None = DEFAULT_HARNESSES
) -> ExperimentCheck:
    """All errors of an experiment in one pass (pure apart from ``ExistingPath`` checks)."""
    ctx = ValidationContext(
        base_dir=source.path.parent,
        profiles=source.available,
        evaluator_types=evaluators.known_types(),
        harnesses=harnesses,
    )
    config, errors = _validate_config(source, ctx)
    errors += source.profile_errors
    settings: dict[str, BaseModel] = {}
    if source.profile is not None:
        settings, settings_errors = _resolve_all_settings(source, source.profile, ctx)
        errors += tuple(settings_errors)
    if config is not None:
        errors += tuple(task_errors(_task_snapshot(source, config.task)))
    if errors or config is None or source.profile is None:
        return ExperimentCheck(None, errors)
    warnings = missing_contract_lines(_task_snapshot(source, config.task), source.profile)
    loaded = LoadedExperiment(
        source.path, config, source.profile, source.profiles_dir, settings, warnings
    )
    return ExperimentCheck(loaded)


def _validate_config(
    source: ExperimentSource, ctx: ValidationContext
) -> tuple[ExperimentConfig | None, tuple[FieldError, ...]]:
    try:
        return ExperimentConfig.model_validate(source.data, context=ctx), ()
    except ValidationError as exc:
        return None, tuple(field_errors(exc, file=source.path, doc=source.doc))


def _task_snapshot(source: ExperimentSource, task_dir: Path) -> TaskSnapshot:
    if source.task is not None and source.task.root == task_dir:
        return source.task
    return TaskSnapshot(task_dir)


def load_experiment(
    path: Path,
    *,
    profiles_dir: Path | None = None,
    harnesses: Collection[str] | None = DEFAULT_HARNESSES,
    profile: ToolchainProfile | None = None,
    agents: Sequence[Mapping[str, Any]] | None = None,
) -> LoadedExperiment:
    """Read and validate; ``ConfigError`` with every error found.

    ``agents`` replaces the config's agents before validation (``harnesstester try``).
    """
    source = read_experiment(path, profiles_dir=profiles_dir, profile=profile)
    if agents is not None:
        doc = YamlDocument(with_agents(source.data, agents))
        source = read_document(path, doc, profiles_dir=profiles_dir, profile=profile)
    check = validate_experiment(source, harnesses)
    if check.loaded is None:
        raise ConfigError(list(check.errors))
    return check.loaded


def _resolve_all_settings(
    source: ExperimentSource, profile: ToolchainProfile, ctx: ValidationContext
) -> tuple[dict[str, BaseModel], list[FieldError]]:
    resolved: dict[str, BaseModel] = {}
    errors: list[FieldError] = []
    path, doc = source.path, source.doc
    raw_evaluators = source.data.get("evaluators")
    if not isinstance(raw_evaluators, list):
        return resolved, errors
    known = set(evaluators.known_types())
    for i, raw in enumerate(raw_evaluators):
        if not isinstance(raw, dict):
            continue
        ev_type, user_settings = raw.get("type"), raw.get("settings", {})
        if ev_type not in known or not isinstance(user_settings, dict):
            continue  # already reported by the main validation pass
        cls = evaluators.get(ev_type)
        name = raw.get("name") or ev_type
        try:
            resolved[str(name)] = resolve_settings(cls, profile, user_settings, ctx)
        except ValidationError as exc:
            errors.extend(
                field_errors(exc, file=path, doc=doc, prefix=("evaluators", i, "settings"))
            )
    return resolved, errors
