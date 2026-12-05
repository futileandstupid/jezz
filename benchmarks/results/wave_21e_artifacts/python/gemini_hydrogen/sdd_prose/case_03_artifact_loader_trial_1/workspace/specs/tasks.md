# Tasks: artifact_loader

## 1. Package Setup

- [x] 1.1 Create `src/artifact_loader/__init__.py` as the package marker and export `PluginManifest` and `load_plugin_manifest`.

## 2. Contracts Layer (`src/artifact_loader/contracts.py`)

- [x] 2.1 Define `EntrypointStr = Annotated[str, Field(min_length=1, max_length=128)]` and `PluginManifest(BaseModel)` targeting Python 3.14 with `ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)` (REQ-01, REQ-02).
- [x] 2.2 Configure field constraints on `PluginManifest`: `plugin_id: str` (`min_length=1, max_length=64`), `version_major: int` (`ge=0, le=100`), `timeout_ms: int` (`ge=1, le=60_000`), and `entrypoints: tuple[EntrypointStr, ...]` (`min_length=1, max_length=16`) (REQ-03, REQ-04, REQ-05, REQ-06).

## 3. Loader Layer (`src/artifact_loader/loader.py`)

- [x] 3.1 Define `_MIN_MAX_BYTES = 1`, `_MAX_MAX_BYTES = 1_048_576`, `_DEFAULT_MAX_BYTES = 65_536`, and the `load_plugin_manifest(root_dir: Path, relative_path: str, *, max_bytes: int = _DEFAULT_MAX_BYTES) -> PluginManifest` function signature.
- [x] 3.2 Implement `max_bytes` validation rejecting `bool`, non-`int`, and out-of-range values outside `1..1_048_576` inclusive with `ValueError` before any filesystem access (REQ-07).
- [x] 3.3 Implement `root_dir` validation checking `isinstance(root_dir, Path)`, canonicalizing via `root_dir.resolve(strict=True)` (wrapping `OSError` in `ValueError`), and verifying `resolved_root.is_dir()` (REQ-08).
- [x] 3.4 Implement `relative_path` syntax validation rejecting non-`str`, empty strings, null bytes (`"\x00"`), and absolute paths (`Path(relative_path).is_absolute()`) with `ValueError` (REQ-09).
- [x] 3.5 Implement target canonicalization (`(resolved_root / rel_path).resolve(strict=True)` catching `OSError`) and containment checks (`resolved_target.is_relative_to(resolved_root)`, `resolved_target != resolved_root`, and `resolved_target.is_file()`) to block `../` traversals, symlink escapes, missing targets, and non-regular files (REQ-09, REQ-10, REQ-11).
- [x] 3.6 Implement bounded binary reading via `resolved_target.open("rb")` and `fh.read(max_bytes + 1)`, raising `ValueError` if `len(payload) > max_bytes` without calling JSON parsing (REQ-12).
- [x] 3.7 Validate `payload` directly with `PluginManifest.model_validate_json(payload)` without invoking `json.loads`, allowing `pydantic.ValidationError` to propagate unwrapped (REQ-13, REQ-14).

## 4. Unit Testing (`tests/test_artifact_loader.py`)

- [x] 4.1 Write `pytest` happy-path tests using `tmp_path` verifying nested manifest loading, exact field values, `entrypoints` returned as `tuple[str, ...]`, and symlinks whose targets remain inside `root_dir`.
- [x] 4.2 Write `pytest` strict schema tests verifying `ValidationError` for extra keys, `bool` and `str` coercion attempts on `int` fields, `NaN`/`Infinity`/`-Infinity`, invalid JSON/UTF-8, and boundary violations on `plugin_id` (`0`, `1`, `64`, `65`), `version_major` (`-1`, `0`, `100`, `101`), `timeout_ms` (`0`, `1`, `60_000`, `60_001`), and `entrypoints` (`[]`, `1`, `16`, `17`, `[""]`, `128`-char, `129`-char).
- [x] 4.3 Write `pytest` path containment tests verifying `ValueError` for `../` and `sub/../../` traversals, absolute paths (outside and inside `root_dir`), symlinks escaping `root_dir`, empty or null-byte `relative_path`, missing or non-directory `root_dir`, and missing or directory targets.
- [x] 4.4 Write `pytest` bounded read and `max_bytes` parameter tests verifying exact `max_bytes` succeeds, `max_bytes + 1` raises `ValueError` prior to `PluginManifest.model_validate_json` (verified via `monkeypatch`), and invalid `max_bytes` (`0`, `-5`, `1_048_577`, `True`, `False`, `1.5`) raises `ValueError`.

## 5. Verification

- [x] 5.1 Execute `pytest tests/test_artifact_loader.py` and verify all test cases pass without skipped or relaxed assertions.
