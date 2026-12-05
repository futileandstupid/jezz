# Tasks: `artifact_loader` Plugin Manifest Loader

## Phase 1: Package & Schema Contract (`src/artifact_loader/contracts.py`)

- [x] 1.1 Create `src/artifact_loader/__init__.py` and `src/artifact_loader/contracts.py` with Python 3.14 explicit type annotations.
- [x] 1.2 Define `EntrypointStr = Annotated[str, Field(min_length=1, max_length=128)]` and `PluginManifest(BaseModel)` with `model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)`.
- [x] 1.3 Define `PluginManifest` fields with exact bounds: `plugin_id: str = Field(min_length=1, max_length=64)`, `version_major: int = Field(ge=0, le=100)`, `timeout_ms: int = Field(ge=1, le=60_000)`, and `entrypoints: tuple[EntrypointStr, ...] = Field(min_length=1, max_length=16)`.

## Phase 2: Path-Confined Bounded Loader (`src/artifact_loader/loader.py`)

- [x] 2.1 Create `src/artifact_loader/loader.py` defining `MIN_MAX_BYTES = 1`, `MAX_MAX_BYTES = 1_048_576`, `DEFAULT_MAX_BYTES = 65_536`, and `load_plugin_manifest(root_dir: Path, relative_path: str, *, max_bytes: int = 65_536) -> PluginManifest`.
- [x] 2.2 Implement parameter validation rejecting `bool`, non-`int`, or out-of-range `max_bytes` (`1..1_048_576`) with `ValueError`, and rejecting empty or non-`str` `relative_path` with `ValueError`.
- [x] 2.3 Implement `root_dir` canonicalization and directory checks, then resolve `canonical_root / relative_path` and enforce `resolved_target.is_relative_to(canonical_root)` prior to any target stat or open to block `../` traversal, outside absolute paths, and symlink escapes.
- [x] 2.4 Verify target existence (`FileNotFoundError`) and regular-file status (`ValueError`), then open in `"rb"` mode and read at most `max_bytes + 1` bytes, raising `ValueError` if `len(raw_bytes) > max_bytes` before JSON parsing.
- [x] 2.5 Delegate `raw_bytes` directly to `PluginManifest.model_validate_json(raw_bytes)` without importing `json` or calling `json.loads`.

## Phase 3: Unit Tests & Verification (`tests/test_artifact_loader.py`)

- [x] 3.1 Create `tests/test_artifact_loader.py` with `pytest` tests for valid manifest loading, exact `PluginManifest` field values, and `tuple` type for `entrypoints`.
- [x] 3.2 Add schema strictness tests verifying `ValidationError` on extra keys, `bool`/`int`/`str` coercion, `NaN`/`Infinity`/`-Infinity`, and exact min/max passing and out-of-bounds failing values for `plugin_id`, `version_major`, `timeout_ms`, and `entrypoints`.
- [x] 3.3 Add path containment tests verifying `ValueError` for `../` traversal, nested `sub/../../` traversal, outside absolute paths, and symlinks inside `root_dir` pointing outside `root_dir`.
- [x] 3.4 Add `max_bytes` and bounded-read tests covering invalid `max_bytes` (`0`, `-1`, `1_048_577`, `True`), exact-limit success (`len == max_bytes`), `max_bytes + 1` failure confirming `PluginManifest.model_validate_json` is not called, and verification that `json.loads` is never imported or invoked.
- [x] 3.5 Add fault-handling tests for missing `root_dir`, file-as-`root_dir`, missing target file, directory-as-target, invalid UTF-8 bytes, and malformed JSON, and run `pytest` to verify all tests pass.
