import os
import stat
from pathlib import Path
from typing import Final

from artifact_loader.contracts import PluginManifest

DEFAULT_MAX_BYTES: Final[int] = 65_536
MIN_MAX_BYTES: Final[int] = 1
MAX_ALLOWED_BYTES: Final[int] = 1_048_576


def _validate_max_bytes(max_bytes: int) -> int:
    """Validate that max_bytes is a strict int within [1, 1_048_576]."""
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int):
        raise ValueError(f"max_bytes must be an int, got {type(max_bytes).__name__}")
    if not (MIN_MAX_BYTES <= max_bytes <= MAX_ALLOWED_BYTES):
        raise ValueError(
            f"max_bytes must be between {MIN_MAX_BYTES} and {MAX_ALLOWED_BYTES}, got {max_bytes}"
        )
    return max_bytes


def _resolve_root_dir(root_dir: Path) -> Path:
    """Canonicalize root_dir and verify it is an existing directory."""
    if not isinstance(root_dir, Path):
        raise ValueError(f"root_dir must be a Path, got {type(root_dir).__name__}")
    try:
        canonical_root = root_dir.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise ValueError(f"Invalid or non-existent root_dir: {root_dir}") from exc
    if not canonical_root.is_dir():
        raise ValueError(f"root_dir is not a directory: {root_dir}")
    return canonical_root


def _resolve_confined_file(canonical_root: Path, relative_path: str) -> Path:
    """Resolve relative_path inside canonical_root, rejecting escapes and non-files."""
    if not isinstance(relative_path, str) or not relative_path:
        raise ValueError("relative_path must be a non-empty string")
    if "\x00" in relative_path:
        raise ValueError("relative_path must not contain NUL bytes")

    candidate = canonical_root / Path(relative_path)
    try:
        resolved = candidate.resolve(strict=False)
    except (OSError, RuntimeError) as exc:
        raise ValueError(f"Failed to resolve manifest path: {relative_path!r}") from exc

    if not resolved.is_relative_to(canonical_root):
        raise ValueError(f"Manifest path escapes root_dir: {relative_path!r}")

    try:
        canonical_target = candidate.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise ValueError(f"Manifest file does not exist: {relative_path!r}") from exc

    if not canonical_target.is_relative_to(canonical_root):
        raise ValueError(f"Manifest path escapes root_dir: {relative_path!r}")

    if not canonical_target.is_file():
        raise ValueError(f"Manifest target is not a regular file: {relative_path!r}")
    return canonical_target


def _read_bounded_bytes(file_path: Path, max_bytes: int) -> bytes:
    """Read at most max_bytes from a regular file, failing if size exceeds max_bytes."""
    try:
        with file_path.open("rb") as fh:
            file_stat = os.fstat(fh.fileno())
            if not stat.S_ISREG(file_stat.st_mode):
                raise ValueError(f"Manifest target is not a regular file: {file_path}")
            payload = fh.read(max_bytes + 1)
    except OSError as exc:
        raise ValueError(f"Failed to read manifest file: {file_path}") from exc

    if len(payload) > max_bytes:
        raise ValueError(f"Manifest exceeds max_bytes limit of {max_bytes} bytes")
    return payload


def load_plugin_manifest(
    root_dir: Path,
    relative_path: str,
    *,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> PluginManifest:
    """Load and strictly validate a PluginManifest JSON file confined within root_dir."""
    bounded_max = _validate_max_bytes(max_bytes)
    canonical_root = _resolve_root_dir(root_dir)
    target_file = _resolve_confined_file(canonical_root, relative_path)
    raw_bytes = _read_bounded_bytes(target_file, bounded_max)
    return PluginManifest.model_validate_json(raw_bytes)
