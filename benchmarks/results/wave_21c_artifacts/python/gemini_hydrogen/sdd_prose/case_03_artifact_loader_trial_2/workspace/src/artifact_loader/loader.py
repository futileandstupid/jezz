"""Secure, bounded loader for plugin manifest JSON files."""

from pathlib import Path

from artifact_loader.contracts import PluginManifest

MIN_MANIFEST_BYTES: int = 1
MAX_MANIFEST_BYTES: int = 1_048_576
DEFAULT_MAX_BYTES: int = 65_536


def load_plugin_manifest(
    root_dir: Path,
    relative_path: str,
    *,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> PluginManifest:
    """Load and strictly validate a plugin manifest JSON file confined to root_dir."""
    if (
        isinstance(max_bytes, bool)
        or not isinstance(max_bytes, int)
        or not (MIN_MANIFEST_BYTES <= max_bytes <= MAX_MANIFEST_BYTES)
    ):
        raise ValueError(
            f"max_bytes must be an int between {MIN_MANIFEST_BYTES} and {MAX_MANIFEST_BYTES}, got {max_bytes!r}"
        )

    if not isinstance(relative_path, str) or not relative_path:
        raise ValueError("relative_path must be a non-empty string")

    if Path(relative_path).is_absolute():
        raise ValueError(f"relative_path must not be an absolute path: {relative_path!r}")

    if not isinstance(root_dir, Path):
        raise ValueError(f"root_dir must be a pathlib.Path, got {type(root_dir).__name__}")

    try:
        resolved_root = root_dir.resolve()
    except (OSError, RuntimeError) as exc:
        raise ValueError(f"Failed to resolve root_dir {root_dir!r}: {exc}") from exc

    if not resolved_root.exists() or not resolved_root.is_dir():
        raise ValueError(f"root_dir does not exist or is not a directory: {resolved_root!r}")

    candidate = resolved_root / relative_path
    try:
        resolved_target = candidate.resolve()
    except (OSError, RuntimeError) as exc:
        raise ValueError(f"Failed to resolve target path {candidate!r}: {exc}") from exc

    if not resolved_target.is_relative_to(resolved_root) or resolved_target == resolved_root:
        raise ValueError(f"Target path escapes root_dir: {relative_path!r}")

    if not resolved_target.exists() or not resolved_target.is_file():
        raise ValueError(f"Target manifest does not exist or is not a regular file: {resolved_target!r}")

    try:
        with resolved_target.open("rb") as f:
            raw_bytes = f.read(max_bytes + 1)
    except OSError as exc:
        raise ValueError(f"Failed to read manifest file {resolved_target!r}: {exc}") from exc

    if len(raw_bytes) > max_bytes:
        raise ValueError(f"Manifest file exceeds max_bytes limit of {max_bytes} bytes")

    return PluginManifest.model_validate_json(raw_bytes)
