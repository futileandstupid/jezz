# tasks.md
# Implementation Tasks: `artifact_loader` Plugin Manifest Loader

## 1. Schema & Package Contracts (`src/artifact_loader/contracts.py`)
- [x] 1.1 Initialize the `src/artifact_loader/` package (`__init__.py`) and create `src/artifact_loader/contracts.py` with `EntrypointStr = Annotated[str, Field(min_length=1, max_length=128)]` and `PluginManifest(BaseModel)` configured with `ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)`.
- [x] 1.2 Define `PluginManifest` fields with exact bounds and types: `plugin_id: Annotated[str, Field(min_length=1, max_length=64)]`, `version_major: Annotated[int, Field(ge=0, le=100)]`, `timeout_ms: Annotated[int, Field(ge=1, le=60_000)]`, and `entrypoints: Annotated[tuple[EntrypointStr, ...], Field(min_length=1, max_length=16)]`.

## 2. Root-Confined Bounded Loader (`src/artifact_loader/loader.py`)
- [x] 2.1 Create `src/artifact_loader/loader.py` defining `MAX_ALLOWED_BYTES: int = 1_048_576`, `DEFAULT_MAX_BYTES: int = 65_536`, and `load_plugin_manifest(root_dir: Path, relative_path: str, *, max_bytes: int = DEFAULT_MAX_BYTES) -> PluginManifest`.
- [x] 2.2 Implement `max_bytes` validation (rejecting `bool`, non-`int`, `< 1`, or `> MAX_ALLOWED_BYTES` with `ValueError`) and `root_dir` validation and canonicalization (`isinstance(root_dir, Path)`, `root_dir.resolve(strict=True)` wrapping `OSError` in `ValueError`, and `resolved_root.is_dir()`).
- [x] 2.3 Implement lexical `relative_path` checks (rejecting non-`str`, empty string, `\x00`, absolute/anchored paths, `..` parts, and empty parts such as `"."`) and canonicalized containment enforcement (`candidate.resolve(strict=False)` verifying `resolved_target != resolved_root and resolved_target.is_relative_to(resolved_root)`).
- [x] 2.4 Implement target file state checks (`exists()` and `is_file()` raising `ValueError`), bounded pre-parse binary read (`fh.read(max_bytes + 1)` raising `ValueError` if `len(raw_bytes) > max_bytes`), and direct validation returning `PluginManifest.model_validate_json(raw_bytes)` without calling `json.loads`.

## 3. Unit Tests & Verification (`tests/test_artifact_loader.py`)
- [x] 3.1 Add `pytest` tests for `PluginManifest` covering valid payloads, exact min/max boundaries for all fields (`plugin_id` 1/64, `version_major` 0/100, `timeout_ms` 1/60_000, `entrypoints` 1/16 items and 1/128 char lengths), extra keys, type coercion (`bool`, `str`, `float`), and `NaN`/`Infinity` rejection.
- [x] 3.2 Add `pytest` tests for `load_plugin_manifest` covering valid nested relative loads, `max_bytes` validation (`0`, `-1`, `1_048_577`, `True`, `1`, `1_048_576`), and missing or non-regular file targets (e.g., directories).
- [x] 3.3 Add `pytest` tests for path containment (empty string, `"."`, `"../secret.json"`, `"a/../../secret.json"`, outside absolute paths, existing and dangling symlinks escaping `root_dir`), bounded pre-parse reads (`max_bytes` succeeding vs `max_bytes + 1` raising `ValueError` without invoking `PluginManifest.model_validate_json`), and verifying `json.loads` is never called.
- [x] 3.4 Run `pytest` on `tests/test_artifact_loader.py` and confirm all test cases pass.
