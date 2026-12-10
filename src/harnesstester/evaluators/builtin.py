"""Built-in evaluator types whose logic arrives in M1.

They are registered now with their real settings models so configs naming them validate
(AC-M0-1) and their settings are checked early. ``evaluate`` raises ``NotImplementedError``;
the pipeline records that as an error score. In M1 each class moves to its own module
(``build_test.py``, ``acceptance.py``, ...) per spec Appendix C.
"""

from __future__ import annotations

from typing import Any, ClassVar, NoReturn, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from harnesstester.config.paths import ExistingPath
from harnesstester.evaluators.base import Evaluator, NoSettings, TrialContext
from harnesstester.evaluators.registry import register
from harnesstester.profiles.models import ToolchainProfile
from harnesstester.run.records import Score


class _Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _NotYetImplemented(Evaluator):
    milestone: ClassVar[str] = "M1"

    def evaluate(self, ctx: TrialContext, settings: BaseModel) -> list[Score]:
        self._not_implemented()

    def _not_implemented(self) -> NoReturn:
        raise NotImplementedError(
            f"evaluator '{self.type}' is not implemented yet (milestone {self.milestone})"
        )


# --- arch_rules ------------------------------------------------------------------------------
class ArchRulesSettings(_Settings):
    rules: ExistingPath | None = None
    """Rules file or folder; default <task>/arch_rules/."""
    tool: str | None = None
    cmd: list[str] = Field(default_factory=list)


@register
class ArchRulesEvaluator(_NotYetImplemented):
    type = "arch_rules"
    version = "0.1.0"
    settings_model = ArchRulesSettings

    @classmethod
    def profile_defaults(cls, profile: ToolchainProfile) -> dict[str, Any]:
        if profile.arch_rules is None:
            return {}
        return {"tool": profile.arch_rules.tool, "cmd": list(profile.arch_rules.cmd)}


# --- trajectory_stats ------------------------------------------------------------------------
@register
class TrajectoryStatsEvaluator(_NotYetImplemented):
    type = "trajectory_stats"
    version = "0.1.0"
    settings_model = NoSettings
    requires_workspace = False


# --- sonarqube -------------------------------------------------------------------------------
class SonarqubeSettings(_Settings):
    needs_build: bool = False
    build_cmd: list[str] = Field(default_factory=list)
    properties: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.needs_build and not self.build_cmd:
            raise ValueError("build_cmd is required when needs_build is true")
        return self


@register
class SonarqubeEvaluator(_NotYetImplemented):
    type = "sonarqube"
    version = "0.1.0"
    settings_model = SonarqubeSettings

    @classmethod
    def profile_defaults(cls, profile: ToolchainProfile) -> dict[str, Any]:
        return {
            "needs_build": profile.sonar.needs_build,
            "build_cmd": list(profile.sonar.build_cmd),
            "properties": dict(profile.sonar.properties),
        }


# --- command ---------------------------------------------------------------------------------
class CommandSettings(_Settings):
    image: str | None = None
    """Image the command runs in."""
    script: ExistingPath | None = None
    """Script mounted into the container; gets the workspace path as its argument."""
    command: list[str] = Field(default_factory=list)
    """Alternative to script: an explicit command."""

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.script is None and not self.command:
            raise ValueError("set 'script' or 'command'")
        return self


@register
class CommandEvaluator(_NotYetImplemented):
    type = "command"
    version = "0.1.0"
    settings_model = CommandSettings
