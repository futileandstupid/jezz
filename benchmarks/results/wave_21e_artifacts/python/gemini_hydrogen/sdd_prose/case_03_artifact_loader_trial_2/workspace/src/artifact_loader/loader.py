"""Confined filesystem loader for PluginManifest JSON artifacts."""

import os
import stat
from pathlib import Path

from artifact_loader.contracts import PluginManifest

MIN_MAX_BYTES: int = 1
MAX_MAX_BYTES: int = 1_048_576
DEFAULT_MAX_BYTES: int = 65_536


def _validate_max_bytes(max_bytes: int) -> None:
    """Ensure max_bytes is a non-boolean int within [MIN_MAX_BYTES, MAX_MAX_BYTES]."""
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int):
        raise ValueError("max_bytes must be an integer, not bool or non-int")
    if not (MIN_MAX_BYTES <= max_bytes <= MAX_MAX_BYTES):
        raise ValueError(
            f"max_bytes must be between {MIN_MAX_BYTES} and {MAX_MAX_BYTES}, got {max_bytes}"
        )


def _resolve_confined_file(root_dir: Path, relative_path: str) -> Path:
    """Canonicalize root_dir and relative_path, enforcing strict containment."""
    if not isinstance(relative_path, str) or not relative_path:
        raise ValueError("relative_path must be a non-empty string")
    if Path(relative_path).is_absolute():
        raise ValueError("relative_path must not be an absolute path")

    canonical_root = root_dir.resolve()
    if not canonical_root.is_dir():
        raise ValueError(f"root_dir does not exist or is not a directory: {root_dir}")

    canonical_target = (canonical_root / relative_path).resolve()
    if not canonical_target.is_relative_to(canonical_root) or canonical_target == canonical_root:
        raise ValueError(f"Target path escapes root_dir: {relative_path}")

    if not canonical_target.exists() or not canonical_target.is_file():
        raise ValueError(f"Target path does not exist or is not a regular file: {relative_path}")

    return canonical_target


def _read_bounded_bytes(file_path: Path, max_bytes: int) -> bytes:
    """Read at most max_bytes from a regular file, raising ValueError if exceeded."""
    with file_path.open("rb") as f:
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode):
            raise ValueError(f"Target is not a regular file: {file_path}")
        payload = f.read(max_bytes + 1)

    if len(payload) > max_bytes:
        raise ValueError(f"Manifest size exceeds max_bytes limit of {max_bytes} bytes")
    return payload


def load_plugin_manifest(
    root_dir: Path,
    relative_path: str,
    *,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> PluginManifest:
    """Load and strictly validate a PluginManifest from a confined root directory."""
    _validate_max_bytes(max_bytes)
    target_file = _resolve_confined_file(root_dir, relative_path)
    payload = _read_bounded_bytes(target_file, max_bytes)
    return PluginManifest.model_validate_json(payload)
