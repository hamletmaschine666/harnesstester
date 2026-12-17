"""Find, list and load toolchain profiles from a ``profiles/`` directory (FR-PROF-1)."""

from __future__ import annotations

from pathlib import Path

from pydantic import ValidationError
from ruamel.yaml.error import YAMLError

from harnesstester.config.errors_convert import field_errors
from harnesstester.config.yaml_io import load_yaml
from harnesstester.errors import ConfigError, FieldError
from harnesstester.profiles.models import ToolchainProfile

PROFILES_DIR_ENV = "HARNESSTESTER_PROFILES_DIR"
PROFILES_DIR_NAME = "profiles"
PROFILE_SUFFIX = ".yaml"


def find_profiles_dir(
    config_path: Path, override: Path | None = None, fallback: Path | None = None
) -> Path:
    """Locate the profiles directory.

    Order: explicit ``override`` (``--profiles-dir`` or ``$HARNESSTESTER_PROFILES_DIR``, chosen
    by the CLI) > the first ``profiles/`` directory walking up from the config file's directory >
    ``fallback/profiles`` (the CLI passes the current folder) > ``profiles/`` next to the config.
    """
    if override is not None:
        return override.resolve()
    for parent in config_path.resolve().parents:
        candidate = parent / PROFILES_DIR_NAME
        if candidate.is_dir():
            return candidate
    return ((fallback or config_path.resolve().parent) / PROFILES_DIR_NAME).resolve()


def list_profiles(profiles_dir: Path) -> list[str]:
    if not profiles_dir.is_dir():
        return []
    return sorted(p.stem for p in profiles_dir.glob(f"*{PROFILE_SUFFIX}") if p.is_file())


def profile_path(profiles_dir: Path, name: str) -> Path:
    return profiles_dir / f"{name}{PROFILE_SUFFIX}"


def load_profile_file(path: Path) -> ToolchainProfile:
    """Load and validate one profile file; errors carry the file and field path."""
    try:
        doc = load_yaml(path)
    except (OSError, YAMLError) as exc:
        raise ConfigError([FieldError(path, "", f"cannot read profile: {exc}")]) from exc
    if not isinstance(doc.data, dict):
        raise ConfigError([FieldError(path, "", "profile must be a YAML mapping")])
    try:
        profile = ToolchainProfile.model_validate(doc.data)
    except ValidationError as exc:
        raise ConfigError(field_errors(exc, file=path, doc=doc)) from exc
    if profile.name != path.stem:
        pos = doc.locate(["name"])
        raise ConfigError(
            [
                FieldError(
                    path,
                    "name",
                    f"profile name '{profile.name}' must equal the file name '{path.stem}'",
                    line=pos[0] if pos else None,
                    col=pos[1] if pos else None,
                )
            ]
        )
    return profile


def load_profile(profiles_dir: Path, name: str) -> ToolchainProfile:
    path = profile_path(profiles_dir, name)
    if not path.is_file():
        available = ", ".join(list_profiles(profiles_dir)) or "none"
        raise ConfigError(
            [FieldError(path, "", f"profile '{name}' not found (available: {available})")]
        )
    return load_profile_file(path)
