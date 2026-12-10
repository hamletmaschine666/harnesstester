from __future__ import annotations

import pytest
from pydantic import ValidationError

from harnesstester.evaluators.arch_judge import ArchJudgeEvaluator
from harnesstester.evaluators.build_test import BuildTestEvaluator, BuildTestSettings
from harnesstester.evaluators.builtin import (
    SonarqubeEvaluator,
    SonarqubeSettings,
)
from harnesstester.profiles.loader import load_profile
from harnesstester.profiles.models import ToolchainProfile
from harnesstester.profiles.resolve import resolve_settings
from tests.conftest import REPO_ROOT


@pytest.fixture
def profile() -> ToolchainProfile:
    return load_profile(REPO_ROOT / "profiles", "java-maven")


def test_ac_m0_7_override_eval_image_only(profile: ToolchainProfile) -> None:
    """AC-M0-7: the override wins; every other field comes from the profile."""
    settings = resolve_settings(BuildTestEvaluator, profile, {"image": "custom/maven:latest"})
    assert isinstance(settings, BuildTestSettings)
    assert settings.image == "custom/maven:latest"
    assert settings.command == profile.test_cmd
    assert settings.junit_reports == profile.junit_reports
    assert settings.coverage_report == profile.coverage.path
    assert settings.coverage_format == profile.coverage.format


def test_no_overrides_takes_profile(profile: ToolchainProfile) -> None:
    settings = resolve_settings(BuildTestEvaluator, profile, {})
    assert isinstance(settings, BuildTestSettings)
    assert settings.image == profile.eval_image


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("command", ["mvn", "verify"]),
        ("junit_reports", "out/*.xml"),
        ("coverage_report", "cov.xml"),
        ("coverage_format", "cobertura"),
    ],
)
def test_each_build_test_field_overridable(
    profile: ToolchainProfile, key: str, value: object
) -> None:
    settings = resolve_settings(BuildTestEvaluator, profile, {key: value})
    assert getattr(settings, key) == value
    assert getattr(settings, "image") == profile.eval_image  # noqa: B009


def test_unknown_setting_rejected(profile: ToolchainProfile) -> None:
    with pytest.raises(ValidationError) as exc:
        resolve_settings(BuildTestEvaluator, profile, {"imagee": "x"})
    assert exc.value.errors()[0]["loc"] == ("imagee",)


def test_nested_map_replaced_whole(profile: ToolchainProfile) -> None:
    settings = resolve_settings(SonarqubeEvaluator, profile, {"properties": {"a": "b"}})
    assert isinstance(settings, SonarqubeSettings)
    assert settings.properties == {"a": "b"}
    assert settings.build_cmd == profile.sonar.build_cmd


def test_judge_globs_from_profile(profile: ToolchainProfile, tmp_path: object) -> None:
    rubric = REPO_ROOT / "prompts" / "arch_judge.md"
    settings = resolve_settings(
        ArchJudgeEvaluator,
        profile,
        {"judges": ["a/b"], "rubric": str(rubric), "taxonomy": ["layered", "other"]},
    )
    assert getattr(settings, "judge_include") == profile.judge_include  # noqa: B009


def test_taxonomy_must_include_other(profile: ToolchainProfile) -> None:
    rubric = REPO_ROOT / "prompts" / "arch_judge.md"
    with pytest.raises(ValidationError, match="'other'"):
        resolve_settings(
            ArchJudgeEvaluator,
            profile,
            {"judges": ["a/b"], "rubric": str(rubric), "taxonomy": ["layered"]},
        )
