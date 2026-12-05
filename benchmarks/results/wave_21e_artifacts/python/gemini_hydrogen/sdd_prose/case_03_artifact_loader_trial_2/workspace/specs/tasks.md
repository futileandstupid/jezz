# Tasks: `artifact_loader`

## 1. Package Setup & Schema Contract (`src/artifact_loader/contracts.py`)

- [x] 1.1 Create `src/artifact_loader/__init__.py` to expose the `artifact_loader` package and public exports (`PluginManifest`, `load_plugin_manifest`).
- [x] 1.2 Implement `EntrypointStr = Annotated[str, Field(min_length=1, max_length=128)]` and `PluginManifest(BaseModel)` in `src/artifact_loader/contracts.py` with `model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)`.
- [x] 1.3 Define `PluginManifest` fields with exact bounds in `src/artifact_loader/contracts.py`: `plugin_id: str` (`min_length=1, max_length=64`), `version_major: int` (`ge=0, le=100`), `timeout_ms: int` (`ge=1, le=60_000`), and `entrypoints: tuple[EntrypointStr, ...]` (`min_length=1, max_length=16`).

## 2. Confined Filesystem Loader (`src/artifact_loader/loader.py`)

- [x] 2.1 Define `MIN_MAX_BYTES = 1`, `MAX_MAX_BYTES = 1_048_576`, and `DEFAULT_MAX_BYTES = 65_536` in `src/artifact_loader/loader.py`, and implement `_validate_max_bytes(max_bytes: int) -> None` to raise `ValueError` for `bool`, non-`int`, or values outside `1..1_048_576` before any filesystem access.
- [x] 2.2 Implement `_resolve_confined_file(root_dir: Path, relative_path: str) -> Path` in `src/artifact_loader/loader.py` to reject empty or absolute `relative_path`, canonicalize `root_dir` and target via `Path.resolve()`, verify `canonical_root.is_dir()`, enforce `canonical_target.is_relative_to(canonical_root)` and `canonical_target != canonical_root` (blocking `../` traversals and escaping symlinks), and verify `canonical_target.exists()` and `canonical_target.is_file()`.
- [x] 2.3 Implement `_read_bounded_bytes(file_path: Path, max_bytes: int) -> bytes` in `src/artifact_loader/loader.py` to open `file_path` in `"rb"` mode, verify `stat.S_ISREG(os.fstat(f.fileno()).st_mode)`, read at most `max_bytes + 1` bytes, and raise `ValueError` if `len(payload) > max_bytes`.
- [x] 2.4 Implement `load_plugin_manifest(root_dir: Path, relative_path: str, *, max_bytes: int = DEFAULT_MAX_BYTES) -> PluginManifest` in `src/artifact_loader/loader.py` to orchestrate `_validate_max_bytes`, `_resolve_confined_file`, `_read_bounded_bytes`, and direct `PluginManifest.model_validate_json(payload)` without importing or calling `json.loads`, propagating `pydantic.ValidationError` on invalid JSON or schema violations.

## 3. Unit Tests & Verification (`tests/test_artifact_loader.py`)

- [x] 3.1 Add `pytest` tests in `tests/test_artifact_loader.py` for loading a valid nested manifest (`plugins/sample/manifest.json`) and verifying all `PluginManifest` fields including `tuple` `entrypoints`.
- [x] 3.2 Add `pytest` tests in `tests/test_artifact_loader.py` for strict schema rejections: extra keys (`extra="forbid"`), `bool` and `str` coercion on integer fields (`strict=True`), non-`str` values for string fields, `NaN`/`Infinity`/`-Infinity` (`allow_inf_nan=False`), and out-of-bounds values for `plugin_id`, `version_major`, `timeout_ms`, and `entrypoints`.
- [x] 3.3 Add `pytest` tests in `tests/test_artifact_loader.py` for path containment and canonicalization: `../` traversal (`"../secret.json"`, `"sub/../../secret.json"`), outside absolute paths (`"/etc/passwd"`), symlinks escaping `root_dir`, empty `relative_path`, and missing or directory targets raising `ValueError`.
- [x] 3.4 Add `pytest` tests in `tests/test_artifact_loader.py` for `max_bytes` range validation (`0`, `-1`, `True`, `1_048_577`), bounded read ceiling enforcement (e.g., `129`-byte file with `max_bytes=128`), malformed JSON `ValidationError` propagation, and verifying `json.loads` is never called via `monkeypatch`.
- [x] 3.5 Run `pytest tests/test_artifact_loader.py` and verify all unit tests pass.