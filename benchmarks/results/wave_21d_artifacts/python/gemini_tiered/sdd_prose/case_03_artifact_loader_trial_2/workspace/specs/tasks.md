# Tasks: `artifact_loader`

## Phase 1: Package Scaffolding & Strict Schema Contracts

- [x] 1.1 Create `src/artifact_loader/contracts.py` defining `EntrypointStr` (`Annotated[str, StringConstraints(min_length=1, max_length=128)]`) and `PluginManifest(BaseModel)` with `ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)` and exact field constraints (`plugin_id` 1..64, `version_major` 0..100, `timeout_ms` 1..60_000, `entrypoints` 1..16 items) (REQ-01..REQ-08).
- [x] 1.2 Create `src/artifact_loader/__init__.py` re-exporting `PluginManifest` and `load_plugin_manifest` in `__all__`.

## Phase 2: Confined, Bounded Filesystem Loader

- [x] 2.1 Implement byte-ceiling constants (`MIN_MAX_BYTES = 1`, `DEFAULT_MAX_BYTES = 65_536`, `MAX_MAX_BYTES = 1_048_576`) and `_validate_max_bytes(max_bytes: int) -> None` in `src/artifact_loader/loader.py`, rejecting `bool`, non-`int`, and values outside `1..1_048_576` with `ValueError` prior to filesystem access (REQ-09).
- [x] 2.2 Implement `_resolve_root_dir(root_dir: Path) -> Path` in `src/artifact_loader/loader.py` to verify `isinstance(root_dir, Path)`, resolve strictly, and confirm `is_dir()`, raising `ValueError` on any violation (REQ-10).
- [x] 2.3 Implement `_resolve_confined_target(resolved_root: Path, relative_path: str) -> Path` in `src/artifact_loader/loader.py` to reject non-`str`, empty strings, null bytes (`\x00`), absolute paths, `../` traversals, sibling-prefix escapes, and symlink escapes via `resolve(strict=False)` + `is_relative_to(resolved_root)`, raising `FileNotFoundError` for missing confined targets and `ValueError` for escapes or non-regular files (REQ-11..REQ-14).
- [x] 2.4 Implement `_read_bounded_bytes(target_path: Path, max_bytes: int) -> bytes` and `load_plugin_manifest(root_dir: Path, relative_path: str, *, max_bytes: int = DEFAULT_MAX_BYTES) -> PluginManifest` in `src/artifact_loader/loader.py`, reading at most `max_bytes + 1` bytes, raising `ValueError` if `len(raw) > max_bytes`, and validating directly via `PluginManifest.model_validate_json(raw)` without importing or calling `json.loads` (REQ-15..REQ-17).

## Phase 3: Unit Testing (`tests/test_artifact_loader.py`)

- [x] 3.1 Write `pytest` tests in `tests/test_artifact_loader.py` covering nominal manifest loading via `load_plugin_manifest` and exact minimum/maximum boundary values for all `PluginManifest` fields (REQ-01, REQ-05..REQ-08).
- [x] 3.2 Write `pytest` tests verifying `pydantic.ValidationError` on extra keys, strict-mode type rejections (`bool`/`str`/`float` for integer fields, non-`str` for string fields), `NaN`/`Infinity`/`-Infinity` tokens, out-of-bounds values for every field and entrypoint element, and malformed JSON (REQ-02..REQ-08, REQ-17).
- [x] 3.3 Write `pytest` tests verifying parameter and path containment: invalid `max_bytes` (`0`, `-1`, `1_048_577`, `True`, `False`, `1.5`, `"64"`), missing or non-directory `root_dir`, empty/null-byte/absolute `relative_path`, `../` and sibling-prefix escapes, symlink escaping `root_dir` (`ValueError`) vs. symlink resolving inside `root_dir` (allowed), missing confined file (`FileNotFoundError`), and directory target (`ValueError`) (REQ-09..REQ-14).
- [x] 3.4 Write `pytest` tests verifying exact `max_bytes` acceptance, `max_bytes + 1` rejection with `ValueError` before `PluginManifest.model_validate_json` is called (verified via monkeypatch/spy), and that `load_plugin_manifest` never invokes `json.loads` (REQ-15, REQ-16).

## Phase 4: Verification & Sign-Off

- [x] 4.1 Execute `pytest` on `tests/test_artifact_loader.py`, confirm all tests pass, and verify exact compliance with `spec.md`, `design.md`, and all Constitutional Articles.