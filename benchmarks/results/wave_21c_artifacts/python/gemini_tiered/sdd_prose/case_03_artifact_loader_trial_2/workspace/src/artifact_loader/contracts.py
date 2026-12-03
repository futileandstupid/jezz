from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints


class PluginManifest(BaseModel):
    """Strict schema contract for plugin manifest JSON artifacts."""

    model_config = ConfigDict(
        strict=True,
        extra="forbid",
        allow_inf_nan=False,
    )

    plugin_id: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    version_major: Annotated[int, Field(ge=0, le=100)]
    timeout_ms: Annotated[int, Field(ge=1, le=60_000)]
    entrypoints: Annotated[
        tuple[Annotated[str, StringConstraints(min_length=1, max_length=128)], ...],
        Field(min_length=1, max_length=16),
    ]
