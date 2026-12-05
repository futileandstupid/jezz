# Implementation Tasks: `artifact_loader`

## Phase 1: Package Scaffolding & Strict Data Contract

- [x] 1.1 Create `src/artifact_loader/contracts.py` defining `PluginManifest(BaseModel)` with `ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)` and exact typed field constraints (`plugin_id` 1..64, `version_major` 0..100, `timeout_ms` 1..60_000, `entrypoints` tuple of 1..16 strings each 1..128) (REQ-01..REQ-06).
- [x] 1.2 Create `src/artifact_loader/__init__.py` re-exporting `PluginManifest` and `load_plugin_manifest` via `__all__`.

## Phase 2: Path Containment, Bounded Read & Direct JSON Loader

- [x] 2.1 Implement `src/artifact_loader/loader.py` module constants (`DEFAULT_MAX_BYTES = 65_536`, `MIN_MAX_BYTES = 1`, `MAX_ALLOWED_BYTES = 1_048_576`) and `_validate_max_bytes(max_bytes: int) -> int` rejecting `bool`, non-`int`, and values outside `1..1_048_576` with `ValueError` before any filesystem access (REQ-07).
- [x] 2.2 Implement `_resolve_root_dir(root_dir: Path) -> Path` in `src/artifact_loader/loader.py` to validate `Path` type, canonicalize with `resolve(strict=True)`, verify `is_dir()`, and raise `ValueError` on missing or non-directory roots (REQ-08).
- [x] 2.3 Implement `_resolve_confined_path(resolved_root: Path, relative_path: str) -> Path` in `src/artifact_loader/loader.py` to reject empty strings, null bytes, absolute paths, `..` path segments, missing/unresolvable targets, symlinks escaping `resolved_root` via `is_relative_to(resolved_root)`, and non-file targets with `ValueError` (REQ-09..REQ-12).
- [x] 2.4 Implement `_read_bounded_bytes(target_path: Path, max_bytes: int) -> bytes` in `src/artifact_loader/loader.py` using `target_path.open("rb")`, `os.fstat` (`stat.S_ISREG` and `st_size > max_bytes` check), and `handle.read(max_bytes + 1)` with a post-read size check raising `ValueError` on overflow (REQ-12, REQ-13).
- [x] 2.5 Implement `load_plugin_manifest(root_dir: Path, relative_path: str, *, max_bytes: int = DEFAULT_MAX_BYTES) -> PluginManifest` in `src/artifact_loader/loader.py` orchestrating steps 2.1–2.4 and calling `PluginManifest.model_validate_json(raw_bytes)` directly without importing or calling `json.loads` and without swallowing `ValidationError`/`ValueError` (REQ-14, REQ-15).

## Phase 3: Unit Test Suite (`tests/test_artifact_loader.py`)

- [x] 3.1 Add happy-path and boundary tests in `tests/test_artifact_loader.py` covering nested relative paths, `entrypoints` deserializing as `tuple[str, ...]`, exact min/max field boundaries (`len(plugin_id) in {1, 64}`, `version_major in {0, 100}`, `timeout_ms in {1, 60_000}`, `len(entrypoints) in {1, 16}`, `len(entrypoint) in {1, 128}`), exact `max_bytes` payload length, and valid in-root symlinks.
- [x] 3.2 Add strict schema rejection tests in `tests/test_artifact_loader.py` covering extra metadata keys, `bool`/`str`/`float` coercion on integer fields, non-string `plugin_id` and `entrypoints` elements, `NaN`/`Infinity`/`-Infinity`, out-of-range field bounds, malformed JSON, and invalid UTF-8 bytes (verifying `ValidationError`).
- [x] 3.3 Add path containment and filesystem error tests in `tests/test_artifact_loader.py` covering `../` traversal (`../secret.json`, `sub/../../secret.json`, `sub/../manifest.json`), absolute paths (outside and inside `root_dir`), empty and null-byte `relative_path`, file and directory symlinks escaping `root_dir`, missing/non-directory `root_dir`, missing target file, and directory target path (verifying `ValueError`).
- [x] 3.4 Add `max_bytes` parameter and pre-parse size ceiling tests in `tests/test_artifact_loader.py` covering oversized files rejected with `ValueError` (not `ValidationError`) before parsing, and invalid `max_bytes` (`0`, `-1`, `1_048_577`, `True`, `False`) rejected before filesystem access.
- [x] 3.5 Add a static/AST governance test in `tests/test_artifact_loader.py` verifying `src/artifact_loader/loader.py` does not import or call `json.loads` and calls `model_validate_json`.

## Phase 4: Verification & Sign-Off

- [x] 4.1 Run `pytest` across `tests/test_artifact_loader.py` and confirm all unit tests pass cleanly.
- [x] 4.2 Review `src/artifact_loader/` for full Python 3.14 type annotations, exact spec API signatures, absence of `json.loads`, and toggle all completed items in `tasks.md` from `- [ ]` to `- [x]`.
