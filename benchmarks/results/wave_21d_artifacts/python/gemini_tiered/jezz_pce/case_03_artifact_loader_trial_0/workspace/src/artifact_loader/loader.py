"""Path-contained and byte-bounded strict JSON plugin manifest loader."""

from pathlib import Path

import icontract
from jezz.guards import (
    ContainedPath,
    ShortText,
    jezz_callable,
    read_bounded_text,
)

from artifact_loader.contracts import (
    DEFAULT_MAX_MANIFEST_BYTES,
    ManifestMaxBytes,
    PluginManifest,
)


@icontract.require(lambda relative_path: len(relative_path) >= 1)
@icontract.require(lambda max_bytes: 1 <= max_bytes <= 1_048_576)
@icontract.ensure(lambda result: isinstance(result, PluginManifest))
@jezz_callable
def load_plugin_manifest(
    root_dir: Path,
    relative_path: ShortText,
    *,
    max_bytes: ManifestMaxBytes = DEFAULT_MAX_MANIFEST_BYTES,
) -> PluginManifest:
    """Load and strictly validate a plugin manifest within root_dir and max_bytes."""
    target = ContainedPath.from_parts(root_dir, relative_path)
    raw_text = read_bounded_text(target, max_bytes=max_bytes)
    return PluginManifest.model_validate_json(raw_text)
