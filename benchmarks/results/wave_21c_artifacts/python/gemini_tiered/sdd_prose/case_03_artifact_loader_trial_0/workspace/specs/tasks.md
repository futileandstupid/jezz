# Tasks: `artifact_loader`

## 1. Package Structure & Strict Schema Contract (`contracts.py`)

- [x] 1.1 Create `src/artifact_loader/contracts.py` defining `Entrypoint = Annotated[str, Field(min_length=1, max_length=128)]` and `PluginManifest(BaseModel)` with `model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False, frozen=True)` (REQ-001).
- [x] 1.2 Define strictly typed fields and inclusive bounds on `PluginManifest`: `plugin_id: str = Field(min_length=1, max_length=64)`, `version_major: int = Field(ge=0, le=100)`, `timeout_ms: int = Field(ge=1, le=60_000)`, and `entrypoints: tuple[Entrypoint, ...] = Field(min_length=1, max_length=16)` (REQ-002, REQ-003, REQ-004, REQ-005).

## 2. Contained, Byte-Bounded Manifest Loader (`loader.py` & `__init__.py`)

- [x] 2.1 Create `src/artifact_loader/loader.py` with constants `MIN_MAX_BYTES = 1`, `MAX_MAX_BYTES = 1_048_576`, and `DEFAULT_MAX_BYTES = 65_536`, and implement `_validate_max_bytes(max_bytes: int) -> None` to reject `bool`, non-`int`, and values outside `1..1_048_576` with `ValueError` (REQ-006).
- [x] 2.2 Implement `_resolve_root_dir(root_dir: Path) -> Path` in `src/artifact_loader/loader.py` to validate `isinstance(root_dir, Path)`, canonicalize via `root_dir.resolve()` (converting `OSError` to `ValueError`), and verify existence and directory type (REQ-007, REQ-012).
- [x] 2.3 Implement `_resolve_contained_file(canonical_root: Path, relative_path: str) -> Path` in `src/artifact_loader/loader.py` to reject empty strings, non-`str`, and NUL bytes (`\x00`), canonicalize `(canonical_root / relative_path).resolve()`, enforce `candidate.is_relative_to(canonical_root)` (blocking `../` traversals, outside absolute paths, and escaping symlinks while allowing internal symlinks), and verify the target exists and is a regular file (`is_file()`) (REQ-008, REQ-009, REQ-012).
- [x] 2.4 Implement `_read_bounded_bytes(file_path: Path, max_bytes: int) -> bytes` in `src/artifact_loader/loader.py` to read at most `max_bytes + 1` bytes in binary mode, raise `ValueError` if `len(payload) > max_bytes`, and wrap `OSError` as `ValueError` without swallowing exceptions (REQ-010, REQ-012).
- [x] 2.5 Implement `load_plugin_manifest(root_dir: Path, relative_path: str, *, max_bytes: int = DEFAULT_MAX_BYTES) -> PluginManifest` in `src/artifact_loader/loader.py` executing the 5-stage pipeline and validating raw bytes directly via `PluginManifest.model_validate_json(payload)` without importing or calling `json.loads` (REQ-010, REQ-011, REQ-012).
- [x] 2.6 Create `src/artifact_loader/__init__.py` exporting `PluginManifest` and `load_plugin_manifest` via `__all__`.

## 3. Unit & Security Verification Suite (`tests/test_artifact_loader.py`)

- [x] 3.1 Add contract unit tests in `tests/test_artifact_loader.py` covering valid nominal manifests, exact lower and upper boundary values (`plugin_id` length 1 and 64, `version_major` 0 and 100, `timeout_ms` 1 and 60_000, `entrypoints` length 1 and 16 with item lengths 1 and 128), and immutability (`frozen=True`).
- [x] 3.2 Add negative schema validation tests in `tests/test_artifact_loader.py` verifying `ValidationError` on extra keys, boolean/string/float coercion for `int` fields, non-finite numbers (`NaN`, `Infinity`, `-Infinity`), malformed JSON, and out-of-range `plugin_id`, `version_major`, `timeout_ms`, and `entrypoints` values.
- [x] 3.3 Add loader functional and containment tests in `tests/test_artifact_loader.py` using `tmp_path` for nested valid loads, `../` traversal rejection, outside absolute path rejection, escaping symlink rejection, internal symlink acceptance, invalid `root_dir`, empty/NUL `relative_path`, missing target file, and directory target rejection.
- [x] 3.4 Add bounded-read and direct-validation tests in `tests/test_artifact_loader.py` verifying exact `max_bytes` succeeds, `max_bytes + 1` raises `ValueError` before `PluginManifest.model_validate_json` is called (verified via monkeypatch), invalid `max_bytes` values (`0`, `-10`, `1_048_577`, `True`, `False`) raise `ValueError`, and monkeypatching `json.loads` to raise `AssertionError` still allows `load_plugin_manifest` to succeed.

## 4. Final Verification

- [x] 4.1 Run `pytest` on `tests/test_artifact_loader.py` and confirm all tests pass with zero warnings or failures.
