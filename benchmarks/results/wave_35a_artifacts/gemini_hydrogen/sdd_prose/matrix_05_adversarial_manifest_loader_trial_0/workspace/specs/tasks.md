# Tasks: artifact_loader

## 1. Package & Contract Implementation

- [x] 1.1 Create package layout (`src/artifact_loader/__init__.py`, `src/artifact_loader/contracts.py`, `src/artifact_loader/loader.py`, and `tests/test_artifact_loader.py`).
- [x] 1.2 Implement `PluginManifest(BaseModel)` in `src/artifact_loader/contracts.py` with `ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)` (REQ-1).
- [x] 1.3 Define `PluginManifest` fields and constraints in `src/artifact_loader/contracts.py`: `plugin_id` (`str`, len `1..64`), `version_major` (`int`, `0..100`), `timeout_ms` (`int`, `1..60_000`), and `entrypoints` (`tuple[str, ...]`, len `1..16`, item len `1..128`) (REQ-2, REQ-3, REQ-4, REQ-5).

## 2. Root-Confined Manifest Loader

- [x] 2.1 Implement `MAX_ALLOWED_BYTES = 1_048_576` and `load_plugin_manifest(root_dir: Path, relative_path: str, *, max_bytes: int = 65_536) -> PluginManifest` signature in `src/artifact_loader/loader.py`.
- [x] 2.2 Validate `max_bytes` is a non-bool `int` in `1..1_048_576` before any filesystem access, raising `ValueError` on invalid input (REQ-6).
- [x] 2.3 Validate `root_dir` (`Path`) and `relative_path` (non-empty `str`, no NUL byte, not absolute) raising `ValueError` on invalid inputs (REQ-7).
- [x] 2.4 Canonicalize `root_dir` and target path with `.resolve(strict=True)` (wrapping `OSError` in `ValueError`), verify `root_dir.is_dir()`, enforce `target.is_relative_to(canonical_root)` to block `../` and symlink escapes, and verify `target.is_file()` (REQ-7, REQ-8).
- [x] 2.5 Read at most `max_bytes + 1` bytes in binary mode and raise `ValueError` if `len(raw_bytes) > max_bytes` before parsing (REQ-9).
- [x] 2.6 Decode `raw_bytes` as UTF-8 (raising `ValueError` on `UnicodeDecodeError`) and validate directly via `PluginManifest.model_validate_json(raw_text)` without `json.loads` (REQ-10).
- [x] 2.7 Export `PluginManifest` and `load_plugin_manifest` in `src/artifact_loader/__init__.py`.

## 3. Unit Tests & Verification

- [x] 3.1 Add `tests/test_artifact_loader.py` test for valid manifest loading and `isinstance(manifest.entrypoints, tuple)`.
- [x] 3.2 Add tests for strict contract validation: extra keys, `bool`/`str` coercion rejection, `NaN`/`Infinity` rejection, and lower/upper boundary passes and violations for `plugin_id`, `version_major`, `timeout_ms`, and `entrypoints`.
- [x] 3.3 Add tests for path confinement: relative `../` traversal, absolute paths, empty/NUL `relative_path`, symlinks escaping `root_dir`, missing files, directory targets, and invalid `root_dir`.
- [x] 3.4 Add tests for `max_bytes` and decoding: invalid `max_bytes` (`0`, `-1`, `1_048_577`, `True`, `False`, `1.5`), exact `max_bytes` pass, `max_bytes + 1` rejection without calling `PluginManifest.model_validate_json` (via `monkeypatch`), and invalid UTF-8 bytes.
- [x] 3.5 Run `pytest` on `tests/test_artifact_loader.py` and verify all tests pass.
