# Tasks: `artifact_loader`

## Phase 1: Package Structure & Strict Schema Contract

- [x] 1.1 Create the package layout with `src/artifact_loader/__init__.py`, `src/artifact_loader/contracts.py`, `src/artifact_loader/loader.py`, and `tests/test_artifact_loader.py`.
- [x] 1.2 Implement `PluginManifest(BaseModel)` in `src/artifact_loader/contracts.py` with `model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)` and exact field constraints (`plugin_id` len `1..64`, `version_major` `0..100`, `timeout_ms` `1..60_000`, `entrypoints` tuple of `1..16` strings each len `1..128`).
- [x] 1.3 Re-export `PluginManifest` and `load_plugin_manifest` via `__all__` in `src/artifact_loader/__init__.py`.

## Phase 2: Root-Confined Loader & Bounded Read

- [x] 2.1 Define `DEFAULT_MAX_BYTES = 65_536`, `MIN_MAX_BYTES = 1`, and `MAX_MAX_BYTES = 1_048_576` in `src/artifact_loader/loader.py` and implement `_validate_max_bytes(max_bytes: int) -> int` rejecting `bool`, non-`int`, `< 1`, and `> 1_048_576` with a descriptive `ValueError` prior to filesystem access.
- [x] 2.2 Implement `_resolve_confined_path(root_dir: Path, relative_path: str) -> Path` validating `root_dir` is an existing directory, rejecting non-`str`, empty, NUL-containing, or absolute `relative_path`, canonicalizing with `Path.resolve()`, enforcing `resolved.is_relative_to(canonical_root)` before existence checks (blocking `../` and escaping symlinks while permitting internal symlinks), and raising `FileNotFoundError` for missing files or `ValueError` for non-regular files.
- [x] 2.3 Implement `_read_bounded_bytes(path: Path, max_bytes: int) -> bytes` opening in binary mode, reading at most `max_bytes + 1` bytes, and raising a descriptive `ValueError` when `len(raw) > max_bytes`.
- [x] 2.4 Implement `load_plugin_manifest(root_dir: Path, relative_path: str, *, max_bytes: int = 65_536) -> PluginManifest` composing `_validate_max_bytes`, `_resolve_confined_path`, `_read_bounded_bytes`, and direct `PluginManifest.model_validate_json(raw)` without importing or calling `json.loads` and without swallowing `pydantic.ValidationError`.

## Phase 3: Unit & Security Verification

- [x] 3.1 Add happy-path tests in `tests/test_artifact_loader.py` loading `plugins/sample/manifest.json` and verifying all `PluginManifest` fields including `entrypoints` as a `tuple[str, ...]`.
- [x] 3.2 Add strict schema and boundary tests covering extra keys, `bool`/`str` coercion for `int` fields, non-string `str` fields, `NaN`/`Infinity`/`-Infinity`, malformed JSON, and inclusive/exclusive bounds for `plugin_id`, `version_major`, `timeout_ms`, and `entrypoints`.
- [x] 3.3 Add path confinement and symlink tests covering `../` traversal, outside absolute paths, empty/NUL paths, invalid `root_dir`, missing files (`FileNotFoundError`), directory targets (`ValueError`), escaping symlinks (`ValueError`), and internal symlinks (`current.json -> v1/manifest.json`) succeeding.
- [x] 3.4 Add `max_bytes` and bounded-read tests covering invalid `max_bytes` (`0`, `-1`, `1_048_577`, `True`, `False`, `"128"`), exact `max_bytes` succeeding, and `max_bytes + 1` raising `ValueError` before invoking `PluginManifest.model_validate_json`.
- [x] 3.5 Add a test verifying `src/artifact_loader/loader.py` neither imports nor calls `json.loads` and delegates parsing directly to `PluginManifest.model_validate_json`.
- [x] 3.6 Run `pytest` on `tests/test_artifact_loader.py` and verify all tests pass.
