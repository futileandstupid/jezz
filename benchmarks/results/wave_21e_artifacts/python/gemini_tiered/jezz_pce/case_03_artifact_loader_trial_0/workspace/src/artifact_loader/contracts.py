"""Strict data contracts for plugin manifest loading."""

from typing import Annotated

from jezz.guards import STRICT_FROZEN_CONFIG
from pydantic import BaseModel, Field

type PluginId = Annotated[str, Field(min_length=1, max_length=64)]
type VersionMajor = Annotated[int, Field(ge=0, le=100)]
type TimeoutMs = Annotated[int, Field(ge=1, le=60_000)]
type EntrypointStr = Annotated[str, Field(min_length=1, max_length=128)]
type EntrypointTuple = Annotated[
    tuple[EntrypointStr, ...], Field(min_length=1, max_length=16)
]
type MaxManifestBytes = Annotated[int, Field(ge=1, le=1_048_576)]


class PluginManifest(BaseModel):
    """Strict, immutable schema for a plugin manifest artifact."""

    model_config = STRICT_FROZEN_CONFIG

    plugin_id: PluginId
    version_major: VersionMajor
    timeout_ms: TimeoutMs
    entrypoints: EntrypointTuple


__all__ = [
    "EntrypointStr",
    "EntrypointTuple",
    "MaxManifestBytes",
    "PluginId",
    "PluginManifest",
    "TimeoutMs",
    "VersionMajor",
]
