"""Load and validate an experiment config together with its profile and evaluator settings.

All errors are collected in one ``ConfigError`` (FR-CFG-1): schema errors and semantic errors
(unknown profile, evaluator type or harness — FR-CFG-4) come from a single pydantic pass with a
``ValidationContext``; evaluator settings are then validated against profile defaults.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ValidationError
from ruamel.yaml.error import YAMLError

from harnesstester import evaluators
from harnesstester.config.context import ValidationContext
from harnesstester.config.errors_convert import field_errors
from harnesstester.config.models import ExperimentConfig
from harnesstester.config.yaml_io import load_yaml
from harnesstester.errors import ConfigError, FieldError
from harnesstester.executors.harbor import HarborExecutor
from harnesstester.profiles.loader import find_profiles_dir, list_profiles, load_profile
from harnesstester.profiles.models import ToolchainProfile
from harnesstester.profiles.resolve import resolve_settings
from harnesstester.tasks.check import check_task, contract_warnings

DEFAULT_HARNESSES = HarborExecutor.SUPPORTED_HARNESSES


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


def load_experiment(
    path: Path,
    *,
    profiles_dir: Path | None = None,
    harnesses: Collection[str] | None = DEFAULT_HARNESSES,
    profile: ToolchainProfile | None = None,
) -> LoadedExperiment:
    """``profile`` replaces the profiles folder, e.g. a run folder's ``profile.resolved.yaml``."""
    path = path.resolve()
    fixed_profile = profile
    try:
        doc = load_yaml(path)
    except (OSError, YAMLError) as exc:
        raise ConfigError([FieldError(path, "", f"cannot read config: {exc}")]) from exc
    if not isinstance(doc.data, dict):
        raise ConfigError([FieldError(path, "", "config must be a YAML mapping")])
    data: dict[str, Any] = doc.data

    if fixed_profile is not None:
        pdir, available = path.parent, [fixed_profile.name]
    else:
        pdir = find_profiles_dir(path, profiles_dir)
        available = list_profiles(pdir)
    ctx = ValidationContext(
        base_dir=path.parent,
        profiles=available,
        evaluator_types=evaluators.known_types(),
        harnesses=harnesses,
    )

    errors: list[FieldError] = []
    config: ExperimentConfig | None = None
    try:
        config = ExperimentConfig.model_validate(data, context=ctx)
    except ValidationError as exc:
        errors.extend(field_errors(exc, file=path, doc=doc))

    profile = None
    profile_name = data.get("profile")
    if fixed_profile is not None and profile_name == fixed_profile.name:
        profile = fixed_profile
    elif isinstance(profile_name, str) and profile_name in available:
        try:
            profile = load_profile(pdir, profile_name)
        except ConfigError as exc:
            errors.extend(exc.errors)

    settings: dict[str, BaseModel] = {}
    if profile is not None:
        settings, settings_errors = _resolve_all_settings(data, profile, ctx, path, doc)
        errors.extend(settings_errors)

    warnings: list[FieldError] = []
    if config is not None:
        errors.extend(check_task(config.task))
        if profile is not None:
            warnings = contract_warnings(config.task, profile)

    if errors:
        raise ConfigError(errors)
    assert config is not None and profile is not None
    return LoadedExperiment(path, config, profile, pdir, settings, warnings)


def _resolve_all_settings(
    data: dict[str, Any],
    profile: ToolchainProfile,
    ctx: ValidationContext,
    path: Path,
    doc: Any,
) -> tuple[dict[str, BaseModel], list[FieldError]]:
    resolved: dict[str, BaseModel] = {}
    errors: list[FieldError] = []
    raw_evaluators = data.get("evaluators")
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
