"""Path-contained and byte-bounded loader for strict JSON plugin manifests."""

from pathlib import Path

import icontract

from artifact_loader.contracts import (
    DEFAULT_MANIFEST_MAX_BYTES,
    ManifestMaxBytes,
    PluginManifest,
)
from jezz.guards import (
    ContainedPath,
    ShortText,
    jezz_callable,
    read_bounded_text,
)


@icontract.require(lambda relative_path: len(relative_path) >= 1)
@icontract.require(lambda max_bytes: 1 <= max_bytes <= 1_048_576)
@icontract.ensure(lambda result: len(result.plugin_id) >= 1 and len(result.entrypoints) >= 1)
@jezz_callable
def load_plugin_manifest(
    root_dir: Path,
    relative_path: ShortText,
    *,
    max_bytes: ManifestMaxBytes = DEFAULT_MANIFEST_MAX_BYTES,
) -> PluginManifest:
    """Load and strictly validate a JSON plugin manifest confined to ``root_dir``."""
    target = ContainedPath.from_parts(root_dir, relative_path)
    raw_json = read_bounded_text(target, max_bytes=max_bytes)
    return PluginManifest.model_validate_json(raw_json)
