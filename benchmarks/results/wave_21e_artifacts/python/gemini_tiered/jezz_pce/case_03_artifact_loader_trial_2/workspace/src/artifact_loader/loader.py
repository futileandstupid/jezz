"""Path-contained and byte-bounded loader for plugin manifest artifacts."""

from pathlib import Path

import icontract
from jezz.guards import ContainedPath, IdentifierStr, jezz_callable, read_bounded_text

from artifact_loader.contracts import (
    DEFAULT_MAX_MANIFEST_BYTES,
    MaxManifestBytes,
    PluginManifest,
)


@icontract.require(lambda max_bytes: 1 <= max_bytes <= 1_048_576)
@icontract.ensure(lambda result: isinstance(result, PluginManifest))
@jezz_callable
def load_plugin_manifest(
    root_dir: Path,
    relative_path: IdentifierStr,
    *,
    max_bytes: MaxManifestBytes = DEFAULT_MAX_MANIFEST_BYTES,
) -> PluginManifest:
    """Load and strictly validate a plugin manifest within ``root_dir``."""
    target = ContainedPath.from_parts(root_dir, relative_path)
    raw_json = read_bounded_text(target, max_bytes=max_bytes)
    return PluginManifest.model_validate_json(raw_json)
