# Implementation Tasks: `artifact_loader`

## 1. Package Layout & Schema Contracts

- [x] 1.1 Create `src/artifact_loader/contracts.py` defining `PluginManifest(BaseModel)` with `ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)` and exact typed fields (`plugin_id`, `version_major`, `timeout_ms`, `entrypoints`) satisfying REQ-001 through REQ-007.
- [x] 1.2 Create `src/artifact_loader/__init__.py` re-exporting `PluginManifest` and `load_plugin_manifest` in `__all__`.

## 2. Root-Confined Bounded Loader (`src/artifact_loader/loader.py`)

- [x] 2.1 Define `DEFAULT_MAX_BYTES = 65_536`, `MIN_MAX_BYTES = 1`, and `MAX_ALLOWED_BYTES = 1_048_576`, and implement `_validate_max_bytes(max_bytes: int) -> int` rejecting `bool`, non-`int`, and out-of-range values (`< 1` or `> 1_048_576`) with a descriptive `ValueError` (REQ-008).
- [x] 2.2 Implement `_resolve_root_dir(root_dir: Path) -> Path` validating that `root_dir` is a `Path`, strictly resolving it via `resolve(strict=True)` while converting `OSError`/`RuntimeError` to `ValueError`, and asserting it is an existing directory (REQ-009).
- [x] 2.3 Implement `_resolve_confined_file(canonical_root: Path, relative_path: str) -> Path` validating non-empty `str` without NUL bytes (`\x00`), canonicalizing candidate paths and enforcing `is_relative_to(canonical_root)` to block `../` traversal, outside absolute paths, and escaping symlinks while allowing internal symlinks, and verifying target existence and regular-file status (REQ-010, REQ-011, REQ-012).
- [x] 2.4 Implement `_read_bounded_bytes(file_path: Path, max_bytes: int) -> bytes` opening in binary mode, verifying `stat.S_ISREG(os.fstat(fh.fileno()).st_mode)`, reading at most `max_bytes + 1` bytes, and raising a descriptive `ValueError` if `len(payload) > max_bytes` (REQ-013).
- [x] 2.5 Implement `load_plugin_manifest(root_dir: Path, relative_path: str, *, max_bytes: int = 65_536) -> PluginManifest` composing the helpers and validating raw bytes directly via `PluginManifest.model_validate_json(raw_bytes)` without importing `json` or calling `json.loads`, propagating `pydantic.ValidationError` (REQ-014, REQ-015).

## 3. Unit Testing (`tests/test_artifact_loader.py`)

- [x] 3.1 Add happy-path unit tests verifying loading a valid manifest from a nested subdirectory and checking all parsed fields including `entrypoints` as a `tuple[str, ...]`.
- [x] 3.2 Add strict schema validation tests covering unknown/extra keys, `bool`/`float`/`str` coercion rejection for `version_major` and `timeout_ms`, `NaN`/`Infinity`/`-Infinity` rejection, and inclusive/exclusive boundary values for `plugin_id` (`0, 1, 64, 65`), `version_major` (`-1, 0, 100, 101`), `timeout_ms` (`0, 1, 60_000, 60_001`), `entrypoints` count (`0, 1, 16, 17`), and entrypoint item lengths (`0, 1, 128, 129`) (REQ-001..007).
- [x] 3.3 Add path containment and symlink tests covering missing/non-directory `root_dir`, empty and NUL-byte `relative_path`, `../` traversal escape, outside absolute path, symlink escaping `root_dir`, internal symlink staying within `root_dir`, missing target file, and directory target (REQ-009..012).
- [x] 3.4 Add bounded read and direct JSON validation tests covering invalid `max_bytes` (`0`, `-1`, `1_048_577`, `True`, `False`, `10.5`), exact `max_bytes` file size success, `max_bytes + 1` rejection before `PluginManifest.model_validate_json` is invoked, verifying `json.loads` is never called, and verifying malformed JSON raises `pydantic.ValidationError` (REQ-008, REQ-013..015).

## 4. Verification & Final Audit

- [x] 4.1 Run `pytest` on `tests/test_artifact_loader.py` and confirm all unit tests pass.
- [x] 4.2 Verify adherence to `spec.md`, `design.md`, and Project Engineering Constitution (exact public signatures, Python 3.14 type annotations, no `json.loads`, no swallowed exceptions), and check off all tasks in `tasks.md`.
