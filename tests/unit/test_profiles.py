from __future__ import annotations

from pathlib import Path

import pytest

from harnesstester.errors import ConfigError
from harnesstester.profiles.loader import (
    find_profiles_dir,
    list_profiles,
    load_profile,
    load_profile_file,
)
from tests.conftest import REPO_ROOT


def test_java_maven_profile_loads() -> None:
    profile = load_profile(REPO_ROOT / "profiles", "java-maven")
    assert profile.language == "java"
    assert profile.coverage.format == "jacoco"
    assert profile.sonar.needs_build is True
    assert profile.arch_rules is not None and profile.arch_rules.tool == "archunit"
    assert profile.run_cmd == ["java", "-jar", "target/app.jar"]


def test_list_profiles() -> None:
    assert "java-maven" in list_profiles(REPO_ROOT / "profiles")
    assert list_profiles(REPO_ROOT / "does-not-exist") == []


def test_broken_profile_reports_field_paths(tmp_path: Path) -> None:
    text = (REPO_ROOT / "profiles" / "java-maven.yaml").read_text(encoding="utf-8")
    text = text.replace("format: jacoco", "format: lcov").replace("language: java", "language: go")
    path = tmp_path / "java-maven.yaml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ConfigError) as exc:
        load_profile_file(path)
    paths = {e.path for e in exc.value.errors}
    assert {"language", "coverage.format"} <= paths
    assert all(e.file == path and e.line is not None for e in exc.value.errors)


def test_profile_name_must_match_file_name(tmp_path: Path) -> None:
    text = (REPO_ROOT / "profiles" / "java-maven.yaml").read_text(encoding="utf-8")
    path = tmp_path / "java-other.yaml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ConfigError, match="must equal the file name"):
        load_profile_file(path)


def test_missing_profile(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="not found"):
        load_profile(tmp_path, "nope")


def test_find_profiles_dir_order(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "profiles").mkdir()
    cfg_dir = tmp_path / "a" / "b"
    cfg_dir.mkdir(parents=True)
    cfg = cfg_dir / "x.yaml"
    assert find_profiles_dir(cfg) == tmp_path / "profiles"
    override = tmp_path / "override"
    assert find_profiles_dir(cfg, override) == override
    (tmp_path / "profiles").rmdir()
    assert find_profiles_dir(cfg, fallback=tmp_path / "cwd") == tmp_path / "cwd" / "profiles"
    assert find_profiles_dir(cfg) == cfg_dir / "profiles"


def test_profiles_dir_option_then_environment(tmp_path: Path) -> None:
    from harnesstester.compose import HostEnvironment, profiles_dir

    cfg = tmp_path / "x.yaml"
    env_dir = tmp_path / "envprofiles"
    host = HostEnvironment(
        process={"HARNESSTESTER_PROFILES_DIR": str(env_dir)},
        merged={},
        cwd=tmp_path,
        home=tmp_path,
        host_user=None,
    )
    assert profiles_dir(host, cfg, None) == env_dir
    assert profiles_dir(host, cfg, tmp_path / "opt") == tmp_path / "opt"
