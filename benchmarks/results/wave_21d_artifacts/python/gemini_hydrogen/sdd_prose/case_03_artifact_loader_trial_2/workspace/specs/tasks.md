# tasks.md
# Implementation Tasks: `artifact_loader`

## Phase 1: Package Layout & Public Exports
- [x] 1.1 Create `src/artifact_loader/` package directory and `src/artifact_loader/__init__.py` re-exporting `PluginManifest` and `load_plugin_manifest` with `__all__ = ["PluginManifest", "load_plugin_manifest"]`.

## Phase 2: Strict Schema Contract (`src/artifact_loader/contracts.py`)
- [x] 2.1 Implement `PluginManifest(BaseModel)` in `src/artifact_loader/contracts.py` with `model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)` (REQ-1, REQ-6).
- [x] 2.2 Define `plugin_id: Annotated[str, Field(min_length=1, max_length=64)]` on `PluginManifest` (REQ-2).
- [x] 2.3 Define `version_major: Annotated[int, Field(ge=0, le=100)]` and `timeout_ms: Annotated[int, Field(ge=1, le=60_000)]` on `PluginManifest` (REQ-3, REQ-4).
- [x] 2.4 Define `entrypoints: Annotated[tuple[Annotated[str, Field(min_length=1, max_length=128)], ...], Field(min_length=1, max_length=16)]` on `PluginManifest` (REQ-5).

## Phase 3: Path-Confined & Size-Bounded Loader (`src/artifact_loader/loader.py`)
- [x] 3.1 Define constants `MAX_ALLOWED_BYTES: int = 1_048_576` and `DEFAULT_MAX_BYTES: int = 65_536` in `src/artifact_loader/loader.py`.
- [x] 3.2 Implement `_validate_max_bytes(max_bytes: int) -> int` to reject `bool`, non-`int`, `< 1`, and `> MAX_ALLOWED_BYTES` with a descriptive `ValueError` before any filesystem access (REQ-7).
- [x] 3.3 Implement `_resolve_confined_file(root_dir: Path, relative_path: str) -> Path` to reject empty/non-`str` `relative_path`, canonicalize `root_dir` (`resolve(strict=True)`) and verify `is_dir()`, resolve `canonical_root / relative_path` with `resolve(strict=True)`, enforce `canonical_target.is_relative_to(canonical_root)` (blocking `../`, outside absolute paths, and symlink escapes), and verify `canonical_target.is_file()` (REQ-8, REQ-9).
- [x] 3.4 Implement `_read_bounded_bytes(target_path: Path, max_bytes: int) -> bytes` to open in binary mode (`"rb"`), read at most `max_bytes + 1` bytes, and raise `ValueError` if `len(payload) > max_bytes` without parsing (REQ-10).
- [x] 3.5 Implement `load_plugin_manifest(root_dir: Path, relative_path: str, *, max_bytes: int = DEFAULT_MAX_BYTES) -> PluginManifest` composing `_validate_max_bytes`, `_resolve_confined_file`, `_read_bounded_bytes`, and `PluginManifest.model_validate_json(payload)` directly without importing or calling `json.loads` (REQ-11).

## Phase 4: Unit Testing & Verification (`tests/test_artifact_loader.py`)
- [x] 4.1 Add tests in `tests/test_artifact_loader.py` verifying valid manifest loading from `plugins/sample/manifest.json` returns `PluginManifest` with `entrypoints` as a `tuple[str, ...]`.
- [x] 4.2 Add tests verifying `pydantic.ValidationError` is raised for extra/unexpected keys, `bool`/`str`/`float` coercion on `int` fields, and `NaN`/`Infinity`/`-Infinity` tokens (REQ-1, REQ-3, REQ-4, REQ-6).
- [x] 4.3 Add boundary tests for `plugin_id` (`0`, `1`, `64`, `65` chars), `version_major` (`-1`, `0`, `100`, `101`), `timeout_ms` (`0`, `1`, `60_000`, `60_001`), and `entrypoints` (`0`, `1`, `16`, `17` items and item lengths `0`, `1`, `128`, `129`) (REQ-2, REQ-3, REQ-4, REQ-5).
- [x] 4.4 Add tests verifying `max_bytes` validation raises `ValueError` for `0`, `-1`, `1_048_577`, `True`, `False`, and non-`int` values before any filesystem access (REQ-7).
- [x] 4.5 Add tests verifying size-ceiling enforcement: exact `max_bytes` payload succeeds and `max_bytes + 1` payload raises `ValueError` without invoking `PluginManifest.model_validate_json` (REQ-10).
- [x] 4.6 Add tests verifying path confinement raises `ValueError` for `""`, `"../secret.json"`, outside absolute paths, non-existent paths, directories, and symlinks pointing outside `root_dir` (REQ-8, REQ-9).
- [x] 4.7 Add a test monkeypatching `json.loads` to raise `AssertionError` to confirm `load_plugin_manifest` validates directly via `PluginManifest.model_validate_json` without calling `json.loads` (REQ-11).
- [x] 4.8 Run `pytest` on `tests/test_artifact_loader.py` and confirm all tests pass.
