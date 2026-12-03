from pathlib import Path

from artifact_loader.contracts import PluginManifest

MIN_MAX_BYTES: int = 1
MAX_MAX_BYTES: int = 1_048_576
DEFAULT_MAX_BYTES: int = 65_536


def _validate_max_bytes(max_bytes: int) -> None:
    """Validate that max_bytes is a strict int within [MIN_MAX_BYTES, MAX_MAX_BYTES]."""
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int):
        raise ValueError(f"max_bytes must be an int, got {type(max_bytes).__name__}")
    if not (MIN_MAX_BYTES <= max_bytes <= MAX_MAX_BYTES):
        raise ValueError(
            f"max_bytes must be between {MIN_MAX_BYTES} and {MAX_MAX_BYTES}, got {max_bytes}"
        )


def _resolve_root_dir(root_dir: Path) -> Path:
    """Canonicalize root_dir and verify it exists and is a directory."""
    if not isinstance(root_dir, Path):
        raise ValueError(f"root_dir must be a Path, got {type(root_dir).__name__}")
    try:
        canonical_root = root_dir.resolve()
    except OSError as exc:
        raise ValueError(f"Failed to resolve root_dir {root_dir!r}: {exc}") from exc
    if not canonical_root.exists() or not canonical_root.is_dir():
        raise ValueError(f"root_dir does not exist or is not a directory: {root_dir}")
    return canonical_root


def _resolve_contained_file(canonical_root: Path, relative_path: str) -> Path:
    """Resolve relative_path within canonical_root and verify it is a contained regular file."""
    if not isinstance(relative_path, str) or not relative_path:
        raise ValueError("relative_path must be a non-empty string")
    if "\x00" in relative_path:
        raise ValueError("relative_path must not contain NUL bytes")

    try:
        candidate = (canonical_root / relative_path).resolve()
    except OSError as exc:
        raise ValueError(f"Failed to resolve path {relative_path!r}: {exc}") from exc

    if not candidate.is_relative_to(canonical_root):
        raise ValueError(f"Path escapes root_dir: {relative_path!r}")
    if not candidate.exists():
        raise ValueError(f"Manifest file does not exist: {relative_path!r}")
    if not candidate.is_file():
        raise ValueError(f"Manifest path is not a regular file: {relative_path!r}")
    return candidate


def _read_bounded_bytes(file_path: Path, max_bytes: int) -> bytes:
    """Read up to max_bytes from file_path, raising ValueError if exceeded or unreadable."""
    try:
        with file_path.open("rb") as handle:
            payload = handle.read(max_bytes + 1)
    except OSError as exc:
        raise ValueError(f"Failed to read manifest file {file_path}: {exc}") from exc

    if len(payload) > max_bytes:
        raise ValueError(
            f"Manifest file exceeds max_bytes limit of {max_bytes} bytes: {file_path.name!r}"
        )
    return payload


def load_plugin_manifest(
    root_dir: Path,
    relative_path: str,
    *,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> PluginManifest:
    """Load and strictly validate a PluginManifest JSON file contained within root_dir."""
    _validate_max_bytes(max_bytes)
    canonical_root = _resolve_root_dir(root_dir)
    target_file = _resolve_contained_file(canonical_root, relative_path)
    payload = _read_bounded_bytes(target_file, max_bytes)
    return PluginManifest.model_validate_json(payload)
