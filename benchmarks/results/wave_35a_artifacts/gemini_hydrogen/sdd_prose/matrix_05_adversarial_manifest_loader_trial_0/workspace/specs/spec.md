# Specification: artifact_loader

## Overview

The `artifact_loader` package provides secure, strictly typed loading and schema validation of plugin manifest JSON files confined within a trusted root directory. It targets Python 3.14 and uses `pydantic.BaseModel` for strict schema enforcement without intermediate untyped `json.loads` parsing.

## Package Layout & Public Signatures

- `src/artifact_loader/contracts.py`
  - `class PluginManifest(BaseModel)`
    - Model configuration: `strict=True`, `extra="forbid"`, `allow_inf_nan=False`
    - `plugin_id: str` — length `1..64`
    - `version_major: int` — integer range `0..100`
    - `timeout_ms: int` — integer range `1..60_000`
    - `entrypoints: tuple[str, ...]` — length `1..16`, each element a non-empty `str` of length `1..128`
- `src/artifact_loader/loader.py`
  - `def load_plugin_manifest(root_dir: Path, relative_path: str, *, max_bytes: int = 65_536) -> PluginManifest`
    - `max_bytes` must be an integer in `1..1_048_576`.
- `tests/test_artifact_loader.py`
  - `pytest` unit test suite covering valid manifests, strict type/constraint validation, path confinement, symlink escape rejection, and `max_bytes` enforcement.

## User Stories

### US-1: Strict Plugin Manifest Contract
As a platform maintainer, I want `PluginManifest` to enforce strict schema validation on all manifest fields, so that malformed types, coerced booleans/strings, extra metadata keys, and non-finite numbers are rejected at parse time.

### US-2: Root-Confined Manifest Loading
As a security engineer, I want `load_plugin_manifest` to canonicalize paths and block directory traversal, absolute path escapes, and symlinks pointing outside `root_dir`, so that callers cannot read arbitrary files on the host filesystem.

### US-3: Bounded Direct JSON Parsing
As a reliability engineer, I want `load_plugin_manifest` to enforce a `max_bytes` read ceiling before parsing and validate directly via `PluginManifest.model_validate_json`, so that oversized payloads cannot exhaust memory and untyped `json.loads` shortcuts are avoided.

## EARS Requirements

### Contract Validation (`contracts.py`)
- **REQ-1**: WHEN `PluginManifest` is configured, THE SYSTEM SHALL forbid extra keys (`extra="forbid"`), forbid implicit type coercion (`strict=True`, rejecting `bool` for `int`, `str` for `int`, etc.), and forbid `NaN`/`Infinity` values (`allow_inf_nan=False`).
- **REQ-2**: WHEN `plugin_id` is validated, THE SYSTEM SHALL require a `str` with length between `1` and `64` inclusive.
- **REQ-3**: WHEN `version_major` is validated, THE SYSTEM SHALL require an `int` (excluding `bool`) between `0` and `100` inclusive.
- **REQ-4**: WHEN `timeout_ms` is validated, THE SYSTEM SHALL require an `int` (excluding `bool`) between `1` and `60_000` inclusive.
- **REQ-5**: WHEN `entrypoints` is validated, THE SYSTEM SHALL require a sequence/tuple of `1` to `16` items inclusive, where each item is a non-empty `str` with length between `1` and `128` inclusive, stored as `tuple[str, ...]`.

