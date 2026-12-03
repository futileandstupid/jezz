from pathlib import Path

from artifact_loader.contracts import PluginManifest

MIN_MAX_BYTES: int = 1
MAX_MAX_BYTES: int = 1_048_576
DEFAULT_MAX_BYTES: int = 65_536


def _validate_max_bytes(max_bytes: int) -> None:
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int):
        raise ValueError("max_bytes must be an integer")
    if max_bytes < MIN_MAX_BYTES or max_bytes > MAX_MAX_BYTES:
        raise ValueError(
            f"max_bytes must be between {MIN_MAX_BYTES} and {MAX_MAX_BYTES}"
        )


def _validate_relative_path(relative_path: str) -> None:
    if not isinstance(relative_path, str) or relative_path == "":
        raise ValueError("relative_path must be a non-empty string")
    if "\x00" in relative_path:
        raise ValueError("relative_path must not contain NUL bytes")


def _resolve_root_dir(root_dir: Path) -> Path:
    if not isinstance(root_dir, Path):
        raise ValueError("root_dir must be a pathlib.Path")
    resolved_root = root_dir.resolve()
    if not resolved_root.exists() or not resolved_root.is_dir():
        raise ValueError("root_dir must exist and be a directory")
    return resolved_root


def _resolve_target_file(resolved_root: Path, relative_path: str) -> Path:
    resolved_target = (resolved_root / relative_path).resolve()
    if not resolved_target.is_relative_to(resolved_root):
        raise ValueError("relative_path escapes root_dir")
    if resolved_target == resolved_root:
        raise ValueError("relative_path must point to a file inside root_dir")
    if not resolved_target.exists() or not resolved_target.is_file():
        raise ValueError("Target manifest path does not exist or is not a regular file")
    return resolved_target


def load_plugin_manifest(
    root_dir: Path,
    relative_path: str,
    *, max_bytes: int = DEFAULT_MAX_BYTES,
) -> PluginManifest:
    """Load and strictly validate a plugin manifest JSON file within root_dir."""
    _validate_max_bytes(max_bytes)
    _validate_relative_path(relative_path)
    resolved_root = _resolve_root_dir(root_dir)
    resolved_target = _resolve_target_file(resolved_root, relative_path)

    with resolved_target.open("rb") as handle:
        raw_bytes = handle.read(max_bytes + 1)

    if len(raw_bytes) > max_bytes:
        raise ValueError(f"Manifest file exceeds max_bytes limit of {max_bytes}")

    return PluginManifest.model_validate_json(raw_bytes)
