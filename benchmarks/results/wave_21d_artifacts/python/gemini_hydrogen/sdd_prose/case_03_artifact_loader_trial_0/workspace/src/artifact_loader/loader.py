from pathlib import Path

from artifact_loader.contracts import PluginManifest

MAX_ALLOWED_BYTES: int = 1_048_576
DEFAULT_MAX_BYTES: int = 65_536


def _validate_max_bytes(max_bytes: int) -> None:
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int):
        raise ValueError("max_bytes must be an integer between 1 and 1_048_576 inclusive")
    if not (1 <= max_bytes <= MAX_ALLOWED_BYTES):
        raise ValueError("max_bytes must be an integer between 1 and 1_048_576 inclusive")


def _resolve_root_dir(root_dir: Path) -> Path:
    if not isinstance(root_dir, Path):
        raise ValueError("root_dir must be a pathlib.Path")
    try:
        resolved_root = root_dir.resolve(strict=True)
    except OSError as exc:
        raise ValueError(f"Unable to resolve root_dir: {root_dir}") from exc
    if not resolved_root.is_dir():
        raise ValueError(f"root_dir is not a directory: {root_dir}")
    return resolved_root


def _validate_relative_path(relative_path: str) -> Path:
    if not isinstance(relative_path, str) or relative_path == "" or "\x00" in relative_path:
        raise ValueError("relative_path must be a non-empty string without null bytes")
    rel = Path(relative_path)
    if rel.is_absolute() or bool(rel.anchor):
        raise ValueError(f"relative_path must be relative: {relative_path}")
    if len(rel.parts) == 0 or ".." in rel.parts:
        raise ValueError(f"relative_path contains invalid traversal or empty path: {relative_path}")
    return rel


def load_plugin_manifest(
    root_dir: Path,
    relative_path: str,
    *,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> PluginManifest:
    """Load and strictly validate a plugin manifest JSON file within root_dir."""
    _validate_max_bytes(max_bytes)
    resolved_root = _resolve_root_dir(root_dir)
    rel = _validate_relative_path(relative_path)

    candidate = resolved_root / rel
    try:
        resolved_target = candidate.resolve(strict=False)
    except OSError as exc:
        raise ValueError(f"Unable to resolve target path: {relative_path}") from exc

    if resolved_target == resolved_root or not resolved_target.is_relative_to(resolved_root):
        raise ValueError(f"Manifest path escapes root_dir: {relative_path}")

    if not resolved_target.exists():
        raise ValueError(f"Manifest file does not exist: {relative_path}")
    if not resolved_target.is_file():
        raise ValueError(f"Manifest path is not a regular file: {relative_path}")

    with resolved_target.open("rb") as fh:
        raw_bytes = fh.read(max_bytes + 1)

    if len(raw_bytes) > max_bytes:
        raise ValueError(f"Manifest file exceeds max_bytes limit ({max_bytes})")

    return PluginManifest.model_validate_json(raw_bytes)
