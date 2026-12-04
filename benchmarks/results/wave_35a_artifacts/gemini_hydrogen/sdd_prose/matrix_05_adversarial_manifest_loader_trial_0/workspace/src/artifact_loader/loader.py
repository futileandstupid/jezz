from pathlib import Path

from artifact_loader.contracts import PluginManifest

MAX_ALLOWED_BYTES = 1_048_576


def load_plugin_manifest(
    root_dir: Path,
    relative_path: str,
    *,
    max_bytes: int = 65_536,
) -> PluginManifest:
    """Load and strictly validate a plugin manifest confined within root_dir."""
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or not (1 <= max_bytes <= MAX_ALLOWED_BYTES):
        raise ValueError(f"max_bytes must be an integer between 1 and {MAX_ALLOWED_BYTES}")

    if not isinstance(root_dir, Path):
        raise ValueError("root_dir must be a pathlib.Path")

    if not isinstance(relative_path, str) or relative_path == "" or "\x00" in relative_path:
        raise ValueError("relative_path must be a non-empty string without NUL bytes")

    rel = Path(relative_path)
    if rel.is_absolute():
        raise ValueError("relative_path must not be absolute")

    try:
        canonical_root = root_dir.resolve(strict=True)
    except OSError as exc:
        raise ValueError("root_dir does not exist or is inaccessible") from exc

    if not canonical_root.is_dir():
        raise ValueError("root_dir must be a directory")

    try:
        target = (canonical_root / rel).resolve(strict=True)
    except OSError as exc:
        raise ValueError("Manifest path does not exist or is inaccessible") from exc

    if not target.is_relative_to(canonical_root):
        raise ValueError("Manifest path escapes root_dir")

    if not target.is_file():
        raise ValueError("Manifest path is not a regular file")

    with target.open("rb") as fh:
        raw_bytes = fh.read(max_bytes + 1)

    if len(raw_bytes) > max_bytes:
        raise ValueError(f"Manifest exceeds max_bytes limit of {max_bytes}")

    try:
        raw_text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("Manifest is not valid UTF-8") from exc

    return PluginManifest.model_validate_json(raw_text)
