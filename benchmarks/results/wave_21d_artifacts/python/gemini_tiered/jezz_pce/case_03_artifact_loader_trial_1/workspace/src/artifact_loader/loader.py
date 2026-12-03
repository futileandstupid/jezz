"""Path-contained and byte-bounded loader for plugin manifest JSON artifacts."""

from pathlib import Path

import icontract
from jezz.guards import ContainedPath, ShortText, jezz_callable, read_bounded_text

from artifact_loader.contracts import ManifestMaxBytes, PluginManifest


@icontract.require(lambda relative_path: len(relative_path.strip()) >= 1)
@icontract.require(lambda max_bytes: 1 <= max_bytes <= 1_048_576)
@icontract.ensure(lambda result: len(result.entrypoints) >= 1)
@jezz_callable
def load_plugin_manifest(
    root_dir: Path,
    relative_path: ShortText,
    *,
    max_bytes: ManifestMaxBytes = 65_536,
) -> PluginManifest:
    """Load and strictly validate a plugin manifest within ``root_dir``."""
    target = ContainedPath.from_parts(root_dir, relative_path)
    raw_text = read_bounded_text(target, max_bytes=max_bytes)
    return PluginManifest.model_validate_json(raw_text)
