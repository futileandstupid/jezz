# Specification: `artifact_loader`

## 1. Overview

The `artifact_loader` package provides secure, bounded, and strictly typed loading of JSON plugin manifest files from a trusted root directory. Targeting Python 3.14 and Pydantic v2, it enforces strict filesystem containment (blocking `../` traversal, absolute paths, and symlink escapes), enforces a bounded byte-read ceiling prior to deserialization, and validates raw JSON bytes directly through `PluginManifest.model_validate_json` without using `json.loads`.

## 2. Package Layout & Public API Signatures

All exact package paths, module names, class names, field names, and function signatures MUST be preserved:

- `src/artifact_loader/contracts.py`
- `src/artifact_loader/loader.py`
- `tests/test_artifact_loader.py`

### 2.1 `src/artifact_loader/contracts.py`

```python
from typing import Annotated
from pydantic import BaseModel, ConfigDict, Field

class PluginManifest(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        allow_inf_nan=False,
    )

    plugin_id: str = Field(min_length=1, max_length=64)
    version_major: int = Field(ge=0, le=100)
    timeout_ms: int = Field(ge=1, le=60_000)
    entrypoints: tuple[Annotated[str, Field(min_length=1, max_length=128)], ...] = Field(
        min_length=1,
        max_length=16,
    )
```

### 2.2 `src/artifact_loader/loader.py`

```python
from pathlib import Path
from artifact_loader.contracts import PluginManifest

def load_plugin_manifest(
    root_dir: Path,
    relative_path: str,
    *,
    max_bytes: int = 65_536,
) -> PluginManifest: ...
```

## 3. Persona User Stories

- **US-1 (Plugin Platform Engineer):** As a plugin platform engineer, I want a strictly validated `PluginManifest` data model that rejects unknown fields, type coercions (such as booleans or numeric strings), and non-finite numbers, so that malformed or ambiguous plugin configurations fail fast with clear validation errors.
- **US-2 (Security Engineer):** As a security engineer, I want `load_plugin_manifest` to canonicalize paths and confine all file access strictly within `root_dir`, rejecting `../` escapes, outside absolute paths, and symlinks pointing outside `root_dir`, so that untrusted manifest paths cannot read arbitrary host files.
- **US-3 (Runtime Reliability Engineer):** As a runtime reliability engineer, I want `load_plugin_manifest` to enforce a bounded `max_bytes` read ceiling (`1..1_048_576`, default `65_536`) before parsing and validate directly via `PluginManifest.model_validate_json` without `json.loads`, so that oversized or malicious payloads cannot exhaust memory or bypass Pydantic's strict JSON parser.
- **US-4 (QA & Verification Engineer):** As a QA engineer, I want comprehensive `pytest` unit tests in `tests/test_artifact_loader.py` covering valid loads, boundary values, strict schema rejections, path escape attempts, and byte-limit enforcement, so that security and correctness invariants remain verified across changes.

## 4. EARS Functional & Security Requirements

### 4.1 Schema Contract (`PluginManifest`)

- **REQ-001:** THE SYSTEM SHALL define `PluginManifest` as a `pydantic.BaseModel` subclass in `src/artifact_loader/contracts.py` configured with `extra="forbid"`, `strict=True`, and `allow_inf_nan=False`.
- **REQ-002:** WHEN `plugin_id` is validated, THE SYSTEM SHALL require a `str` with length between `1` and `64` characters inclusive.
- **REQ-003:** WHEN `version_major` is validated, THE SYSTEM SHALL require an `int` (excluding `bool` and numeric `str`) between `0` and `100` inclusive.
- **REQ-004:** WHEN `timeout_ms` is validated, THE SYSTEM SHALL require an `int` (excluding `bool` and numeric `str`) between `1` and `60_000` inclusive.
- **REQ-005:** WHEN `entrypoints` is validated, THE SYSTEM SHALL require a `tuple[str, ...]` (or JSON array deserialized into `tuple[str, ...]`) containing between `1` and `16` items inclusive, where each item is a non-empty `str` with length between `1` and `128` characters inclusive.
- **REQ-006:** WHEN any unexpected/extra key is present in the manifest payload, THE SYSTEM SHALL reject the input with `pydantic.ValidationError`.
- **REQ-007:** WHEN a boolean, numeric string, float, or non-finite literal (`NaN`, `Infinity`, `-Infinity`) is supplied for an integer or string field, THE SYSTEM SHALL reject the input with `pydantic.ValidationError`.

