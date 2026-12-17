"""``acceptance/run.toml`` model (spec 3.3)."""

from __future__ import annotations

from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


class RunToml(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    image: str | None = None
    """Registry image the acceptance command runs in."""
    dockerfile: str | None = None
    """Dockerfile path inside acceptance/, when the tests need their own tooling."""
    command: list[str] = Field(min_length=1)
    """Run from the root of the workspace copy; APP_CMD holds the profile's run_cmd."""
    result_file: str = Field(min_length=1)
    """Relative to the workspace copy."""
    result_format: Literal["junit", "json"]

    @model_validator(mode="after")
    def _exactly_one_image_source(self) -> Self:
        if (self.image is None) == (self.dockerfile is None):
            raise ValueError("set exactly one of 'image' or 'dockerfile'")
        return self
