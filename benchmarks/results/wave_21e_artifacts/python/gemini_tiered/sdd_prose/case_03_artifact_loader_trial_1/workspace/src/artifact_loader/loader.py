from pathlib import Path

from artifact_loader.contracts import PluginManifest

MIN_MAX_BYTES: int = 1
MAX_MAX_BYTES: int = 1_048_576
DEFAULT_MAX_BYTES: int = 65_536


def _validate_max_bytes(max_bytes: int) -> None:
    """Validate that max_bytes is a strict int within 1..1_048_576."""
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int):
        raise ValueError("max_bytes must be an int (not bool)")
    if max_bytes < MIN_MAX_BYTES or max_bytes > MAX_MAX_BYTES:
        raise ValueError(
            f"max_bytes must be between {MIN_MAX_BYTES} and {MAX_MAX_BYTES}, got {max_bytes}"
        )


def _resolve_confined_file(root_dir: Path, relative_path: str) -> Path:
    """Resolve relative_path inside canonicalized root_dir and verify it is a regular file."""
    if not isinstance(root_dir, Path):
        raise ValueError("root_dir must be a pathlib.Path")

    try:
        canonical_root = root_dir.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise ValueError(f"root_dir does not exist or cannot be resolved: {root_dir}") from exc

    if not canonical_root.is_dir():
        raise ValueError(f"root_dir is not an existing directory: {root_dir}")

    if not isinstance(relative_path, str) or relative_path == "" or "\x00" in relative_path:
        raise ValueError("relative_path must be a non-empty string without NUL bytes")

    candidate = canonical_root / Path(relative_path)
    try:
        resolved_target = candidate.resolve(strict=False)
    except (OSError, RuntimeError) as exc:
        raise ValueError(f"Failed to resolve target path: {relative_path!r}") from exc

    if not resolved_target.is_relative_to(canonical_root):
        raise ValueError(f"Target path escapes root_dir: {relative_path!r}")

    if not resolved_target.exists() or not resolved_target.is_file():
        raise ValueError(f"Target path does not exist or is not a regular file: {relative_path!r}")

    return resolved_target


def _read_bounded_bytes(target_path: Path, max_bytes: int) -> bytes:
    """Read up to max_bytes + 1 bytes in binary mode and reject oversized files."""
    try:
        with target_path.open("rb") as fh:
            raw_bytes = fh.read(max_bytes + 1)
    except OSError as exc:
        raise ValueError(f"Failed to read manifest file: {target_path}") from exc

    if len(raw_bytes) > max_bytes:
        raise ValueError(f"Manifest size exceeds max_bytes limit of {max_bytes}")

    return raw_bytes


def load_plugin_manifest(
    root_dir: Path,
    relative_path: str,
    *,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> PluginManifest:
    """Load and validate a PluginManifest JSON file confined within root_dir."""
    _validate_max_bytes(max_bytes)
    target_path = _resolve_confined_file(root_dir, relative_path)
    raw_bytes = _read_bounded_bytes(target_path, max_bytes)
    return PluginManifest.model_validate_json(raw_bytes)
