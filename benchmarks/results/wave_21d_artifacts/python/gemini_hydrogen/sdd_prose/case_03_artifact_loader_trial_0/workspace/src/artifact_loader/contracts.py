from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

EntrypointStr = Annotated[str, Field(min_length=1, max_length=128)]


class PluginManifest(BaseModel):
    """Strict, closed schema for plugin manifest JSON artifacts."""

    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        allow_inf_nan=False,
    )

    plugin_id: Annotated[str, Field(min_length=1, max_length=64)]
    version_major: Annotated[int, Field(ge=0, le=100)]
    timeout_ms: Annotated[int, Field(ge=1, le=60_000)]
    entrypoints: Annotated[tuple[EntrypointStr, ...], Field(min_length=1, max_length=16)]
