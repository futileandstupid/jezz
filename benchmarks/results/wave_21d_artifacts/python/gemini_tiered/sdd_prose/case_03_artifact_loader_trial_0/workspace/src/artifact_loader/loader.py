from pathlib import Path
from typing import Final

from artifact_loader.contracts import PluginManifest

DEFAULT_MAX_BYTES: Final[int] = 65_536
MIN_MAX_BYTES: Final[int] = 1
MAX_MAX_BYTES: Final[int] = 1_048_576


def _validate_max_bytes(max_bytes: int) -> None:
    """Ensure max_bytes is a non-boolean integer within [1, 1_048_576]."""
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int):
        raise ValueError(f"max_bytes must be an int, got {type(max_bytes).__name__}")
    if max_bytes < MIN_MAX_BYTES or max_bytes > MAX_MAX_BYTES:
        raise ValueError(
            f"max_bytes must be between {MIN_MAX_BYTES} and {MAX_MAX_BYTES}, got {max_bytes}"
        )


def _resolve_confined_path(root_dir: Path, relative_path: str) -> Path:
    """Validate root_dir and relative_path, resolve symlinks, and enforce containment."""
    if not isinstance(root_dir, Path):
        raise ValueError(f"root_dir must be a Path, got {type(root_dir).__name__}")

    try:
        resolved_root = root_dir.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise ValueError(f"Invalid root_dir {root_dir!r}: {exc}") from exc

    if not resolved_root.is_dir():
        raise ValueError(f"root_dir is not a directory: {root_dir!r}")

    if not isinstance(relative_path, str) or len(relative_path) == 0:
        raise ValueError("relative_path must be a non-empty string")
    if "\x00" in relative_path:
        raise ValueError("relative_path must not contain NUL bytes")

    rel = Path(relative_path)
    if rel.is_absolute():
        raise ValueError(f"relative_path must be relative, got absolute path: {relative_path!r}")

    candidate = resolved_root / rel
    try:
        resolved_target = candidate.resolve(strict=False)
    except (OSError, RuntimeError) as exc:
        raise ValueError(f"Unable to resolve target path {relative_path!r}: {exc}") from exc

    if not resolved_target.is_relative_to(resolved_root):
        raise ValueError(f"Path escapes root_dir: {relative_path!r}")

    if not resolved_target.exists():
        raise FileNotFoundError(f"Manifest file not found: {relative_path!r}")
    if not resolved_target.is_file():
        raise ValueError(f"Target path is not a regular file: {relative_path!r}")

    return resolved_target


def _read_bounded_bytes(path: Path, max_bytes: int) -> bytes:
    """Read at most max_bytes + 1 bytes and reject payloads exceeding max_bytes."""
    with path.open("rb") as fh:
        payload = fh.read(max_bytes + 1)
    if len(payload) > max_bytes:
        raise ValueError(f"Manifest size exceeds max_bytes limit ({max_bytes})")
    return payload


def load_plugin_manifest(
    root_dir: Path,
    relative_path: str,
    *,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> PluginManifest:
    """Load and strictly validate a plugin manifest JSON file from a confined root_dir."""
    _validate_max_bytes(max_bytes)
    resolved_target = _resolve_confined_path(root_dir, relative_path)
    payload = _read_bounded_bytes(resolved_target, max_bytes)
    return PluginManifest.model_validate_json(payload)
