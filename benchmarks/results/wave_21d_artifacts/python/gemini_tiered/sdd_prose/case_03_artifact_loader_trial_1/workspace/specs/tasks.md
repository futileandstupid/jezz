# Tasks: `artifact_loader` Plugin Manifest Loader

## 1. Package Structure & Strict Contract (`src/artifact_loader/`)

- [x] 1.1 Create package directory `src/artifact_loader/` and implement `src/artifact_loader/contracts.py` defining `EntrypointStr` (`Annotated[str, StringConstraints(min_length=1, max_length=128)]`) and `PluginManifest(BaseModel)` with `model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)`.
- [x] 1.2 Define all strictly typed fields and inclusive bounds on `PluginManifest` in `src/artifact_loader/contracts.py`: `plugin_id: str` (`min_length=1, max_length=64`), `version_major: int` (`ge=0, le=100`), `timeout_ms: int` (`ge=1, le=60_000`), and `entrypoints: tuple[EntrypointStr, ...]` (`min_length=1, max_length=16`).
- [x] 1.3 Create `src/artifact_loader/__init__.py` re-exporting `PluginManifest` and `load_plugin_manifest` via `__all__`.

## 2. Path-Confined Loader & Direct JSON Validation (`src/artifact_loader/loader.py`)

- [x] 2.1 Create `src/artifact_loader/loader.py` with module constants `MIN_MAX_BYTES: Final[int] = 1`, `MAX_MAX_BYTES: Final[int] = 1_048_576`, and `DEFAULT_MAX_BYTES: Final[int] = 65_536`, without importing Python's `json` module.
- [x] 2.2 Implement `_validate_max_bytes(max_bytes: int) -> None` to verify `type(max_bytes) is int` (rejecting `bool` and non-`int` values) and `MIN_MAX_BYTES <= max_bytes <= MAX_MAX_BYTES`, raising a descriptive `ValueError` before any filesystem access.
- [x] 2.3 Implement `_resolve_confined_path(root_dir: Path, relative_path: str) -> Path` to validate `root_dir` exists and is a directory, canonicalize `root_dir`, reject empty/null-byte/absolute `relative_path` values, canonicalize `(canonical_root / relative_path)` (converting symlink-loop or OS errors to `ValueError`), verify strict containment (`resolved_target.is_relative_to(canonical_root)` and `resolved_target != canonical_root`), and verify the resolved target exists and is a regular file.
- [x] 2.4 Implement `_read_bounded_bytes(target_path: Path, max_bytes: int) -> bytes` to open `target_path` in binary mode, read at most `max_bytes + 1` bytes, wrap `OSError` in a descriptive `ValueError`, and raise `ValueError` if `len(raw_bytes) > max_bytes` prior to JSON parsing.
- [x] 2.5 Implement `load_plugin_manifest(root_dir: Path, relative_path: str, *, max_bytes: int = DEFAULT_MAX_BYTES) -> PluginManifest` orchestrating `_validate_max_bytes`, `_resolve_confined_path`, `_read_bounded_bytes`, and direct validation via `PluginManifest.model_validate_json(raw_bytes)` without calling `json.loads` or swallowing exceptions.

## 3. Unit Test Suite (`tests/test_artifact_loader.py`)

- [x] 3.1 Create `tests/test_artifact_loader.py` with fixtures and tests for valid manifest loading (nested relative path returning `PluginManifest` with `tuple[str, ...]` `entrypoints`) and in-root symlink loading (`alias.json -> real/manifest.json`).
- [x] 3.2 Add tests verifying exact inclusive boundary values for `plugin_id` (lengths 1 and 64), `version_major` (0 and 100), `timeout_ms` (1 and 60_000), `entrypoints` (1 and 16 items of lengths 1 and 128), and `max_bytes` (exact payload byte length, `1`, and `1_048_576`).
- [x] 3.3 Add tests verifying strict schema rejections (`pydantic.ValidationError` / `ValueError`): extra keys, boolean/string/float coercion for `int` fields, non-string `plugin_id`, `NaN`/`Infinity`/`-Infinity` tokens, out-of-range lengths and integers, empty or oversized `entrypoints` items, malformed JSON, and invalid UTF-8 bytes.
- [x] 3.4 Add tests verifying path confinement and filesystem error handling (`ValueError`): `../` directory traversal escapes, outside absolute paths, symlinks escaping `root_dir`, empty `relative_path`, null bytes in `relative_path`, non-existent or non-directory `root_dir`, missing target file, and directory target.
- [x] 3.5 Add tests verifying bounded byte enforcement and direct validation: invalid `max_bytes` (`0`, `-1`, `1_048_577`, `True`, `False`), file size `max_bytes + 1` raising `ValueError` while asserting `PluginManifest.model_validate_json` is not called, and monkeypatching `json.loads` to fail while verifying `load_plugin_manifest` succeeds.

## 4. Verification & Completion

- [x] 4.1 Run `pytest` on `tests/test_artifact_loader.py` and verify all tests pass with zero warnings or errors.
- [x] 4.2 Review implementation against `spec.md`, `design.md`, and SDD Governance rules (exact public signatures, Python 3.14 type annotations, no `json.loads`, no silent exception swallowing) and mark all completed checklist items in `tasks.md` as `- [x]`.