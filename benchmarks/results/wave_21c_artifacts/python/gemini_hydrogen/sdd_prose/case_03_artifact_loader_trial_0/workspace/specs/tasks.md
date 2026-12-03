# tasks.md
# Implementation Tasks: `artifact_loader`

## 1. Package Setup & Contracts (`src/artifact_loader/`)

- [x] 1.1 Create package layout `src/artifact_loader/__init__.py`, `src/artifact_loader/contracts.py`, `src/artifact_loader/loader.py`, and `tests/test_artifact_loader.py`.
- [x] 1.2 Implement `PluginManifest(BaseModel)` in `src/artifact_loader/contracts.py` with `ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)` (REQ-01).
- [x] 1.3 Define strictly typed fields and `Field` bounds on `PluginManifest`: `plugin_id` (`1..64`), `version_major` (`0..100`), `timeout_ms` (`1..60_000`), and `entrypoints` (`tuple[str, ...]`, `1..16` items, each `1..128` chars) (REQ-02).
- [x] 1.4 Re-export `PluginManifest` and `load_plugin_manifest` in `src/artifact_loader/__init__.py` with `__all__`.

## 2. Secure Loader Implementation (`src/artifact_loader/loader.py`)

- [x] 2.1 Define `DEFAULT_MAX_BYTES = 65_536`, `MIN_MAX_BYTES = 1`, `MAX_ALLOWED_BYTES = 1_048_576`, and `load_plugin_manifest(root_dir: Path, relative_path: str, *, max_bytes: int = DEFAULT_MAX_BYTES) -> PluginManifest`.
- [x] 2.2 Validate `max_bytes` is a strict `int` (rejecting `bool` and non-`int`) within `1..1_048_576`, raising a descriptive `ValueError` otherwise (REQ-06).
- [x] 2.3 Validate `root_dir` is a `Path` resolving (`resolve(strict=True)`) to an existing directory, raising a descriptive `ValueError` on missing or non-directory roots (REQ-03).
- [x] 2.4 Validate `relative_path` (non-empty `str`, no null bytes, not absolute), resolve `canonical_root / relative_path` with `resolve(strict=True)` catching `OSError`/`RuntimeError`, and verify `is_relative_to(canonical_root)` and `canonical_target != canonical_root` to block `../` and symlink escapes (REQ-04).
- [x] 2.5 Verify `canonical_target.is_file()` to reject directories and non-regular files with `ValueError` (REQ-05).
- [x] 2.6 Read at most `max_bytes + 1` bytes in binary mode and raise a descriptive `ValueError` if `len(raw_bytes) > max_bytes` prior to JSON parsing (REQ-07).
- [x] 2.7 Validate `raw_bytes` directly via `PluginManifest.model_validate_json(raw_bytes)` without calling `json.loads` (REQ-08).

## 3. Unit Tests & Verification (`tests/test_artifact_loader.py`)

- [x] 3.1 Add happy-path tests verifying valid manifests inside `root_dir` and nested subdirectories return `PluginManifest` with `entrypoints` as `tuple[str, ...]`.
- [x] 3.2 Add schema strictness tests (REQ-01) verifying rejection of extra keys, `bool`/`str`/`float` coercion on `int` fields, and `NaN`/`Infinity`/`-Infinity`.
- [x] 3.3 Add boundary tests (REQ-02) for `plugin_id` (`0`, `1`, `64`, `65`), `version_major` (`-1`, `0`, `100`, `101`), `timeout_ms` (`0`, `1`, `60_000`, `60_001`), and `entrypoints` (`0`, `1`, `16`, `17` items; item lengths `0`, `1`, `128`, `129`).
- [x] 3.4 Add root and regular-file tests (REQ-03, REQ-05) for missing `root_dir`, file `root_dir`, missing target file, and directory target.
- [x] 3.5 Add path containment tests (REQ-04) for empty `relative_path`, null bytes, outside absolute paths, `../` traversal, escaping symlinks (rejected), and in-root symlinks (accepted).
- [x] 3.6 Add `max_bytes` and bounded-read tests (REQ-06, REQ-07) for `bool`/out-of-range `max_bytes`, exact `max_bytes` payload success, and `max_bytes + 1` payload rejection before JSON parsing.
- [x] 3.7 Add malformed JSON and invalid UTF-8 byte sequence tests (REQ-08) verifying `ValidationError` (`ValueError`) is raised.
- [x] 3.8 Run `pytest` on `tests/test_artifact_loader.py` and confirm all tests pass.
