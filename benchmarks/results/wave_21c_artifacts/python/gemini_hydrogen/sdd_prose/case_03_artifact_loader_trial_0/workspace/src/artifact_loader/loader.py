from pathlib import Path

from artifact_loader.contracts import PluginManifest

DEFAULT_MAX_BYTES: int = 65_536
MIN_MAX_BYTES: int = 1
MAX_ALLOWED_BYTES: int = 1_048_576


def load_plugin_manifest(
    root_dir: Path,
    relative_path: str,
    *,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> PluginManifest:
    """Load and validate a plugin manifest JSON file confined within root_dir."""
    if type(max_bytes) is not int or not (MIN_MAX_BYTES <= max_bytes <= MAX_ALLOWED_BYTES):
        raise ValueError(
            f"max_bytes must be a strict int between {MIN_MAX_BYTES} and {MAX_ALLOWED_BYTES}"
        )

    if not isinstance(root_dir, Path):
        raise ValueError("root_dir must be a pathlib.Path instance")

    try:
        canonical_root = root_dir.resolve(strict=True)
    except OSError as exc:
        raise ValueError(f"root_dir does not exist or cannot be resolved: {root_dir}") from exc

    if not canonical_root.is_dir():
        raise ValueError(f"root_dir is not a directory: {root_dir}")

    if not isinstance(relative_path, str) or not relative_path or "\x00" in relative_path:
        raise ValueError("relative_path must be a non-empty string without null bytes")

    rel = Path(relative_path)
    if rel.is_absolute():
        raise ValueError(f"relative_path must be relative, got absolute path: {relative_path}")

    candidate = canonical_root / rel
    try:
        canonical_target = candidate.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise ValueError(f"Target manifest path could not be resolved: {relative_path}") from exc

    if not canonical_target.is_relative_to(canonical_root) or canonical_target == canonical_root:
        raise ValueError(f"Target path escapes root_dir: {relative_path}")

    if not canonical_target.is_file():
        raise ValueError(f"Target path is not a regular file: {relative_path}")

    with canonical_target.open("rb") as fh:
        raw_bytes = fh.read(max_bytes + 1)

    if len(raw_bytes) > max_bytes:
        raise ValueError(f"Manifest file exceeds max_bytes ceiling of {max_bytes} bytes")

    return PluginManifest.model_validate_json(raw_bytes)
