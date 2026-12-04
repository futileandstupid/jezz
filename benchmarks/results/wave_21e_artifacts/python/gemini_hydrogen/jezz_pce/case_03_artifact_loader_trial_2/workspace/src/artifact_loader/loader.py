"""Path-contained and byte-bounded loader for plugin manifest JSON artifacts."""

from pathlib import Path
from typing import Annotated

import icontract
from pydantic import Field

from artifact_loader.contracts import PluginManifest
from jezz.guards import (
    ContainedPath,
    ShortText,
    jezz_callable,
    read_bounded_text,
)

type ManifestMaxBytes = Annotated[int, Field(ge=1, le=1_048_576)]


@icontract.require(lambda relative_path: len(relative_path) >= 1)
@icontract.require(lambda max_bytes: 1 <= max_bytes <= 1_048_576)
@icontract.ensure(lambda result: isinstance(result, PluginManifest))
@jezz_callable
def load_plugin_manifest(
    root_dir: Path,
    relative_path: ShortText,
    *,
    max_bytes: ManifestMaxBytes = 65_536,
) -> PluginManifest:
    """Load and strictly validate a plugin manifest within ``root_dir``."""
    target = ContainedPath.from_parts(root_dir, relative_path)
    raw_json = read_bounded_text(target, max_bytes=max_bytes)
    return PluginManifest.model_validate_json(raw_json)
