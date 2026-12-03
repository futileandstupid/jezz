from pathlib import Path

from artifact_loader.contracts import PluginManifest

MAX_ALLOWED_BYTES: int = 1_048_576
DEFAULT_MAX_BYTES: int = 65_536


def _validate_max_bytes(max_bytes: int) -> int:
    """Validate that max_bytes is a strict integer within 1..MAX_ALLOWED_BYTES."""
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int):
        raise ValueError(f"max_bytes must be an int, got {type(max_bytes).__name__}")
    if not (1 <= max_bytes <= MAX_ALLOWED_BYTES):
        raise ValueError(
            f"max_bytes must be between 1 and {MAX_ALLOWED_BYTES}, got {max_bytes}"
        )
    return max_bytes


def _resolve_confined_file(root_dir: Path, relative_path: str) -> Path:
    """Resolve relative_path inside canonical root_dir and ensure it is a regular file."""
    if not isinstance(relative_path, str) or relative_path == "":
        raise ValueError("relative_path must be a non-empty string")

    try:
        canonical_root = root_dir.resolve(strict=True)
    except OSError as exc:
        raise ValueError(f"Invalid root_dir: {root_dir}") from exc

    if not canonical_root.is_dir():
        raise ValueError(f"root_dir is not a directory: {canonical_root}")

    candidate = canonical_root / relative_path
    try:
        canonical_target = candidate.resolve(strict=True)
    except OSError as exc:
        raise ValueError(f"Manifest path does not exist: {relative_path}") from exc

    if not canonical_target.is_relative_to(canonical_root):
        raise ValueError(f"Path escapes root_dir: {relative_path}")

    if not canonical_target.is_file():
        raise ValueError(f"Target is not a regular file: {relative_path}")

    return canonical_target


def _read_bounded_bytes(target_path: Path, max_bytes: int) -> bytes:
    """Read up to max_bytes + 1 bytes and raise ValueError if the file exceeds max_bytes."""
    with target_path.open("rb") as fh:
        payload = fh.read(max_bytes + 1)
    if len(payload) > max_bytes:
        raise ValueError(f"Manifest exceeds max_bytes limit of {max_bytes}")
    return payload


def load_plugin_manifest(
    root_dir: Path,
    relative_path: str,
    *,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> PluginManifest:
    """Load and strictly validate a PluginManifest JSON file confined within root_dir."""
    validated_max_bytes = _validate_max_bytes(max_bytes)
    target_path = _resolve_confined_file(root_dir, relative_path)
    payload = _read_bounded_bytes(target_path, validated_max_bytes)
    return PluginManifest.model_validate_json(payload)