### 4.2 Filesystem Containment & Path Canonicalization (`load_plugin_manifest`)

- **REQ-008:** WHEN `load_plugin_manifest` is called with `max_bytes` outside `1..1_048_576` inclusive or with a non-integer value (including `bool`), THE SYSTEM SHALL raise `ValueError` before accessing the filesystem.
- **REQ-009:** WHEN `root_dir` does not exist or is not a directory, THE SYSTEM SHALL raise `ValueError`.
- **REQ-010:** WHEN `relative_path` is empty, whitespace-only, contains null bytes, or is an absolute path (including paths pointing outside `root_dir`), THE SYSTEM SHALL raise `ValueError`.
- **REQ-011:** WHEN `relative_path` contains parent-directory traversal (`..` path segments) or resolves to a canonical path outside canonicalized `root_dir`, THE SYSTEM SHALL raise `ValueError`.
- **REQ-012:** WHEN `relative_path` traverses or points to a symbolic link whose canonical target lies outside canonicalized `root_dir`, THE SYSTEM SHALL raise `ValueError`.
- **REQ-013:** WHEN the resolved target path inside `root_dir` does not exist or is not a regular file (e.g., a directory), THE SYSTEM SHALL raise `ValueError` (or `FileNotFoundError` for missing files if not an escape; escaping broken symlinks MUST raise `ValueError`).

### 4.3 Bounded Read Ceiling & Direct Pydantic JSON Validation

- **REQ-014:** WHEN reading the target manifest file, THE SYSTEM SHALL enforce the `max_bytes` ceiling prior to parsing by reading at most `max_bytes + 1` bytes from the file handle (and/or checking file size) and raising `ValueError` if the payload exceeds `max_bytes`.
- **REQ-015:** WHEN parsing the bounded manifest bytes, THE SYSTEM SHALL call `PluginManifest.model_validate_json(...)` directly and SHALL NOT call `json.loads`.
- **REQ-016:** WHEN the manifest JSON is malformed or fails `PluginManifest` validation, THE SYSTEM SHALL propagate `pydantic.ValidationError` without silently swallowing exceptions.

### 4.4 Verification

- **REQ-017:** THE SYSTEM SHALL include `pytest` unit tests in `tests/test_artifact_loader.py` covering valid loading, boundary values, strict validation failures, path traversal/absolute/symlink escapes, `max_bytes` bounds and read-ceiling enforcement, and direct `model_validate_json` usage without `json.loads`.

## 5. Acceptance Scenarios

#### Scenario: Load a valid plugin manifest within `root_dir`
- **GIVEN** a trusted `root_dir` containing `plugins/sample/manifest.json` with valid JSON `{"plugin_id": "acme-sync", "version_major": 2, "timeout_ms": 5000, "entrypoints": ["acme.sync:run"]}`
- **WHEN** `load_plugin_manifest(root_dir, "plugins/sample/manifest.json")` is called
- **THEN** it returns a `PluginManifest` instance with `plugin_id == "acme-sync"`, `version_major == 2`, `timeout_ms == 5000`, and `entrypoints == ("acme.sync:run",)`.

#### Scenario: Accept boundary values for all manifest fields
- **GIVEN** manifests at the exact minimum and maximum bounds (`plugin_id` length 1 and 64, `version_major` 0 and 100, `timeout_ms` 1 and 60_000, `entrypoints` count 1 and 16 with item lengths 1 and 128)
- **WHEN** `load_plugin_manifest` validates each manifest
- **THEN** each call succeeds and returns the expected `PluginManifest`.

