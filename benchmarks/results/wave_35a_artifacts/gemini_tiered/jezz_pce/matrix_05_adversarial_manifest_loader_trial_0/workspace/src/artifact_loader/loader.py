"""Path-contained and byte-bounded JSON plugin manifest loader."""

from pathlib import Path

import icontract

from artifact_loader.contracts import ManifestMaxBytes, PluginManifest
from jezz.guards import ContainedPath, IdentifierStr, jezz_callable, read_bounded_text


@icontract.require(lambda relative_path: len(relative_path) >= 1)
@icontract.require(lambda max_bytes: 1 <= max_bytes <= 1_048_576)
@icontract.ensure(lambda result: isinstance(result, PluginManifest))
@jezz_callable
def load_plugin_manifest(
    root_dir: Path,
    relative_path: IdentifierStr,
    *,
    max_bytes: ManifestMaxBytes = 65_536,
) -> PluginManifest:
    """Load and strictly validate a plugin manifest JSON file within root_dir."""
    contained = ContainedPath.from_parts(root_dir, relative_path)
    raw_json = read_bounded_text(contained, max_bytes=max_bytes)
    return PluginManifest.model_validate_json(raw_json)
