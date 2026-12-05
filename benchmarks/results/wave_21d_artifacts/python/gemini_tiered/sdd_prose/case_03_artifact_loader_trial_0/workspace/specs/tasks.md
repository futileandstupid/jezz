# Implementation Tasks: `artifact_loader`

## 1. Package Setup & Strict Data Contract

- [x] 1.1 Create `src/artifact_loader/contracts.py` defining `PluginManifest(BaseModel)` with `model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)` and strictly typed, bounded fields `plugin_id` (`str`, `1..64`), `version_major` (`int`, `0..100`), `timeout_ms` (`int`, `1..60_000`), and `entrypoints` (`tuple[str, ...]`, `1..16` items, each `1..128` chars) (REQ-001..REQ-007).
- [x] 1.2 Create `src/artifact_loader/__init__.py` re-exporting `PluginManifest` and `load_plugin_manifest` with an explicit `__all__`.

## 2. Confined Loader & Bounded Direct JSON Validation

- [x] 2.1 Create `src/artifact_loader/loader.py` defining `DEFAULT_MAX_BYTES = 65_536`, `MIN_MAX_BYTES = 1`, `MAX_MAX_BYTES = 1_048_576`, and `_validate_max_bytes(max_bytes: int) -> None` to reject `bool`, non-`int`, and out-of-range values with a descriptive `ValueError` before any filesystem access (REQ-008).
- [x] 2.2 Implement `_resolve_confined_path(root_dir: Path, relative_path: str) -> Path` in `src/artifact_loader/loader.py` to validate `root_dir` (must be an existing directory), validate `relative_path` (non-empty `str`, no `\x00`, not absolute), canonicalize both paths via `Path.resolve()`, enforce `resolved_target.is_relative_to(resolved_root)` (blocking `../` traversals and external symlinks while allowing internal symlinks), and verify the target exists (`FileNotFoundError`) and is a regular file (`ValueError`) (REQ-009..REQ-012).
- [x] 2.3 Implement `_read_bounded_bytes(path: Path, max_bytes: int) -> bytes` in `src/artifact_loader/loader.py` to open the target in `"rb"` mode, read at most `max_bytes + 1` bytes, and raise a descriptive `ValueError` if `len(payload) > max_bytes` (REQ-013).
- [x] 2.4 Implement `load_plugin_manifest(root_dir: Path, relative_path: str, *, max_bytes: int = DEFAULT_MAX_BYTES) -> PluginManifest` chaining `_validate_max_bytes`, `_resolve_confined_path`, `_read_bounded_bytes`, and returning `PluginManifest.model_validate_json(payload)` directly without importing `json` or calling `json.loads`, propagating `ValueError` / `pydantic.ValidationError` without swallowing exceptions (REQ-013..REQ-015).

## 3. Unit & Security Verification

- [x] 3.1 Create `tests/test_artifact_loader.py` with happy-path and boundary tests verifying public re-exports from `artifact_loader`, valid nested manifest loading, `tuple` type for `entrypoints`, and inclusive minimum/maximum boundary values for `plugin_id`, `version_major`, `timeout_ms`, and `entrypoints` (REQ-001..REQ-005).
- [x] 3.2 Add strict schema rejection tests in `tests/test_artifact_loader.py` verifying `pydantic.ValidationError` on extra keys, `bool`/`str`/`float` coercion for integer fields, non-string values for string fields, `NaN`/`Infinity`/`-Infinity`, out-of-range lengths/values, malformed JSON, and invalid UTF-8 bytes (REQ-001..REQ-007, REQ-015).
- [x] 3.3 Add filesystem containment and input validation tests in `tests/test_artifact_loader.py` covering `../` and `sub/../../` traversal escapes, outside absolute paths, external symlink escapes, permitted internal symlinks, empty and NUL-byte `relative_path`, missing or file-backed `root_dir`, missing confined files (`FileNotFoundError`), and directory targets (`ValueError`) (REQ-009..REQ-012).
- [x] 3.4 Add bounded-read and direct-validation tests in `tests/test_artifact_loader.py` covering invalid `max_bytes` (`0`, `-1`, `1_048_577`, `True`, `False`, `10.5`), exact `max_bytes` acceptance, `max_bytes + 1` rejection prior to `PluginManifest.model_validate_json` being called (verified via `monkeypatch`), and a `monkeypatch` guard failing if `json.loads` is ever called (REQ-008, REQ-013, REQ-014).

## 4. Final Verification & Completion

- [x] 4.1 Run `pytest` on `tests/test_artifact_loader.py` and confirm all unit and security tests pass.
- [x] 4.2 Review all modules against `spec.md`, `design.md`, and the Project Engineering Constitution (Python 3.14 type annotations, exact signatures, no `json.loads`, no silent exception swallowing) and toggle every completed checklist item in `tasks.md` from `- [ ]` to `- [x]`.
