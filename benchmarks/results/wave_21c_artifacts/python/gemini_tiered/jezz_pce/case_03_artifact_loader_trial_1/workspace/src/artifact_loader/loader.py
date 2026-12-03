"""Path-contained, byte-bounded loader for strict JSON plugin manifests."""

from __future__ import annotations

from pathlib import Path

import icontract
from jezz.guards import (
    ContainedPath,
    IdentifierStr,
    jezz_callable,
    read_bounded_text,
)

from artifact_loader.contracts import ManifestMaxBytes, PluginManifest


@icontract.require(lambda max_bytes: 1 <= max_bytes <= 1_048_576)
@icontract.require(lambda relative_path: len(relative_path.strip()) >= 1)
@icontract.ensure(lambda result: len(result.entrypoints) >= 1)
@jezz_callable
def load_plugin_manifest(
    root_dir: Path,
    relative_path: IdentifierStr,
    *,
    max_bytes: ManifestMaxBytes = 65_536,
) -> PluginManifest:
    """Load and strictly validate a JSON plugin manifest within ``root_dir``.

    Canonicalizes ``relative_path`` under ``root_dir`` (rejecting traversal,
    outside absolute paths, and escaping symlinks), enforces ``max_bytes``
    before parsing, and validates directly via ``PluginManifest.model_validate_json``.
    """
    target = ContainedPath.from_parts(root_dir, relative_path)
    raw_json = read_bounded_text(target, max_bytes=max_bytes)
    return PluginManifest.model_validate_json(raw_json)
