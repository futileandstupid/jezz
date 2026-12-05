"""Strict data contracts for the artifact_loader package."""

from typing import Annotated, Final

from pydantic import BaseModel, Field

from jezz.guards import STRICT_FROZEN_CONFIG

type PluginId = Annotated[str, Field(min_length=1, max_length=64)]
type VersionMajor = Annotated[int, Field(ge=0, le=100)]
type TimeoutMs = Annotated[int, Field(ge=1, le=60_000)]
type EntrypointName = Annotated[str, Field(min_length=1, max_length=128)]
type EntrypointTuple = Annotated[
    tuple[EntrypointName, ...],
    Field(min_length=1, max_length=16),
]
type ManifestMaxBytes = Annotated[int, Field(ge=1, le=1_048_576)]

DEFAULT_MANIFEST_MAX_BYTES: Final[ManifestMaxBytes] = 65_536


class PluginManifest(BaseModel):
    """Strict schema for a JSON plugin manifest."""

    model_config = STRICT_FROZEN_CONFIG

    plugin_id: PluginId
    version_major: VersionMajor
    timeout_ms: TimeoutMs
    entrypoints: EntrypointTuple