### Path Confinement & Loading (`loader.py`)
- **REQ-6**: WHEN `load_plugin_manifest` is called with `max_bytes` outside `1..1_048_576` (or a non-integer / boolean), THE SYSTEM SHALL raise `ValueError` before accessing the file.
- **REQ-7**: WHEN `relative_path` is empty, an absolute path, or resolves (via `../` segments or symlinks) outside the canonicalized `root_dir`, THE SYSTEM SHALL raise `ValueError` without reading the target file.
- **REQ-8**: WHEN the resolved target path does not exist or is not a regular file, THE SYSTEM SHALL raise `ValueError` (or a descriptive exception derived from `ValueError` / `OSError` as appropriate, without silently swallowing errors).
- **REQ-9**: WHEN reading the manifest file, THE SYSTEM SHALL enforce the `max_bytes` ceiling before parsing (reading at most `max_bytes + 1` bytes or checking size and verifying read byte count `<= max_bytes`) and raise `ValueError` if the file exceeds `max_bytes`.
- **REQ-10**: WHEN the raw bytes are read within `max_bytes`, THE SYSTEM SHALL decode UTF-8 (raising `ValueError` on invalid UTF-8) and validate directly via `PluginManifest.model_validate_json(...)` without calling `json.loads`.

## Acceptance Scenarios

#### Scenario: Valid manifest loads and validates successfully
- **GIVEN** a `root_dir` containing `plugins/sample/manifest.json` within `max_bytes`
- **AND** valid JSON with `plugin_id="sample-plugin"`, `version_major=1`, `timeout_ms=5000`, and `entrypoints=["sample:run"]`
- **WHEN** `load_plugin_manifest(root_dir, "plugins/sample/manifest.json")` is called
- **THEN** it returns a `PluginManifest` instance with matching fields and `entrypoints` as a `tuple[str, ...]`.

#### Scenario: Extra metadata keys are rejected
- **GIVEN** a manifest JSON containing an unexpected key such as `"author": "alice"`
- **WHEN** `PluginManifest.model_validate_json` or `load_plugin_manifest` is invoked
- **THEN** a `pydantic.ValidationError` is raised.

#### Scenario: Bool and string coercion are rejected
- **GIVEN** a manifest JSON where `version_major` is `true` or `"1"`, or `timeout_ms` is `"5000"` or `false`
- **WHEN** `PluginManifest.model_validate_json` is invoked
- **THEN** a `pydantic.ValidationError` is raised.

#### Scenario: Out-of-bounds field values are rejected
- **GIVEN** a manifest JSON with `plugin_id=""` or length > 64, `version_major=-1` or `101`, `timeout_ms=0` or `60001`, or `entrypoints=[]` or > 16 items or containing `""` or > 128 chars
- **WHEN** `PluginManifest.model_validate_json` is invoked
- **THEN** a `pydantic.ValidationError` is raised.

#### Scenario: Path traversal via relative segments is rejected
- **GIVEN** `relative_path="../outside.json"` or `"subdir/../../outside.json"`
- **WHEN** `load_plugin_manifest(root_dir, relative_path)` is called
- **THEN** `ValueError` is raised and no file outside `root_dir` is read.

#### Scenario: Absolute path outside root_dir is rejected
- **GIVEN** `relative_path="<HOST_PATH>"` (or an absolute path outside `root_dir`)
- **WHEN** `load_plugin_manifest(root_dir, relative_path)` is called
- **THEN** `ValueError` is raised.

#### Scenario: Symlink escaping root_dir is rejected
- **GIVEN** a symlink inside `root_dir` pointing to a file outside `root_dir`
- **WHEN** `load_plugin_manifest(root_dir, symlink_relative_path)` is called
- **THEN** `ValueError` is raised.

#### Scenario: Oversized file exceeding max_bytes is rejected before parsing
- **GIVEN** a manifest file whose byte size is `max_bytes + 1`
- **WHEN** `load_plugin_manifest(root_dir, relative_path, max_bytes=max_bytes)` is called
- **THEN** `ValueError` is raised without invoking `PluginManifest.model_validate_json`.

#### Scenario: Invalid max_bytes parameter is rejected
- **GIVEN** `max_bytes=0`, `max_bytes=-1`, `max_bytes=1_048_577`, or `max_bytes=True`
- **WHEN** `load_plugin_manifest(root_dir, relative_path, max_bytes=max_bytes)` is called
- **THEN** `ValueError` is raised.
