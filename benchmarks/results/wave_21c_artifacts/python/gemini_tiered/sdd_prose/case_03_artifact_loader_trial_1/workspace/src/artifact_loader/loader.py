"""Root-confined, bounded-size plugin manifest loader."""

import os
import stat
from pathlib import Path
from typing import Final

from artifact_loader.contracts import PluginManifest

MIN_MAX_BYTES: Final[int] = 1
MAX_MAX_BYTES: Final[int] = 1_048_576
DEFAULT_MAX_BYTES: Final[int] = 65_536


def _validate_max_bytes(max_bytes: int) -> None:
    """Ensure max_bytes is an exact int within the allowed inclusive range."""
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int):
        raise ValueError("max_bytes must be an exact int, not bool or other type")
    if not (MIN_MAX_BYTES <= max_bytes <= MAX_MAX_BYTES):
        raise ValueError(
            f"max_bytes must be between {MIN_MAX_BYTES} and {MAX_MAX_BYTES} inclusive, got {max_bytes}"
        )


def _validate_relative_path(relative_path: str) -> None:
    """Ensure relative_path is a non-empty string without NUL bytes."""
    if not isinstance(relative_path, str):
        raise ValueError("relative_path must be a str")
    if relative_path == "" or "\x00" in relative_path:
        raise ValueError("relative_path must be non-empty and must not contain NUL bytes")


def _resolve_root_dir(root_dir: Path) -> Path:
    """Validate and canonicalize the trusted root directory."""
    if not isinstance(root_dir, Path):
        raise ValueError("root_dir must be a pathlib.Path")
    if not root_dir.exists() or not root_dir.is_dir():
        raise ValueError(f"root_dir does not exist or is not a directory: {root_dir}")
    try:
        canonical_root = root_dir.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise ValueError(f"Failed to canonicalize root_dir: {exc}") from exc
    if not canonical_root.is_dir():
        raise ValueError(f"Canonicalized root_dir is not a directory: {canonical_root}")
    return canonical_root


def _resolve_confined_path(canonical_root: Path, relative_path: str) -> Path:
    """Resolve target path and verify it stays strictly inside canonical_root."""
    candidate = canonical_root / Path(relative_path)
    try:
        resolved_target = candidate.resolve(strict=False)
    except (OSError, RuntimeError) as exc:
        raise ValueError(f"Failed to resolve target path: {exc}") from exc

    if not resolved_target.is_relative_to(canonical_root):
        raise ValueError("Path escapes trusted root directory")

    if resolved_target == canonical_root:
        raise ValueError("Target path must point to a file, not the root directory")

    if not resolved_target.exists() or not resolved_target.is_file():
        raise ValueError(f"Target path does not exist or is not a regular file: {resolved_target}")

    return resolved_target


def _read_bounded_bytes(target_path: Path, max_bytes: int) -> bytes:
    """Read at most max_bytes from a regular file, raising ValueError if exceeded."""
    try:
        with target_path.open("rb") as fh:
            st = os.fstat(fh.fileno())
            if not stat.S_ISREG(st.st_mode):
                raise ValueError(f"Target path is not a regular file: {target_path}")
            if st.st_size > max_bytes:
                raise ValueError(
                    f"Manifest exceeds maximum allowed size of {max_bytes} bytes"
                )
            payload = fh.read(max_bytes + 1)
    except OSError as exc:
        raise ValueError(f"Failed to read manifest file: {exc}") from exc

    if len(payload) > max_bytes:
        raise ValueError(f"Manifest exceeds maximum allowed size of {max_bytes} bytes")

    return payload


def load_plugin_manifest(
    root_dir: Path,
    relative_path: str,
    *,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> PluginManifest:
    """Load and strictly validate a plugin manifest JSON file confined to root_dir."""
    _validate_max_bytes(max_bytes)
    _validate_relative_path(relative_path)
    canonical_root = _resolve_root_dir(root_dir)
    target_path = _resolve_confined_path(canonical_root, relative_path)
    raw_bytes = _read_bounded_bytes(target_path, max_bytes)
    return PluginManifest.model_validate_json(raw_bytes)
