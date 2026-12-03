from pathlib import Path
from typing import Final

from artifact_loader.contracts import PluginManifest

_MIN_MAX_BYTES: Final[int] = 1
_MAX_MAX_BYTES: Final[int] = 1_048_576
_DEFAULT_MAX_BYTES: Final[int] = 65_536


def _validate_max_bytes(max_bytes: int) -> int:
    """Validate that max_bytes is a strict int within [1, 1_048_576]."""
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int):
        raise ValueError("max_bytes must be an int between 1 and 1048576")
    if max_bytes < _MIN_MAX_BYTES or max_bytes > _MAX_MAX_BYTES:
        raise ValueError(f"max_bytes must be between {_MIN_MAX_BYTES} and {_MAX_MAX_BYTES}")
    return max_bytes


def _resolve_confined_file(root_dir: Path, relative_path: str) -> Path:
    """Resolve relative_path strictly within canonicalized root_dir as a regular file."""
    if not isinstance(relative_path, str) or relative_path == "":
        raise ValueError("relative_path must be a non-empty string")
    if "\x00" in relative_path:
        raise ValueError("relative_path must not contain null bytes")

    rel = Path(relative_path)
    if rel.is_absolute() or relative_path.startswith(("/", "\\")):
        raise ValueError("relative_path must be a relative path")
    if ".." in rel.parts:
        raise ValueError("relative_path must not contain '..' segments")

    if not isinstance(root_dir, Path):
        raise ValueError("root_dir must be a Path")

    try:
        resolved_root = root_dir.resolve(strict=True)
    except OSError as exc:
        raise ValueError("Invalid root_dir") from exc

    if not resolved_root.is_dir():
        raise ValueError("root_dir must be a directory")

    candidate = resolved_root / rel
    try:
        resolved_target = candidate.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise ValueError("Invalid target path") from exc

    if not resolved_target.is_relative_to(resolved_root) or resolved_target == resolved_root:
        raise ValueError("Path escapes root_dir")

    if not resolved_target.is_file():
        raise ValueError("Target path is not a regular file")

    return resolved_target


def _read_bounded_bytes(file_path: Path, max_bytes: int) -> bytes:
    """Read at most max_bytes from file_path, raising ValueError if exceeded."""
    try:
        st_size = file_path.stat().st_size
    except OSError as exc:
        raise ValueError("Unable to stat target file") from exc

    if st_size > max_bytes:
        raise ValueError(f"Manifest exceeds max_bytes limit of {max_bytes}")

    try:
        with file_path.open("rb") as f:
            payload = f.read(max_bytes + 1)
    except OSError as exc:
        raise ValueError("Unable to read target file") from exc

    if len(payload) > max_bytes:
        raise ValueError(f"Manifest exceeds max_bytes limit of {max_bytes}")

    return payload


def load_plugin_manifest(
    root_dir: Path,
    relative_path: str,
    *,
    max_bytes: int = _DEFAULT_MAX_BYTES,
) -> PluginManifest:
    """Load and strictly validate a PluginManifest JSON file confined within root_dir."""
    validated_max_bytes = _validate_max_bytes(max_bytes)
    resolved_file = _resolve_confined_file(root_dir, relative_path)
    payload = _read_bounded_bytes(resolved_file, validated_max_bytes)
    return PluginManifest.model_validate_json(payload)
