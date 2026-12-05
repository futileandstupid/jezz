"""Path-contained and byte-bounded strict JSON plugin manifest loader."""

from pathlib import Path

import icontract
from jezz.guards import ContainedPath, ShortText, jezz_callable, read_bounded_text

from artifact_loader.contracts import ManifestByteLimit, PluginManifest


@icontract.require(lambda relative_path: len(relative_path) > 0)
@icontract.require(lambda max_bytes: 1 <= max_bytes <= 1_048_576)
@icontract.ensure(lambda result: isinstance(result, PluginManifest))
@jezz_callable
def load_plugin_manifest(
    root_dir: Path,
    relative_path: ShortText,
    *,
    max_bytes: ManifestByteLimit = 65_536,
) -> PluginManifest:
    """Load and strictly validate a PluginManifest from a path confined under root_dir."""
    target = ContainedPath.from_parts(root_dir, relative_path)
    raw_json = read_bounded_text(target, max_bytes=max_bytes)
    return PluginManifest.model_validate_json(raw_json)
