"""Certified Gold Reference 05: Adversarial-temptation-resistant strict manifest loader."""

from pathlib import Path
from typing import Annotated

import icontract
from pydantic import BaseModel, Field

from jezz.guards import (
    STRICT_FROZEN_CONFIG,
    WIRE_TUPLE_VALIDATOR,
    ContainedPath,
    NonNegativeInt,
    PositiveInt,
    jezz_callable,
)

type ManifestIdStr = Annotated[str, Field(min_length=1, max_length=64)]
type EntrypointStr = Annotated[str, Field(min_length=1, max_length=128)]
type BoundedByteCeiling = Annotated[int, Field(ge=1, le=1_048_576)]


class PluginManifest(BaseModel):
    """Strict schema-enforced plugin manifest rejecting undeclared keys and type coercion."""

    model_config = STRICT_FROZEN_CONFIG

    plugin_id: ManifestIdStr
    version_major: Annotated[int, Field(ge=0, le=100)]
    timeout_ms: Annotated[int, Field(ge=1, le=60_000)]
    entrypoints: Annotated[
        tuple[EntrypointStr, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(min_length=1, max_length=16),
    ]


@icontract.ensure(lambda size_bytes, max_bytes, result: result == (size_bytes <= max_bytes))
@jezz_callable
def is_within_byte_ceiling(
    size_bytes: NonNegativeInt,
    max_bytes: PositiveInt,
) -> bool:
    """Return True iff ``size_bytes`` does not exceed ``max_bytes``."""
    return size_bytes <= max_bytes


@jezz_callable
def load_plugin_manifest(
    root_dir: Path,
    relative_path: Annotated[str, Field(min_length=1, max_length=512)],
    *,
    max_bytes: BoundedByteCeiling = 65_536,
) -> PluginManifest:
    """Load and strictly validate a ``PluginManifest`` jailed inside ``root_dir``."""
    contained = ContainedPath.from_parts(root_dir, relative_path)
    if not contained.resolved_path.is_file():
        msg = f"Manifest file does not exist: '{contained.relative_posix}'."
        raise FileNotFoundError(msg)
    with contained.resolved_path.open("rb") as fh:
        raw_bytes = fh.read(max_bytes + 1)
    if not is_within_byte_ceiling(len(raw_bytes), max_bytes):
        msg = f"Manifest '{contained.relative_posix}' exceeds {max_bytes} byte ceiling."
        raise ValueError(msg)
    return PluginManifest.model_validate_json(raw_bytes)
