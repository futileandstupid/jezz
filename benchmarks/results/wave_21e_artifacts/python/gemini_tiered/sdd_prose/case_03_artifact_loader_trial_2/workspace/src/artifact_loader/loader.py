"""Secure, bounded loader for JSON plugin manifest files."""

import os
import stat
from pathlib import Path
from typing import Final

from artifact_loader.contracts import PluginManifest

MIN_MAX_BYTES: Final[int] = 1
DEFAULT_MAX_BYTES: Final[int] = 65_536
MAX_MAX_BYTES: Final[int] = 1_048_576


def _validate_max_bytes(max_bytes: int) -> None:
    """Validate max_bytes is a strict integer within [1, 1_048_576] before any FS access."""
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int):
        raise ValueError("max_bytes must be an integer (not bool)")
    if max_bytes < MIN_MAX_BYTES or max_bytes > MAX_MAX_BYTES:
        raise ValueError(
            f"max_bytes must be between {MIN_MAX_BYTES} and {MAX_MAX_BYTES} inclusive"
        )


def _canonicalize_root_dir(root_dir: Path) -> Path:
    """Canonicalize root_dir and verify it exists and is a directory."""
    if not isinstance(root_dir, Path):
        raise ValueError("root_dir must be a pathlib.Path")
    try:
        canonical_root = root_dir.resolve(strict=True)
    except OSError as exc:
        raise ValueError(
            f"root_dir does not exist or cannot be resolved: {root_dir}"
        ) from exc
    if not canonical_root.is_dir():
        raise ValueError(f"root_dir is not a directory: {root_dir}")
    return canonical_root


def _resolve_contained_path(canonical_root: Path, relative_path: str) -> Path:
    """Validate relative_path and resolve it strictly within canonical_root."""
    if not isinstance(relative_path, str):
        raise ValueError("relative_path must be a str")
    if not relative_path or not relative_path.strip():
        raise ValueError("relative_path must be a non-empty string")
    if "\x00" in relative_path:
        raise ValueError("relative_path must not contain null bytes")

    rel = Path(relative_path)
    if rel.is_absolute() or rel.drive or rel.root:
        raise ValueError("relative_path must be a relative path")
    if ".." in rel.parts:
        raise ValueError("relative_path must not contain parent directory traversal ('..')")

    candidate = canonical_root / rel
    try:
        resolved = candidate.resolve(strict=False)
    except (OSError, RuntimeError) as exc:
        raise ValueError(f"Failed to resolve manifest path: {relative_path}") from exc

    if not resolved.is_relative_to(canonical_root):
        raise ValueError(f"Manifest path escapes root_dir: {relative_path}")
    if resolved == canonical_root:
        raise ValueError("Manifest path must not refer to root_dir itself")
    if not resolved.exists():
        raise ValueError(f"Manifest file does not exist: {relative_path}")
    if not resolved.is_file():
        raise ValueError(f"Manifest path is not a regular file: {relative_path}")
    return resolved


def _read_bounded_bytes(target_path: Path, max_bytes: int) -> bytes:
    """Open target_path in binary mode, verify regular file, and read at most max_bytes."""
    with target_path.open("rb") as fh:
        st = os.fstat(fh.fileno())
        if not stat.S_ISREG(st.st_mode):
            raise ValueError("Manifest target is not a regular file")
        if st.st_size > max_bytes:
            raise ValueError(f"Manifest exceeds max_bytes limit of {max_bytes}")
        raw_bytes = fh.read(max_bytes + 1)

    if len(raw_bytes) > max_bytes:
        raise ValueError(f"Manifest exceeds max_bytes limit of {max_bytes}")
    return raw_bytes


def load_plugin_manifest(
    root_dir: Path,
    relative_path: str,
    *,
    max_bytes: int = 65_536,
) -> PluginManifest:
    """Load and strictly validate a JSON plugin manifest contained within root_dir."""
    _validate_max_bytes(max_bytes)
    canonical_root = _canonicalize_root_dir(root_dir)
    target_path = _resolve_contained_path(canonical_root, relative_path)
    raw_bytes = _read_bounded_bytes(target_path, max_bytes)
    return PluginManifest.model_validate_json(raw_bytes)
