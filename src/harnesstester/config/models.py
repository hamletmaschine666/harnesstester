"""Experiment configuration models (spec section 5)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationInfo,
    field_validator,
)

from harnesstester.config.context import get_context
from harnesstester.config.paths import ExistingPath, ResolvedPath
from harnesstester.config.slugs import agent_slug

ENV_NAME_PATTERN = r"^[A-Za-z_][A-Za-z0-9_]*$"


class AgentSpec(BaseModel):
    """One harness + model combination."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    harness: str = Field(min_length=1)
    """Harbor agent name, e.g. "opencode", "goose", "openhands"."""
    model: str = Field(min_length=1)
    """provider/model as Harbor expects it."""
    args: dict[str, Any] = Field(default_factory=dict)
    """Passed through to the Harbor agent unchanged."""
    env: list[str] = Field(default_factory=list)
    """Names of environment variables to forward; values are never stored."""
    label: str | None = None
    """Display name in reports."""

    @field_validator("env")
    @classmethod
    def _env_names(cls, names: list[str]) -> list[str]:
        bad = [n for n in names if not re.match(ENV_NAME_PATTERN, n)]
        if bad:
            raise ValueError(
                f"env must list variable names, not values; invalid name(s): {', '.join(bad)}"
            )
        return names

    @field_validator("harness")
    @classmethod
    def _known_harness(cls, harness: str, info: ValidationInfo) -> str:
        ctx = get_context(info)
        if ctx is not None and ctx.harnesses is not None and harness not in ctx.harnesses:
            known = ", ".join(sorted(ctx.harnesses))
            raise ValueError(
                f"harness '{harness}' is not supported by the executor (supported: {known})"
            )
        return harness

    @property
    def slug(self) -> str:
        return agent_slug(self.harness, self.model)


class EvaluatorSpec(BaseModel):
    """One evaluator instance in an experiment."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    type: str = Field(min_length=1)
    """Registry key: build_test, acceptance, arch_judge, sonarqube, ..."""
    name: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_.-]+$")
    """Defaults to type; unique within an experiment. Names the file scores/<name>.json."""
    settings: dict[str, Any] = Field(default_factory=dict)
    """Validated by the evaluator's own settings model; overrides profile defaults."""

    @field_validator("type")
    @classmethod
    def _known_type(cls, value: str, info: ValidationInfo) -> str:
        ctx = get_context(info)
        if ctx is not None and ctx.evaluator_types is not None and value not in ctx.evaluator_types:
            known = ", ".join(sorted(ctx.evaluator_types))
            raise ValueError(f"unknown evaluator type '{value}' (known: {known})")
        return value

    @property
    def instance_name(self) -> str:
        return self.name or self.type


class ExperimentConfig(BaseModel):
    """A declarative experiment: one task, one profile, agents x repeats, evaluators."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(pattern=r"^[a-z0-9-]+$")
    description: str = ""
    task: ExistingPath
    """Harbor task folder; relative paths resolve against the config file's directory."""
    profile: str = Field(min_length=1)
    """Name of a file in profiles/, e.g. "java-maven"."""
    agents: list[AgentSpec] = Field(min_length=1)
    repeats: int = Field(default=1, ge=1)
    concurrency: int = Field(default=2, ge=1)
    timeout_minutes: int | None = Field(default=None, ge=1)
    """Overrides the agent timeout in task.toml when set."""
    evaluators: list[EvaluatorSpec] = Field(default_factory=list)
    results_dir: ResolvedPath = Path("results")

    @field_validator("profile")
    @classmethod
    def _known_profile(cls, value: str, info: ValidationInfo) -> str:
        ctx = get_context(info)
        if ctx is not None and ctx.profiles is not None and value not in ctx.profiles:
            available = ", ".join(sorted(ctx.profiles)) or "none"
            raise ValueError(f"unknown profile '{value}' (available: {available})")
        return value

    @field_validator("agents")
    @classmethod
    def _unique_agents(cls, agents: list[AgentSpec]) -> list[AgentSpec]:
        seen: dict[str, int] = {}
        problems: list[str] = []
        for i, agent in enumerate(agents):
            slug = agent.slug
            if slug in seen:
                problems.append(
                    f"agents.{i} duplicates agents.{seen[slug]} "
                    f"(harness '{agent.harness}', model '{agent.model}' "
                    f"-> trial IDs '{slug}__r<k>')"
                )
            else:
                seen[slug] = i
        if problems:
            raise ValueError("; ".join(problems))
        return agents

    @field_validator("evaluators")
    @classmethod
    def _unique_evaluator_names(cls, evaluators: list[EvaluatorSpec]) -> list[EvaluatorSpec]:
        seen: dict[str, int] = {}
        problems: list[str] = []
        for i, ev in enumerate(evaluators):
            name = ev.instance_name
            if name in seen:
                problems.append(
                    f"evaluators.{i} has the same name '{name}' as evaluators.{seen[name]}; "
                    "set a unique 'name'"
                )
            else:
                seen[name] = i
        if problems:
            raise ValueError("; ".join(problems))
        return evaluators
