"""Toolchain profile models (spec section 5)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class CoverageSpec(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    format: Literal["jacoco", "cobertura"]
    path: str = Field(min_length=1)
    """Glob relative to the workspace."""


class SonarSpec(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    needs_build: bool = False
    build_cmd: list[str] = Field(default_factory=list)
    properties: dict[str, str] = Field(default_factory=dict)


class ToolSpec(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    tool: str = Field(min_length=1)
    """archunit, dependency-cruiser, import-linter, pit, stryker, mutmut."""
    cmd: list[str] = Field(default_factory=list)
    """Optional override of the evaluator's default invocation."""


class ToolchainProfile(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(pattern=r"^[a-z0-9-]+$")
    language: Literal["java", "typescript", "python"]
    agent_base_image: str = Field(min_length=1)
    """FROM line for task environments."""
    eval_image: str = Field(min_length=1)
    """Image for build_test, acceptance build, arch_rules."""
    build_cmd: list[str] = Field(min_length=1)
    test_cmd: list[str] = Field(min_length=1)
    """Must produce JUnit XML and a coverage report."""
    run_cmd: list[str] = Field(min_length=1)
    """Starts the built app; acceptance gets it as APP_CMD."""
    junit_reports: str = Field(min_length=1)
    coverage: CoverageSpec
    sonar: SonarSpec
    arch_rules: ToolSpec | None = None
    mutation: ToolSpec | None = None
    """M2."""
    judge_include: list[str] = Field(min_length=1)
    judge_exclude: list[str] = Field(default_factory=list)
    instruction_contract: str = Field(min_length=1)
    """Toolchain rules the task's instruction.md must state."""
    cache_dirs: list[str] = Field(default_factory=list)
    """Container paths of dependency caches (e.g. /root/.m2), kept in named Docker volumes so
    evaluators don't download every dependency for every trial (added field)."""
