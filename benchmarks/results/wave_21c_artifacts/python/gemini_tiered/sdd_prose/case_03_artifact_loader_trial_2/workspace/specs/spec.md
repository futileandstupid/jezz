# Specification: `artifact_loader` Plugin Manifest Loader

## 1. Overview

The `artifact_loader` package provides a secure, strictly validated loader for plugin manifest JSON artifacts. It confines all filesystem reads strictly within a trusted root directory, enforces a bounded byte-read ceiling prior to parsing, and validates JSON payloads directly into a strict Pydantic v2 model targeting Python 3.14.

## 2. Package Layout & Public Contracts

### Package & File Paths
- `src/artifact_loader/contracts.py`
- `src/artifact_loader/loader.py`
- `tests/test_artifact_loader.py`

### Exact Public Signatures

#### `src/artifact_loader/contracts.py`
```python
from typing import Annotated
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

class PluginManifest(BaseModel):
    model_config = ConfigDict(
        strict=True,
        extra="forbid",
        allow_inf_nan=False,
    )

    plugin_id: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    version_major: Annotated[int, Field(ge=0, le=100)]
    timeout_ms: Annotated[int, Field(ge=1, le=60_000)]
    entrypoints: Annotated[
        tuple[Annotated[str, StringConstraints(min_length=1, max_length=128)], ...],
        Field(min_length=1, max_length=16),
    ]
```

#### `src/artifact_loader/loader.py`
```python
from pathlib import Path
from artifact_loader.contracts import PluginManifest

def load_plugin_manifest(
    root_dir: Path,
    relative_path: str,
    *,
    max_bytes: int = 65_536,
) -> PluginManifest:
    ...
```

## 3. User Stories

### US-1: Strict Plugin Manifest Schema Validation
As a platform engineer, I want plugin manifests validated against a strict `PluginManifest` Pydantic model, so that unexpected fields, implicit type coercions (such as booleans or numeric strings), non-finite numbers, and out-of-range values are deterministically rejected.

### US-2: Root-Confined Filesystem Loading
As a security engineer, I want `load_plugin_manifest` to canonicalize target paths and reject directory traversal (`../`), outside absolute paths, and symlinks pointing outside `root_dir`, so that untrusted manifest paths cannot read arbitrary files from the host filesystem.

### US-3: Bounded Memory & Direct JSON Validation
As a reliability engineer, I want `load_plugin_manifest` to enforce a bounded `max_bytes` read ceiling (`1..1_048_576`, default `65_536`) before parsing and to validate bytes directly via `PluginManifest.model_validate_json` without calling `json.loads`, so that oversized artifacts cannot exhaust memory and parsing stays single-pass and strict.

## 4. EARS Requirements

### Schema & Data Modeling (`contracts.py`)
- **REQ-001**: WHEN `PluginManifest` is defined, THE SYSTEM SHALL inherit from `pydantic.BaseModel` with `ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)`.
- **REQ-002**: WHEN `plugin_id` is validated, THE SYSTEM SHALL require a `str` with length between `1` and `64` inclusive.
- **REQ-003**: WHEN `version_major` is validated, THE SYSTEM SHALL require an `int` (rejecting `bool`, `float`, and `str`) in the inclusive range `0..100`.
- **REQ-004**: WHEN `timeout_ms` is validated, THE SYSTEM SHALL require an `int` (rejecting `bool`, `float`, and `str`) in the inclusive range `1..60_000`.
- **REQ-005**: WHEN `entrypoints` is validated, THE SYSTEM SHALL require a `tuple[str, ...]` (accepting JSON arrays via `model_validate_json`) containing between `1` and `16` items inclusive, where each item is a non-empty `str` with length between `1` and `128` inclusive.
- **REQ-006**: WHEN a manifest payload contains any unrecognized key, THE SYSTEM SHALL reject the payload with a Pydantic `ValidationError`.
- **REQ-007**: WHEN a manifest payload supplies `bool` or `str` where `int` is expected, or non-finite numeric tokens (`NaN`, `Infinity`, `-Infinity`), THE SYSTEM SHALL reject the payload with a Pydantic `ValidationError`.

### Argument Validation & Path Containment (`loader.py`)
- **REQ-008**: WHEN `load_plugin_manifest` is called with `max_bytes` outside `1..1_048_576` or with a `bool` or non-`int` value, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-009**: WHEN `load_plugin_manifest` is called with a `root_dir` that does not exist or is not a directory, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-010**: WHEN `load_plugin_manifest` is called with an empty `relative_path`, a `relative_path` containing NUL bytes, an absolute path escaping `root_dir` (or any absolute `relative_path` outside `root_dir`), or a path using `../` segments to escape `root_dir`, THE SYSTEM SHALL canonicalize paths and raise a descriptive `ValueError`.
- **REQ-011**: WHEN `relative_path` resolves through one or more symlinks whose canonical target lies outside canonical `root_dir`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-012**: WHEN the canonical target path does not exist or is not a regular file (e.g., it is a directory), THE SYSTEM SHALL raise a descriptive `ValueError`.

