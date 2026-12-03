# tasks.md
# Tasks: artifact_loader

## Phase 1: Package Structure & Data Contracts

- [x] 1.1 Create `src/artifact_loader/__init__.py` re-exporting `PluginManifest` and `load_plugin_manifest`.
- [x] 1.2 Implement `src/artifact_loader/contracts.py` defining `EntrypointStr = Annotated[str, Field(min_length=1, max_length=128)]` and `class PluginManifest(BaseModel)` with `model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)`.
- [x] 1.3 Define `PluginManifest` fields with exact bounds: `plugin_id: str` (`min_length=1, max_length=64`), `version_major: int` (`ge=0, le=100`), `timeout_ms: int` (`ge=1, le=60_000`), and `entrypoints: tuple[EntrypointStr, ...]` (`min_length=1, max_length=16`).

## Phase 2: Secure Loader Implementation

- [x] 2.1 Implement `src/artifact_loader/loader.py` with constants `MIN_MANIFEST_BYTES = 1`, `MAX_MANIFEST_BYTES = 1_048_576`, `DEFAULT_MAX_BYTES = 65_536`, and signature `def load_plugin_manifest(root_dir: Path, relative_path: str, *, max_bytes: int = DEFAULT_MAX_BYTES) -> PluginManifest`.
- [x] 2.2 Add pre-I/O parameter validation raising `ValueError` when `max_bytes` is a `bool`, not an `int`, or outside `1..1_048_576`, and when `relative_path` is not a `str`, is empty, or is an absolute path.
- [x] 2.3 Add `root_dir` canonicalization and validation raising `ValueError` if `root_dir` is not a `Path`, fails to resolve (`OSError`/`RuntimeError`), does not exist, or is not a directory.
- [x] 2.4 Add target path canonicalization and containment checks resolving `resolved_root / relative_path`, wrapping `OSError`/`RuntimeError` (including symlink loops) into `ValueError`, verifying `resolved_target.is_relative_to(resolved_root)` and `resolved_target != resolved_root`, and verifying `resolved_target.exists()` and `resolved_target.is_file()`.
- [x] 2.5 Implement bounded binary read (`open(..., "rb")` and `read(max_bytes + 1)`) raising `ValueError` if `len(raw_bytes) > max_bytes` before JSON parsing.
- [x] 2.6 Validate bounded bytes directly via `PluginManifest.model_validate_json(raw_bytes)` without calling `json.loads`.

## Phase 3: Unit Tests & Verification

- [x] 3.1 Create `tests/test_artifact_loader.py` with `pytest` tests for valid manifest loading (`plugins/demo/manifest.json` returning `PluginManifest` with `tuple` `entrypoints`).
- [x] 3.2 Add schema strictness tests verifying `pydantic.ValidationError` on extra keys, `bool`/`str` coercion for `version_major`/`timeout_ms`, `NaN`/`Infinity`/`-Infinity`, and boundary violations on `plugin_id` (`0`, `65`), `version_major` (`-1`, `101`), `timeout_ms` (`0`, `60_001`), and `entrypoints` (`[]`, `17` items, `""`, `129`-char item).
- [x] 3.3 Add path and symlink containment tests verifying `ValueError` on empty `relative_path`, `../secret.json`, outside absolute paths (`/etc/passwd`), missing `root_dir`, file `root_dir`, directory target, and symlinks pointing outside `root_dir`.
- [x] 3.4 Add bounded-read and `max_bytes` tests verifying `ValueError` on `max_bytes=0`, `max_bytes=1_048_577`, `max_bytes=True`, and files of size `max_bytes + 1`, confirming via `monkeypatch` that `PluginManifest.model_validate_json` is not called on oversized files and `json.loads` is not used.
- [x] 3.5 Run `pytest` on `tests/test_artifact_loader.py` and verify all tests pass.
