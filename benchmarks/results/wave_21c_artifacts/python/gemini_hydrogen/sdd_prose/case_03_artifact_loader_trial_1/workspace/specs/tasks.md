# Implementation Tasks: `artifact_loader` Plugin Manifest Loader

## 1. Package Setup & Schema Contract (`src/artifact_loader/`)

- [x] 1.1 Create the package layout: `src/artifact_loader/__init__.py`, `src/artifact_loader/contracts.py`, `src/artifact_loader/loader.py`, and `tests/test_artifact_loader.py`.
- [x] 1.2 Implement `EntrypointStr` (`Annotated[str, Field(min_length=1, max_length=128)]`) and `PluginManifest(BaseModel)` in `src/artifact_loader/contracts.py` with `model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)` (REQ-01, REQ-02, REQ-03, REQ-04).
- [x] 1.3 Declare `PluginManifest` fields and constraints: `plugin_id: str` (`min_length=1, max_length=64`), `version_major: int` (`ge=0, le=100`), `timeout_ms: int` (`ge=1, le=60_000`), and `entrypoints: tuple[EntrypointStr, ...]` (`min_length=1, max_length=16`) (REQ-05, REQ-06, REQ-07, REQ-08).

## 2. Path-Contained & Bounded-Read Loader (`src/artifact_loader/loader.py`)

- [x] 2.1 Define `MIN_MAX_BYTES = 1`, `MAX_MAX_BYTES = 1_048_576`, `DEFAULT_MAX_BYTES = 65_536`, and `load_plugin_manifest(root_dir: Path, relative_path: str, *, max_bytes: int = DEFAULT_MAX_BYTES) -> PluginManifest`.
- [x] 2.2 Validate `max_bytes` before any filesystem access: reject `bool` (`isinstance(max_bytes, bool)`), non-`int`, `< MIN_MAX_BYTES`, and `> MAX_MAX_BYTES` with `ValueError` (REQ-09).
- [x] 2.3 Validate `relative_path` (reject non-`str`, empty string `""`, and NUL bytes `"\x00"`) and `root_dir` (verify `isinstance(root_dir, Path)`, resolve via `root_dir.resolve()`, and verify `exists()` and `is_dir()`), raising `ValueError` on failure (REQ-10, REQ-11).
- [x] 2.4 Canonicalize target path `(resolved_root / relative_path).resolve()`, verify `resolved_target.is_relative_to(resolved_root)` and `resolved_target != resolved_root` to block `../`, outside absolute paths, and symlink escapes, and verify `resolved_target.exists()` and `resolved_target.is_file()`, raising `ValueError` otherwise (REQ-11, REQ-12, REQ-13).
- [x] 2.5 Open `resolved_target` in `"rb"` mode, read `raw_bytes = handle.read(max_bytes + 1)`, and raise `ValueError` if `len(raw_bytes) > max_bytes` without invoking JSON parsing (REQ-14).
- [x] 2.6 Validate and return `PluginManifest.model_validate_json(raw_bytes)` directly without calling `json.loads` (REQ-15).

## 3. Unit & Security Boundary Tests (`tests/test_artifact_loader.py`)

- [x] 3.1 Add happy-path tests verifying valid manifests in nested subdirectories and valid intra-root symlinks return `PluginManifest` with `entrypoints` as `tuple[str, ...]`.
- [x] 3.2 Add strict schema tests verifying `pydantic.ValidationError` for extra keys, `bool`-to-`int` and `str`-to-`int` coercion, `NaN`/`Infinity`/`-Infinity` literals, invalid JSON/UTF-8, and all boundary violations on `plugin_id`, `version_major`, `timeout_ms`, and `entrypoints`.
- [x] 3.3 Add path-containment tests verifying `ValueError` for empty `relative_path`, NUL bytes, `../` and `sub/../../` traversals, outside absolute paths, symlinks escaping `root_dir`, missing/non-directory `root_dir`, missing target files, and directory targets.
- [x] 3.4 Add bounded-read and direct-validation tests verifying `ValueError` for invalid `max_bytes` (`0`, `-1`, `True`, `1_048_577`), exact `max_bytes` success vs. `max_bytes + 1` rejection, and `monkeypatch` spy confirming `json.loads` is never called.
- [x] 3.5 Run `pytest` on `tests/test_artifact_loader.py` and verify all tests pass.
