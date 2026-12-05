"""Path-contained and byte-bounded loader for plugin manifests."""

from pathlib import Path

import icontract
from jezz.guards import (
    ContainedPath,
    ShortText,
    jezz_callable,
    read_bounded_text,
)

from artifact_loader.contracts import ManifestMaxBytes, PluginManifest


@icontract.require(lambda relative_path: len(relative_path.strip()) > 0)
@icontract.require(lambda max_bytes: 1 <= max_bytes <= 1_048_576)
@icontract.ensure(
    lambda result: len(result.plugin_id) >= 1 and len(result.entrypoints) >= 1
)
@jezz_callable
def load_plugin_manifest(
    root_dir: Path,
    relative_path: ShortText,
    *,
    max_bytes: ManifestMaxBytes = 65_536,
) -> PluginManifest:
    """Load and strictly validate a plugin manifest within root_dir."""
    contained = ContainedPath.from_parts(root_dir, relative_path)
    raw_json = read_bounded_text(contained, max_bytes=max_bytes)
    return PluginManifest.model_validate_json(raw_json)
