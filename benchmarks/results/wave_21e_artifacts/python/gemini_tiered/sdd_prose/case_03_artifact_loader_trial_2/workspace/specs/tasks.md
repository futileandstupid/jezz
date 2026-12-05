# Tasks: `artifact_loader`

## 1. Package Layout & Schema Contract

- [x] 1.1 Create `src/artifact_loader/contracts.py` defining `PluginManifest(BaseModel)` with `ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)` and exact typed fields (`plugin_id`, `version_major`, `timeout_ms`, `entrypoints` with `Annotated` bounds) per REQ-001..REQ-007.
- [x] 1.2 Create `src/artifact_loader/__init__.py` re-exporting `PluginManifest` and `load_plugin_manifest` in `__all__`.

## 2. Secure Loader Implementation

- [x] 2.1 In `src/artifact_loader/loader.py`, define `MIN_MAX_BYTES = 1`, `DEFAULT_MAX_BYTES = 65_536`, `MAX_MAX_BYTES = 1_048_576`, and implement `_validate_max_bytes(max_bytes: int) -> None` to reject `bool`, non-`int`, and out-of-range values with `ValueError` prior to any filesystem access (REQ-008).
- [x] 2.2 Implement `_canonicalize_root_dir(root_dir: Path) -> Path` in `src/artifact_loader/loader.py` to validate `root_dir` exists and is a directory, returning its canonical resolved `Path` or raising `ValueError` (REQ-009).
- [x] 2.3 Implement `_resolve_contained_path(canonical_root: Path, relative_path: str) -> Path` in `src/artifact_loader/loader.py` to reject empty, whitespace-only, NUL-containing, absolute, and `..`-traversal paths, canonicalize with `resolve(strict=False)` (converting symlink loop errors to `ValueError`), enforce `is_relative_to(canonical_root)` and non-equality to `canonical_root`, and verify the target exists and is a regular file (REQ-010..REQ-013).
- [x] 2.4 Implement `_read_bounded_bytes(target_path: Path, max_bytes: int) -> bytes` in `src/artifact_loader/loader.py` to open in binary mode, verify `stat.S_ISREG` and `st_size <= max_bytes` via `os.fstat`, perform a bounded `read(max_bytes + 1)`, and raise `ValueError` if the payload exceeds `max_bytes` (REQ-014).
- [x] 2.5 Implement `load_plugin_manifest(root_dir: Path, relative_path: str, *, max_bytes: int = 65_536) -> PluginManifest` in `src/artifact_loader/loader.py` orchestrating validation, containment, bounded binary read, and direct `PluginManifest.model_validate_json(raw_bytes)` without importing or calling `json.loads` while propagating `pydantic.ValidationError` (REQ-015, REQ-016).

## 3. Unit Testing & Verification

- [x] 3.1 Create `tests/test_artifact_loader.py` with `pytest` unit tests for happy-path loading from nested relative paths, exact minimum/maximum boundary values for all `PluginManifest` fields, exact `max_bytes` payload length, and internal symlinks resolving strictly inside `root_dir` (REQ-017).
- [x] 3.2 Add strict schema rejection tests in `tests/test_artifact_loader.py` asserting `pydantic.ValidationError` for extra keys, boolean/string/float coercions on integer fields, `NaN`/`Infinity`/`-Infinity`, out-of-range field values, invalid `entrypoints` counts/lengths, and malformed JSON (REQ-001..REQ-007, REQ-016, REQ-017).
- [x] 3.3 Add filesystem containment tests in `tests/test_artifact_loader.py` asserting `ValueError` for `../` and nested traversals, outside and inside absolute paths, empty/whitespace/NUL paths, missing or non-directory `root_dir`, escaping file/directory/broken symlinks, and missing or directory targets inside `root_dir` (REQ-009..REQ-013, REQ-017).
- [x] 3.4 Add bounded-read and parser-enforcement tests in `tests/test_artifact_loader.py` verifying `ValueError` on invalid `max_bytes` (`0`, `-1`, `1_048_577`, `True`, `False`, `10.5`) prior to filesystem access, `ValueError` on `max_bytes + 1` payloads before `PluginManifest.model_validate_json` is invoked, and verifying via `monkeypatch` that `json.loads` is never called (REQ-008, REQ-014, REQ-015, REQ-017).
- [x] 3.5 Execute `pytest tests/test_artifact_loader.py`, verify all tests pass with zero failures, and update all completed items in `tasks.md` from `- [ ]` to `- [x]`.
