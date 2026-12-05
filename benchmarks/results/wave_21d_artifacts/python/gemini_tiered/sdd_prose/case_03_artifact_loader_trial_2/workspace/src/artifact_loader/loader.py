from pathlib import Path

from artifact_loader.contracts import PluginManifest

MIN_MAX_BYTES: int = 1
DEFAULT_MAX_BYTES: int = 65_536
MAX_MAX_BYTES: int = 1_048_576


def _validate_max_bytes(max_bytes: int) -> None:
    """Validate that max_bytes is an exact int within 1..1_048_576."""
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int):
        raise ValueError("max_bytes must be an integer, not bool or other type.")
    if max_bytes < MIN_MAX_BYTES or max_bytes > MAX_MAX_BYTES:
        raise ValueError(
            f"max_bytes must be between {MIN_MAX_BYTES} and {MAX_MAX_BYTES}, got {max_bytes}."
        )


def _resolve_root_dir(root_dir: Path) -> Path:
    """Resolve and verify that root_dir is an existing directory."""
    if not isinstance(root_dir, Path):
        raise ValueError("root_dir must be a pathlib.Path instance.")
    try:
        resolved_root = root_dir.resolve(strict=True)
    except OSError as exc:
        raise ValueError(f"root_dir does not exist or cannot be resolved: {root_dir}") from exc
    if not resolved_root.is_dir():
        raise ValueError(f"root_dir is not a directory: {resolved_root}")
    return resolved_root


def _resolve_confined_target(resolved_root: Path, relative_path: str) -> Path:
    """Resolve relative_path and enforce strict confinement inside resolved_root."""
    if not isinstance(relative_path, str) or relative_path == "":
        raise ValueError("relative_path must be a non-empty string.")
    if "\x00" in relative_path:
        raise ValueError("relative_path must not contain null bytes.")

    rel = Path(relative_path)
    if rel.is_absolute():
        raise ValueError("relative_path must be relative, not absolute.")

    candidate = resolved_root / rel
    try:
        resolved_target = candidate.resolve(strict=False)
    except (OSError, RuntimeError) as exc:
        raise ValueError(f"Failed to resolve target path: {relative_path}") from exc

    if not resolved_target.is_relative_to(resolved_root):
        raise ValueError(
            f"Target path escapes root_dir: {relative_path}"
        )

    if not resolved_target.exists():
        raise FileNotFoundError(f"Manifest file not found: {relative_path}")
    if not resolved_target.is_file():
        raise ValueError(f"Target path is not a regular file: {relative_path}")

    return resolved_target


def _read_bounded_bytes(target_path: Path, max_bytes: int) -> bytes:
    """Read at most max_bytes + 1 bytes and reject files exceeding max_bytes."""
    with target_path.open("rb") as fh:
        raw = fh.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise ValueError(
            f"Manifest file exceeds max_bytes ceiling of {max_bytes} bytes."
        )
    return raw


def load_plugin_manifest(
    root_dir: Path,
    relative_path: str,
    *,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> PluginManifest:
    """Load and strictly validate a PluginManifest confined to root_dir."""
    _validate_max_bytes(max_bytes)
    resolved_root = _resolve_root_dir(root_dir)
    target_path = _resolve_confined_target(resolved_root, relative_path)
    raw = _read_bounded_bytes(target_path, max_bytes)
    return PluginManifest.model_validate_json(raw)
