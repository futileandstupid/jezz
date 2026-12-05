"""Secure filesystem loader for plugin manifest JSON artifacts."""

import os
import stat
from pathlib import Path

from artifact_loader.contracts import PluginManifest

DEFAULT_MAX_BYTES: int = 65_536
MIN_MAX_BYTES: int = 1
MAX_ALLOWED_BYTES: int = 1_048_576


def _validate_max_bytes(max_bytes: int) -> int:
    """Validate max_bytes before any filesystem access."""
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int):
        raise ValueError("max_bytes must be an integer between 1 and 1_048_576")
    if max_bytes < MIN_MAX_BYTES or max_bytes > MAX_ALLOWED_BYTES:
        raise ValueError(
            f"max_bytes must be between {MIN_MAX_BYTES} and {MAX_ALLOWED_BYTES}, got {max_bytes}"
        )
    return max_bytes


def _resolve_root_dir(root_dir: Path) -> Path:
    """Canonicalize root_dir and verify it is an existing directory."""
    if not isinstance(root_dir, Path):
        raise ValueError("root_dir must be a Path instance")
    try:
        resolved_root = root_dir.resolve(strict=True)
    except OSError as exc:
        raise ValueError(f"root_dir does not exist or cannot be resolved: {root_dir}") from exc
    if not resolved_root.is_dir():
        raise ValueError(f"root_dir is not a directory: {root_dir}")
    return resolved_root


def _resolve_confined_path(resolved_root: Path, relative_path: str) -> Path:
    """Validate relative_path syntax and confine canonical target within resolved_root."""
    if not isinstance(relative_path, str) or not relative_path:
        raise ValueError("relative_path must be a non-empty string")
    if "\x00" in relative_path:
        raise ValueError("relative_path must not contain null bytes")

    rel = Path(relative_path)
    if rel.is_absolute():
        raise ValueError(f"relative_path must be relative, got absolute path: {relative_path!r}")
    if ".." in rel.parts:
        raise ValueError(
            f"relative_path must not contain '..' traversal segments: {relative_path!r}"
        )

    candidate = resolved_root / rel
    try:
        resolved_target = candidate.resolve(strict=True)
    except OSError as exc:
        raise ValueError(
            f"target manifest path does not exist or cannot be resolved: {relative_path!r}"
        ) from exc

    if not resolved_target.is_relative_to(resolved_root):
        raise ValueError(f"target path escapes root_dir: {relative_path!r}")
    if not resolved_target.is_file():
        raise ValueError(f"target path is not a regular file: {relative_path!r}")

    return resolved_target


def _read_bounded_bytes(target_path: Path, max_bytes: int) -> bytes:
    """Read at most max_bytes from a regular file using fstat and bounded read."""
    try:
        with target_path.open("rb") as handle:
            st = os.fstat(handle.fileno())
            if not stat.S_ISREG(st.st_mode):
                raise ValueError(f"target path is not a regular file: {target_path}")
            if st.st_size > max_bytes:
                raise ValueError(
                    f"manifest size {st.st_size} exceeds max_bytes limit of {max_bytes}"
                )
            raw_bytes = handle.read(max_bytes + 1)
    except OSError as exc:
        raise ValueError(f"failed to read manifest file: {target_path}") from exc

    if len(raw_bytes) > max_bytes:
        raise ValueError(f"manifest payload exceeds max_bytes limit of {max_bytes}")
    return raw_bytes


def load_plugin_manifest(
    root_dir: Path,
    relative_path: str,
    *,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> PluginManifest:
    """Load and strictly validate a plugin manifest JSON file from a confined root directory."""
    validated_max_bytes = _validate_max_bytes(max_bytes)
    resolved_root = _resolve_root_dir(root_dir)
    target_path = _resolve_confined_path(resolved_root, relative_path)
    raw_bytes = _read_bounded_bytes(target_path, validated_max_bytes)
    return PluginManifest.model_validate_json(raw_bytes)