#### Scenario: Reject extra keys in manifest JSON
- **GIVEN** a manifest file containing an unexpected key such as `"unknown_field": 1`
- **WHEN** `load_plugin_manifest` is called
- **THEN** it raises `pydantic.ValidationError` indicating extra inputs are forbidden.

#### Scenario: Reject boolean and string coercion on integer fields
- **GIVEN** a manifest file with `"version_major": true` or `"timeout_ms": "5000"` or `"version_major": 1.0`
- **WHEN** `load_plugin_manifest` is called
- **THEN** it raises `pydantic.ValidationError` without coercing booleans, strings, or floats to `int`.

#### Scenario: Reject `NaN` and `Infinity` values
- **GIVEN** a manifest payload containing `NaN`, `Infinity`, or `-Infinity`
- **WHEN** `PluginManifest.model_validate_json` or `load_plugin_manifest` is called
- **THEN** it raises `pydantic.ValidationError`.

#### Scenario: Reject out-of-range field values and invalid `entrypoints`
- **GIVEN** manifests with empty `plugin_id`, `plugin_id` of length 65, `version_major` of `-1` or `101`, `timeout_ms` of `0` or `60_001`, empty `entrypoints`, 17 `entrypoints`, an empty entrypoint string `""`, or an entrypoint string of length 129
- **WHEN** `load_plugin_manifest` is called
- **THEN** each case raises `pydantic.ValidationError`.

#### Scenario: Reject `../` path traversal escapes
- **GIVEN** a valid manifest file located outside `root_dir` (e.g., `root_dir.parent / "secret.json"`)
- **WHEN** `load_plugin_manifest(root_dir, "../secret.json")` or `load_plugin_manifest(root_dir, "subdir/../../secret.json")` is called
- **THEN** it raises `ValueError` and does not read the outside file.

#### Scenario: Reject outside absolute paths
- **GIVEN** an absolute path such as `"/etc/passwd"` or `str(outside_file.resolve())`
- **WHEN** `load_plugin_manifest(root_dir, absolute_path)` is called
- **THEN** it raises `ValueError`.

#### Scenario: Reject symlinks escaping `root_dir`
- **GIVEN** a symlink inside `root_dir` (either a file symlink or an intermediate directory symlink) pointing to a target outside `root_dir`
- **WHEN** `load_plugin_manifest(root_dir, symlink_relative_path)` is called
- **THEN** canonicalization detects the escape and raises `ValueError`.

#### Scenario: Allow symlinks resolving strictly inside `root_dir`
- **GIVEN** a symlink inside `root_dir` whose canonical target is a valid manifest file also inside `root_dir`
- **WHEN** `load_plugin_manifest(root_dir, symlink_relative_path)` is called
- **THEN** it succeeds and returns the validated `PluginManifest`.

#### Scenario: Enforce `max_bytes` parameter bounds
- **GIVEN** `max_bytes` set to `0`, `-1`, `1_048_577`, or `True` (a `bool`)
- **WHEN** `load_plugin_manifest(root_dir, "manifest.json", max_bytes=max_bytes)` is called
- **THEN** it raises `ValueError`.

#### Scenario: Enforce `max_bytes` read ceiling before parsing
- **GIVEN** a manifest file whose byte length is `max_bytes + 1` (e.g., 129 bytes when `max_bytes=128`, or 65_537 bytes with default `max_bytes=65_536`)
- **WHEN** `load_plugin_manifest(root_dir, "large.json", max_bytes=128)` is called
- **THEN** it raises `ValueError` before invoking `PluginManifest.model_validate_json`.

#### Scenario: Validate directly via `PluginManifest.model_validate_json` without `json.loads`
- **GIVEN** a valid manifest file inside `root_dir` and a test spy/patch ensuring `json.loads` raises an error if called
- **WHEN** `load_plugin_manifest(root_dir, "manifest.json")` is called
- **THEN** `json.loads` is never invoked and `PluginManifest.model_validate_json` produces the validated `PluginManifest`.
