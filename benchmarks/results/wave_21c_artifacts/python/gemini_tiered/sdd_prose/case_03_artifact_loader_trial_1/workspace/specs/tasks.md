# Implementation Tasks: `artifact_loader`

## Phase 1: Package Structure & Strict Data Contract

- [x] 1.1 Create the package and test layout (`src/artifact_loader/__init__.py`, `src/artifact_loader/contracts.py`, `src/artifact_loader/loader.py`, and `tests/test_artifact_loader.py`) targeting Python 3.14 and Pydantic v2.
- [x] 1.2 Implement `EntrypointStr` and `PluginManifest(BaseModel)` in `src/artifact_loader/contracts.py` with `ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)` and exact field constraints (`plugin_id` length `1..64`, `version_major` `0..100`, `timeout_ms` `1..60_000`, `entrypoints` `tuple[EntrypointStr, ...]` of `1..16` items each length `1..128`) (REQ-01..REQ-06).

## Phase 2: Root-Confined, Bounded-Size Manifest Loader

- [x] 2.1 Define `MIN_MAX_BYTES = 1`, `MAX_MAX_BYTES = 1_048_576`, and `DEFAULT_MAX_BYTES = 65_536`, and implement `_validate_max_bytes` (rejecting `bool`, non-`int`, and out-of-range values with `ValueError`) and `_validate_relative_path` (rejecting non-`str`, empty strings, and NUL bytes with `ValueError`) in `src/artifact_loader/loader.py` (REQ-08, REQ-10).
- [x] 2.2 Implement `_resolve_root_dir` and `_resolve_confined_path` in `src/artifact_loader/loader.py` to validate and canonicalize `root_dir`, resolve the target path, enforce `resolved_target.is_relative_to(canonical_root)` containment (blocking `../` traversal, outside absolute paths, and escaping symlinks), and verify the target is an existing regular file distinct from `canonical_root` (REQ-09, REQ-10, REQ-11).
- [x] 2.3 Implement `_read_bounded_bytes` in `src/artifact_loader/loader.py` using binary mode open, `os.fstat` regular-file (`stat.S_ISREG`) and `st_size > max_bytes` checks, and a bounded `fh.read(max_bytes + 1)` ceiling raising `ValueError` if exceeded prior to parsing (REQ-11, REQ-12).
- [x] 2.4 Implement `load_plugin_manifest(root_dir: Path, relative_path: str, *, max_bytes: int = 65_536) -> PluginManifest` in `src/artifact_loader/loader.py` orchestrating all validation stages and calling `PluginManifest.model_validate_json(raw_bytes)` directly without importing `json` or invoking `json.loads` while letting `pydantic.ValidationError` propagate; export `PluginManifest` and `load_plugin_manifest` in `src/artifact_loader/__init__.py` via `__all__` (REQ-07, REQ-13, REQ-14).

## Phase 3: Unit & Security Verification (`tests/test_artifact_loader.py`)

- [x] 3.1 Add `pytest` tests in `tests/test_artifact_loader.py` covering valid nested manifest loading (verifying exact field values and `tuple` `entrypoints`) and exact lower/upper boundary values for `plugin_id` (`1`, `64`), `version_major` (`0`, `100`), `timeout_ms` (`1`, `60_000`), and `entrypoints` count (`1`, `16`) and item lengths (`1`, `128`) (REQ-02..REQ-05, REQ-07, REQ-15).
- [x] 3.2 Add `pytest` tests in `tests/test_artifact_loader.py` verifying strict schema rejections: unknown extra keys, `bool`/`str`/`float` coercion on integer fields, `NaN`/`Infinity`/`-Infinity`, out-of-range values for all fields and `entrypoints`, and malformed JSON syntax propagating `pydantic.ValidationError` (REQ-01, REQ-06, REQ-14, REQ-15).
- [x] 3.3 Add `pytest` tests in `tests/test_artifact_loader.py` verifying root and path containment: nonexistent or non-directory `root_dir`, empty or NUL-byte `relative_path`, `../` traversal, outside absolute path, symlink inside `root_dir` pointing outside `root_dir`, and nonexistent or directory targets inside `root_dir` (REQ-09, REQ-10, REQ-11, REQ-15).
- [x] 3.4 Add `pytest` tests in `tests/test_artifact_loader.py` verifying `max_bytes` bounds (`0`, `-1`, `1_048_577`, `True`), exact `max_bytes` acceptance vs. `max_bytes + 1` rejection before `PluginManifest.model_validate_json` is called (via spy/monkeypatch), and direct `PluginManifest.model_validate_json` invocation while `json.loads` is patched to fail (REQ-08, REQ-12, REQ-13, REQ-15).

## Phase 4: Final Verification & Checklist Closure

- [x] 4.1 Run `pytest` on `tests/test_artifact_loader.py`, verify all tests pass, confirm no `json.loads` usage exists in `src/artifact_loader/`, and update every completed checklist item in `tasks.md` from `- [ ]` to `- [x]`.