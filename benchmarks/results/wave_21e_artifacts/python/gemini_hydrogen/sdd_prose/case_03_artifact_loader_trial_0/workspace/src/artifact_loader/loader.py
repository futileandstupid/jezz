from pathlib import Path

from artifact_loader.contracts import PluginManifest

MIN_MAX_BYTES: int = 1
MAX_MAX_BYTES: int = 1_048_576
DEFAULT_MAX_BYTES: int = 65_536


def load_plugin_manifest(
    root_dir: Path,
    relative_path: str,
    *, max_bytes: int = DEFAULT_MAX_BYTES,
) -> PluginManifest:
    """Load and validate a PluginManifest confined within root_dir."""
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int):
        raise ValueError("max_bytes must be an integer, not bool")
    if max_bytes < MIN_MAX_BYTES or max_bytes > MAX_MAX_BYTES:
        raise ValueError(
            f"max_bytes must be between {MIN_MAX_BYTES} and {MAX_MAX_BYTES}, got {max_bytes}"
        )

    if not isinstance(relative_path, str) or not relative_path:
        raise ValueError("relative_path must be a non-empty string")

    if not isinstance(root_dir, Path):
        raise ValueError("root_dir must be a pathlib.Path")

    canonical_root = root_dir.resolve()
    if not canonical_root.exists():
        raise FileNotFoundError(f"root_dir does not exist: {canonical_root}")
    if not canonical_root.is_dir():
        raise NotADirectoryError(f"root_dir is not a directory: {canonical_root}")

    candidate_path = canonical_root / relative_path
    resolved_target = candidate_path.resolve()

    if not resolved_target.is_relative_to(canonical_root):
        raise ValueError(f"Path escapes trusted root_dir: {relative_path!r}")

    if not resolved_target.exists():
        raise FileNotFoundError(f"Manifest file does not exist: {resolved_target}")
    if not resolved_target.is_file():
        raise ValueError(f"Manifest path is not a regular file: {resolved_target}")

    with resolved_target.open("rb") as handle:
        raw_bytes = handle.read(max_bytes + 1)

    if len(raw_bytes) > max_bytes:
        raise ValueError(
            f"Manifest file exceeds max_bytes limit of {max_bytes} bytes"
        )

    return PluginManifest.model_validate_json(raw_bytes)
