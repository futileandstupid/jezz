# Tasks: `artifact_loader`

## 1. Package Structure & Strict Schema Contract

- [x] 1.1 Create `src/artifact_loader/contracts.py` defining `PluginManifest(BaseModel)` with `ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)` and strictly typed `Annotated` fields: `plugin_id` (`str`, length `1..64`), `version_major` (`int`, `0..100`), `timeout_ms` (`int`, `1..60_000`), and `entrypoints` (`tuple[str, ...]`, length `1..16`, each element length `1..128`).
- [x] 1.2 Create `src/artifact_loader/__init__.py` re-exporting `PluginManifest` and `load_plugin_manifest` with explicit `__all__ = ["PluginManifest", "load_plugin_manifest"]`.

## 2. Root-Confined & Bounded Manifest Loader

- [x] 2.1 Create `src/artifact_loader/loader.py` with size constants (`MIN_MAX_BYTES = 1`, `MAX_MAX_BYTES = 1_048_576`, `DEFAULT_MAX_BYTES = 65_536`) and implement `_validate_max_bytes(max_bytes: int) -> None` to reject `bool`, non-`int`, and out-of-range values (`< 1` or `> 1_048_576`) with a descriptive `ValueError` before accessing the filesystem.
- [x] 2.2 Implement `_resolve_confined_file(root_dir: Path, relative_path: str) -> Path` in `src/artifact_loader/loader.py` to validate and canonicalize `root_dir` (must be an existing directory), reject non-`str`/empty/NUL-containing `relative_path`, resolve symlinks and `..` segments while converting `OSError`/`RuntimeError` symlink loops to `ValueError`, enforce `resolved_target.is_relative_to(canonical_root)` prior to existence checks, and verify `resolved_target.exists() and resolved_target.is_file()`.
- [x] 2.3 Implement `_read_bounded_bytes(target_path: Path, max_bytes: int) -> bytes` in `src/artifact_loader/loader.py` using binary mode (`"rb"`) and `fh.read(max_bytes + 1)`, raising a descriptive `ValueError` if `len(raw_bytes) > max_bytes` before any JSON parsing occurs.
- [x] 2.4 Implement `load_plugin_manifest(root_dir: Path, relative_path: str, *, max_bytes: int = DEFAULT_MAX_BYTES) -> PluginManifest` in `src/artifact_loader/loader.py` chaining `_validate_max_bytes`, `_resolve_confined_file`, `_read_bounded_bytes`, and returning `PluginManifest.model_validate_json(raw_bytes)` directly without importing or calling `json.loads` and without swallowing `pydantic.ValidationError`.

## 3. Unit & Security Test Suite

- [x] 3.1 Create `tests/test_artifact_loader.py` with `pytest` tests verifying valid manifest loading (including nested relative paths and public package imports) and exact boundary validation (both passing exact bounds and rejecting just-outside bounds for `plugin_id`, `version_major`, `timeout_ms`, and `entrypoints`).
- [x] 3.2 Add `pytest` tests in `tests/test_artifact_loader.py` verifying `PluginManifest` strictness: rejecting extra keys, `bool` for `int`, numeric `str` for `int`, non-`str` for `str`, and `NaN`/`Infinity`/`-Infinity` tokens with `pydantic.ValidationError`.
- [x] 3.3 Add `pytest` security tests in `tests/test_artifact_loader.py` verifying path confinement: permitting valid in-root symlinks while raising `ValueError` for `../` traversal, absolute paths outside `root_dir`, escaping symlinks, empty `relative_path`, NUL bytes in `relative_path`, missing or non-directory `root_dir`, missing targets, and directory targets.
- [x] 3.4 Add `pytest` tests in `tests/test_artifact_loader.py` verifying `max_bytes` parameter validation (`0`, `-1`, `1_048_577`, `True`, `False`), exact `max_bytes` payload acceptance, and pre-parse `ValueError` rejection of `max_bytes + 1` oversized files (asserting `PluginManifest.model_validate_json` is not called).
- [x] 3.5 Add `pytest` tests in `tests/test_artifact_loader.py` verifying that `load_plugin_manifest` never calls `json.loads` (by monkeypatching `json.loads` to raise `AssertionError`) and propagates `pydantic.ValidationError` on invalid UTF-8 bytes and malformed JSON.
- [x] 3.6 Execute `pytest` across `tests/test_artifact_loader.py`, confirm all tests pass, and mark all completed checklist items in `tasks.md`.