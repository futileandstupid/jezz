"""Secure filesystem loader for plugin manifests."""

from pathlib import Path

from artifact_loader.contracts import PluginManifest

_MIN_MAX_BYTES: int = 1
_MAX_MAX_BYTES: int = 1_048_576
_DEFAULT_MAX_BYTES: int = 65_536


def load_plugin_manifest(
    root_dir: Path,
    relative_path: str,
    *,
    max_bytes: int = _DEFAULT_MAX_BYTES,
) -> PluginManifest:
    """Load and validate a plugin manifest JSON file from a confined root directory."""
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int):
        raise ValueError(
            f"max_bytes must be an int in {_MIN_MAX_BYTES}..{_MAX_MAX_BYTES}, got {max_bytes!r}"
        )
    if not (_MIN_MAX_BYTES <= max_bytes <= _MAX_MAX_BYTES):
        raise ValueError(
            f"max_bytes must be an int in {_MIN_MAX_BYTES}..{_MAX_MAX_BYTES}, got {max_bytes!r}"
        )

    if not isinstance(root_dir, Path):
        raise ValueError("root_dir must be a pathlib.Path")
    try:
        resolved_root = root_dir.resolve(strict=True)
    except OSError as exc:
        raise ValueError(f"root_dir does not exist or cannot be resolved: {root_dir}") from exc
    if not resolved_root.is_dir():
        raise ValueError(f"root_dir is not a directory: {root_dir}")

    if not isinstance(relative_path, str) or len(relative_path) == 0:
        raise ValueError("relative_path must be a non-empty string")
    if "\x00" in relative_path:
        raise ValueError("relative_path must not contain null bytes")
    rel_path = Path(relative_path)
    if rel_path.is_absolute():
        raise ValueError(f"relative_path must be relative, got {relative_path!r}")

    candidate = resolved_root / rel_path
    try:
        resolved_target = candidate.resolve(strict=True)
    except OSError as exc:
        raise ValueError(f"Target manifest path cannot be resolved: {relative_path!r}") from exc

    if not resolved_target.is_relative_to(resolved_root) or resolved_target == resolved_root:
        raise ValueError(f"Target path escapes root_dir: {relative_path!r}")
    if not resolved_target.is_file():
        raise ValueError(f"Target path is not a regular file: {relative_path!r}")

    with resolved_target.open("rb") as fh:
        payload = fh.read(max_bytes + 1)
    if len(payload) > max_bytes:
        raise ValueError(f"Manifest exceeds max_bytes limit of {max_bytes} bytes")

    return PluginManifest.model_validate_json(payload)
