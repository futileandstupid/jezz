# tasks.md
# Implementation Tasks: `artifact_loader` Package

## Phase 1: Package Structure & Strict Schema Contract (`src/artifact_loader/`)

- [x] 1.1 Create `src/artifact_loader/__init__.py` exporting `PluginManifest` and `load_plugin_manifest` via `__all__`.
- [x] 1.2 Create `src/artifact_loader/contracts.py` defining `PluginManifest(BaseModel)` with `model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False, frozen=True)` (REQ-001, REQ-006).
- [x] 1.3 Define typed fields on `PluginManifest`: `plugin_id: Annotated[str, Field(min_length=1, max_length=64)]`, `version_major: Annotated[int, Field(ge=0, le=100)]`, `timeout_ms: Annotated[int, Field(ge=1, le=60_000)]`, and `entrypoints: Annotated[tuple[Annotated[str, Field(min_length=1, max_length=128)], ...], Field(min_length=1, max_length=16)]` (REQ-002, REQ-003, REQ-004, REQ-005).

## Phase 2: Path Confinement & Bounded Loader (`src/artifact_loader/loader.py`)

- [x] 2.1 Implement `_MIN_MAX_BYTES = 1`, `_MAX_MAX_BYTES = 1_048_576`, `_DEFAULT_MAX_BYTES = 65_536`, and `_validate_max_bytes(max_bytes: int) -> int` rejecting `bool`, non-`int`, and out-of-range values with `ValueError` (REQ-007).
- [x] 2.2 Implement `_resolve_confined_file(root_dir: Path, relative_path: str) -> Path` with lexical checks before filesystem access (rejecting non-`str`, empty string, `\x00`, absolute/drive-anchored paths, and `..` segments with `ValueError`) (REQ-008).
- [x] 2.3 Extend `_resolve_confined_file` to canonicalize `root_dir` and the target path via `resolve(strict=True)` (catching `OSError`/`RuntimeError` and raising `ValueError` with `from exc`), enforce strict containment (`is_relative_to(resolved_root)` and `resolved_target != resolved_root`), and verify `resolved_root.is_dir()` and `resolved_target.is_file()` (REQ-009, REQ-010).
- [x] 2.4 Implement `_read_bounded_bytes(file_path: Path, max_bytes: int) -> bytes` checking `stat().st_size > max_bytes` prior to opening, then reading at most `max_bytes + 1` bytes and raising `ValueError` if `len(payload) > max_bytes` (REQ-011).
- [x] 2.5 Implement `load_plugin_manifest(root_dir: Path, relative_path: str, *, max_bytes: int = _DEFAULT_MAX_BYTES) -> PluginManifest` orchestrating `_validate_max_bytes`, `_resolve_confined_file`, `_read_bounded_bytes`, and returning `PluginManifest.model_validate_json(payload)` directly without calling `json.loads` (REQ-012).

## Phase 3: Unit Test Suite (`tests/test_artifact_loader.py`)

- [x] 3.1 Add normal-flow tests in `tests/test_artifact_loader.py` verifying nested valid manifest loading, `entrypoints` as `tuple[str, ...]`, immutability (`frozen=True`), and monkeypatching `json.loads` to assert it is never called.
- [x] 3.2 Add schema strictness tests verifying `ValidationError` on extra keys, `bool`/`str` coercion for `version_major` and `timeout_ms`, non-finite floats (`NaN`, `Infinity`, `-Infinity`), and all inclusive/exclusive field boundaries (`plugin_id` 0/1/64/65, `version_major` -1/0/100/101, `timeout_ms` 0/1/60000/60001, `entrypoints` 0/1/16/17 items and item lengths 0/1/128/129).
- [x] 3.3 Add path confinement and symlink security tests verifying `ValueError` for `""`, `"a\x00b.json"`, `"."`, `"../secret.json"`, `"sub/../../secret.json"`, absolute paths (`"/etc/passwd"`), symlinks inside `root_dir` pointing outside `root_dir`, missing files, and directory targets.
- [x] 3.4 Add bounded-read and parameter tests verifying `ValueError` for `max_bytes` values `0`, `-1`, `1_048_577`, `True`, and `False`, verifying `max_bytes + 1` byte files fail before `PluginManifest.model_validate_json` is called (via spy/monkeypatch), and verifying files of exactly `max_bytes` bytes succeed.

## Phase 4: Verification

- [x] 4.1 Run `pytest` on `tests/test_artifact_loader.py` and confirm all tests pass without skipped or relaxed assertions.