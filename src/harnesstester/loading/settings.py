"""Merge profile defaults with evaluator settings (FR-PROF-2).

The merge is shallow and field by field: every top-level settings key the user sets replaces
the profile default for that key; nested maps are replaced as a whole.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel

from harnesstester.config.context import ValidationContext
from harnesstester.profiles.models import ToolchainProfile

if TYPE_CHECKING:
    from harnesstester.evaluators.base import Evaluator


def merge_settings(defaults: Mapping[str, Any], overrides: Mapping[str, Any]) -> dict[str, Any]:
    return {**defaults, **overrides}


def resolve_settings(
    evaluator_cls: type[Evaluator],
    profile: ToolchainProfile,
    settings: Mapping[str, Any],
    context: ValidationContext | None = None,
) -> BaseModel:
    """Validate profile defaults overridden by ``settings`` against the evaluator's model.

    Raises ``pydantic.ValidationError`` with locations relative to the settings mapping.
    """
    merged = merge_settings(evaluator_cls.profile_defaults(profile), settings)
    return evaluator_cls.settings_model.model_validate(merged, context=context)
