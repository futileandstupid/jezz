"""Root-confined, size-bounded plugin manifest loader."""

from pathlib import Path

from artifact_loader.contracts import PluginManifest

DEFAULT_MAX_BYTES: int = 65_536
MIN_MAX_BYTES: int = 1
MAX_MAX_BYTES: int = 1_048_576


def _validate_max_bytes(max_bytes: int) -> int:
    """Validate max_bytes type and inclusive bounds [1, 1_048_576]."""
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int):
        raise ValueError("max_bytes must be an integer, not bool or other type.")
    if max_bytes < MIN_MAX_BYTES or max_bytes > MAX_MAX_BYTES:
        raise ValueError(
            f"max_bytes must be between {MIN_MAX_BYTES} and {MAX_MAX_BYTES}, got {max_bytes}."
        )
    return max_bytes


def _resolve_confined_path(root_dir: Path, relative_path: str) -> Path:
    """Canonicalize root_dir and relative_path, enforcing strict root containment."""
    if not isinstance(root_dir, Path):
        raise ValueError("root_dir must be a pathlib.Path instance.")

    canonical_root = root_dir.resolve()
    if not canonical_root.exists() or not canonical_root.is_dir():
        raise ValueError(f"root_dir must be an existing directory: {root_dir}")

    if not isinstance(relative_path, str) or relative_path == "":
        raise ValueError("relative_path must be a non-empty string.")
    if "\x00" in relative_path:
        raise ValueError("relative_path must not contain null bytes.")

    rel = Path(relative_path)
    if rel.is_absolute():
        raise ValueError(f"relative_path must not be an absolute path: {relative_path}")

    candidate = canonical_root / rel
    resolved = candidate.resolve(strict=False)
    if not resolved.is_relative_to(canonical_root):
        raise ValueError(
            f"Resolved path escapes trusted root directory: {relative_path}"
        )

    if not resolved.exists():
        raise FileNotFoundError(f"Manifest file not found: {relative_path}")
    if not resolved.is_file():
        raise ValueError(f"Manifest target is not a regular file: {relative_path}")

    return resolved


def _read_bounded_bytes(path: Path, max_bytes: int) -> bytes:
    """Read at most max_bytes from path, raising ValueError if exceeded."""
    with path.open("rb") as handle:
        raw = handle.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise ValueError(f"Manifest file exceeds max_bytes limit of {max_bytes} bytes.")
    return raw


def load_plugin_manifest(
    root_dir: Path,
    relative_path: str,
    *,
    max_bytes: int = 65_536,
) -> PluginManifest:
    """Load and strictly validate a plugin manifest JSON file inside root_dir."""
    validated_max_bytes = _validate_max_bytes(max_bytes)
    target_path = _resolve_confined_path(root_dir, relative_path)
    raw_bytes = _read_bounded_bytes(target_path, validated_max_bytes)
    return PluginManifest.model_validate_json(raw_bytes)
