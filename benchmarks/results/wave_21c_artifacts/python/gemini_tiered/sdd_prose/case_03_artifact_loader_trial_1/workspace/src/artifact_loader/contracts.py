"""Data contracts for plugin manifests."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

EntrypointStr = Annotated[
    str,
    StringConstraints(min_length=1, max_length=128),
]


class PluginManifest(BaseModel):
    """Strict schema for plugin manifest JSON artifacts."""

    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        allow_inf_nan=False,
    )

    plugin_id: str = Field(min_length=1, max_length=64)
    version_major: int = Field(ge=0, le=100)
    timeout_ms: int = Field(ge=1, le=60_000)
    entrypoints: tuple[EntrypointStr, ...] = Field(min_length=1, max_length=16)
