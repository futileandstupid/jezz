from pathlib import Path
from typing import Final

from artifact_loader.contracts import PluginManifest

MIN_MAX_BYTES: Final[int] = 1
MAX_MAX_BYTES: Final[int] = 1_048_576
DEFAULT_MAX_BYTES: Final[int] = 65_536


def _validate_max_bytes(max_bytes: int) -> None:
    """Validate that max_bytes is a true int within [MIN_MAX_BYTES, MAX_MAX_BYTES]."""
    if type(max_bytes) is not int or not (MIN_MAX_BYTES <= max_bytes <= MAX_MAX_BYTES):
        raise ValueError(
            f"max_bytes must be an int between {MIN_MAX_BYTES} and {MAX_MAX_BYTES} inclusive"
        )


def _resolve_confined_path(root_dir: Path, relative_path: str) -> Path:
    """Canonicalize root_dir and relative_path and ensure strict containment."""
    if not isinstance(root_dir, Path):
        raise ValueError("root_dir must be a pathlib.Path instance")
    if not root_dir.exists() or not root_dir.is_dir():
        raise ValueError("root_dir must exist and be a directory")

    try:
        canonical_root = root_dir.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise ValueError(f"Failed to canonicalize root_dir: {exc}") from exc

    if not canonical_root.is_dir():
        raise ValueError("Canonicalized root_dir must be a directory")

    if not isinstance(relative_path, str) or relative_path == "":
        raise ValueError("relative_path must be a non-empty string")
    if "\x00" in relative_path:
        raise ValueError("relative_path must not contain null bytes")

    rel = Path(relative_path)
    if rel.is_absolute():
        raise ValueError("relative_path must not be an absolute path")

    candidate = canonical_root / rel
    try:
        resolved_target = candidate.resolve(strict=False)
    except (OSError, RuntimeError) as exc:
        raise ValueError(f"Failed to resolve manifest path: {exc}") from exc

    if not resolved_target.is_relative_to(canonical_root) or resolved_target == canonical_root:
        raise ValueError("Resolved manifest path escapes trusted root_dir")

    if not resolved_target.exists() or not resolved_target.is_file():
        raise ValueError("Resolved manifest path does not exist or is not a regular file")

    return resolved_target


def _read_bounded_bytes(target_path: Path, max_bytes: int) -> bytes:
    """Read at most max_bytes from target_path, raising ValueError if exceeded."""
    try:
        with open(target_path, "rb") as handle:
            raw_bytes = handle.read(max_bytes + 1)
    except OSError as exc:
        raise ValueError(f"Failed to read manifest file: {exc}") from exc

    if len(raw_bytes) > max_bytes:
        raise ValueError(f"Manifest file exceeds max_bytes limit of {max_bytes} bytes")

    return raw_bytes


def load_plugin_manifest(
    root_dir: Path,
    relative_path: str,
    *,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> PluginManifest:
    """Load and strictly validate a plugin manifest confined inside root_dir."""
    _validate_max_bytes(max_bytes)
    target_path = _resolve_confined_path(root_dir, relative_path)
    raw_bytes = _read_bounded_bytes(target_path, max_bytes)
    return PluginManifest.model_validate_json(raw_bytes)