### Bounded Reading & Direct Validation (`loader.py`)
- **REQ-013**: WHEN reading the target manifest file, THE SYSTEM SHALL enforce the `max_bytes` ceiling before parsing by reading at most `max_bytes + 1` bytes from the file stream; IF more than `max_bytes` bytes are present, THEN THE SYSTEM SHALL raise a descriptive `ValueError` without loading the remainder of the file or invoking JSON validation.
- **REQ-014**: WHEN validating the read file bytes, THE SYSTEM SHALL invoke `PluginManifest.model_validate_json(...)` directly and SHALL NOT call `json.loads`.
- **REQ-015**: WHEN `PluginManifest.model_validate_json(...)` encounters malformed JSON or schema violations, THE SYSTEM SHALL propagate the `pydantic.ValidationError` (which inherits from `ValueError`) without swallowing exceptions.

## 5. Acceptance Scenarios

#### Scenario: Load valid plugin manifest inside root directory
- **GIVEN** a `root_dir` containing `plugins/sample/manifest.json` with `{"plugin_id": "com.example.sync", "version_major": 2, "timeout_ms": 5000, "entrypoints": ["sync:run", "sync:health"]}`
- **WHEN** `load_plugin_manifest(root_dir, "plugins/sample/manifest.json")` is called
- **THEN** it returns a `PluginManifest` instance with `plugin_id == "com.example.sync"`, `version_major == 2`, `timeout_ms == 5000`, and `entrypoints == ("sync:run", "sync:health")`.

#### Scenario: Reject extra keys in manifest JSON
- **GIVEN** a manifest JSON containing an unexpected field `"unknown_flag": true`
- **WHEN** `load_plugin_manifest(root_dir, "manifest.json")` is called
- **THEN** a `pydantic.ValidationError` is raised rejecting the extra field.

#### Scenario: Reject bool and string coercion for integer fields
- **GIVEN** a manifest JSON with `"version_major": true` or `"timeout_ms": "1000"`
- **WHEN** `load_plugin_manifest(root_dir, "manifest.json")` is called
- **THEN** a `pydantic.ValidationError` is raised without coercing `bool` or `str` to `int`.

#### Scenario: Reject inf/nan numeric values
- **GIVEN** a manifest payload containing `NaN` or `Infinity` (either via `model_validate_json` or direct model validation)
- **WHEN** `PluginManifest` validates the input
- **THEN** a `pydantic.ValidationError` is raised.

#### Scenario: Reject field boundary violations
- **GIVEN** manifests violating bounds (`plugin_id` empty or length 65; `version_major` `-1` or `101`; `timeout_ms` `0` or `60_001`; `entrypoints` empty, 17 items, containing `""`, or containing a 129-character string)
- **WHEN** `PluginManifest.model_validate_json` is called
- **THEN** a `pydantic.ValidationError` is raised for each violation, while boundary values (`len(plugin_id) in {1, 64}`, `version_major in {0, 100}`, `timeout_ms in {1, 60_000}`, `len(entrypoints) in {1, 16}`, `len(entrypoint) in {1, 128}`) succeed.

#### Scenario: Reject `../` path traversal escape
- **GIVEN** a valid JSON file located at `root_dir.parent / "secret.json"`
- **WHEN** `load_plugin_manifest(root_dir, "../secret.json")` is called
- **THEN** a `ValueError` is raised and the outside file is not loaded.

#### Scenario: Reject outside absolute path
- **GIVEN** a valid JSON file located at an absolute path outside `root_dir`
- **WHEN** `load_plugin_manifest(root_dir, str(outside_file.resolve()))` is called
- **THEN** a `ValueError` is raised and the outside file is not loaded.

#### Scenario: Reject symlink escaping root directory
- **GIVEN** a symlink `root_dir / "escape.json"` pointing to a valid JSON file outside `root_dir`
- **WHEN** `load_plugin_manifest(root_dir, "escape.json")` is called
- **THEN** a `ValueError` is raised rejecting the symlink escape.

#### Scenario: Allow internal symlink staying within root directory
- **GIVEN** a symlink `root_dir / "current.json"` pointing to `root_dir / "v1/manifest.json"` inside `root_dir`
- **WHEN** `load_plugin_manifest(root_dir, "current.json")` is called
- **THEN** the canonical target resolves inside `root_dir` and the `PluginManifest` is returned.

#### Scenario: Enforce `max_bytes` parameter bounds
- **GIVEN** `max_bytes` set to `0`, `-1`, `1_048_577`, or `True`
- **WHEN** `load_plugin_manifest(root_dir, "manifest.json", max_bytes=max_bytes)` is called
- **THEN** a `ValueError` is raised before reading the file.

#### Scenario: Enforce `max_bytes` read ceiling before parsing
- **GIVEN** a file inside `root_dir` whose size is `max_bytes + 1` bytes (even if valid JSON or malformed JSON)
- **WHEN** `load_plugin_manifest(root_dir, "oversized.json", max_bytes=128)` is called
- **THEN** a `ValueError` is raised before `PluginManifest.model_validate_json` is invoked.

#### Scenario: Validate directly with `model_validate_json` without `json.loads`
- **GIVEN** a valid manifest file inside `root_dir`
- **WHEN** `load_plugin_manifest(root_dir, "manifest.json")` is executed
- **THEN** `PluginManifest.model_validate_json` is called directly on the raw payload and `json.loads` is never called.

#### Scenario: Reject missing file or directory target
- **GIVEN** a non-existent `relative_path` or a `relative_path` pointing to a subdirectory inside `root_dir`
- **WHEN** `load_plugin_manifest(root_dir, relative_path)` is called
- **THEN** a descriptive `ValueError` is raised.
