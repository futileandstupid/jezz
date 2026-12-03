# Specification: `artifact_loader`

## 1. Overview

The `artifact_loader` package provides secure, bounded, and strictly validated loading of plugin manifest JSON artifacts from a confined root directory. Targeting Python 3.14, it ensures that untrusted manifest files cannot escape the trusted root directory via path traversal, absolute paths, or symlinks, cannot exhaust memory beyond a configured byte ceiling, and strictly conform to the `PluginManifest` schema without implicit type coercion or intermediate `json.loads` parsing.

## 2. Package & Public API Signatures

### Package Layout

- `src/artifact_loader/__init__.py` (re-exports public symbols `PluginManifest`, `load_plugin_manifest`)
- `src/artifact_loader/contracts.py`
- `src/artifact_loader/loader.py`
- `tests/test_artifact_loader.py`

### `src/artifact_loader/contracts.py`

```python
from pydantic import BaseModel, ConfigDict, Field
from typing import Annotated

class PluginManifest(BaseModel):
    model_config = ConfigDict(
        strict=True,
        extra="forbid",
        allow_inf_nan=False,
    )

    plugin_id: Annotated[str, Field(min_length=1, max_length=64)]
    version_major: Annotated[int, Field(ge=0, le=100)]
    timeout_ms: Annotated[int, Field(ge=1, le=60_000)]
    entrypoints: Annotated[
        tuple[Annotated[str, Field(min_length=1, max_length=128)], ...],
        Field(min_length=1, max_length=16),
    ]
```

### `src/artifact_loader/loader.py`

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

### Story 1 — Strict Manifest Schema Validation
As a **Platform Engineer**, I want plugin manifests modeled with strict Pydantic validation (`PluginManifest`) that rejects extra keys, type coercion (such as booleans or strings as integers), out-of-range values, and non-finite numbers, so that malformed or ambiguous plugin configurations fail fast before runtime execution.

### Story 2 — Confined Filesystem Path Resolution
As a **Security Engineer**, I want `load_plugin_manifest` to canonicalize both `root_dir` and the requested `relative_path` and reject `../` traversal escapes, outside absolute paths, and symlinks pointing outside `root_dir`, so that untrusted manifest paths cannot read arbitrary files from the host filesystem.

### Story 3 — Bounded Read Ceiling & Direct JSON Validation
As a **Runtime Reliability Engineer**, I want `load_plugin_manifest` to enforce a bounded `max_bytes` ceiling (default `65_536`, valid range `1..1_048_576`) before parsing and validate raw bytes/text directly via `PluginManifest.model_validate_json` without `json.loads`, so that oversized artifacts cannot cause memory exhaustion and JSON deserialization remains single-pass and strict.

### Story 4 — Automated Verification
As a **QA / Maintainer**, I want comprehensive `pytest` unit tests in `tests/test_artifact_loader.py` covering valid manifests, boundary values, strict schema rejections, path escapes, symlink escapes, byte-limit enforcement, and direct `model_validate_json` usage, so that security and contract invariants remain verified across changes.

## 4. EARS Requirements

### 4.1 Schema & Data Modeling (`contracts.py`)

- **REQ-001 (Strict Model Configuration):** THE SYSTEM SHALL define `PluginManifest(BaseModel)` in `src/artifact_loader/contracts.py` with `strict=True`, `extra="forbid"`, and `allow_inf_nan=False`.
- **REQ-002 (`plugin_id` Constraints):** WHEN validating `PluginManifest`, THE SYSTEM SHALL require `plugin_id` to be a `str` with length between `1` and `64` inclusive.
- **REQ-003 (`version_major` Constraints):** WHEN validating `PluginManifest`, THE SYSTEM SHALL require `version_major` to be an `int` (rejecting `bool` and `str` coercion) with value between `0` and `100` inclusive.
- **REQ-004 (`timeout_ms` Constraints):** WHEN validating `PluginManifest`, THE SYSTEM SHALL require `timeout_ms` to be an `int` (rejecting `bool` and `str` coercion) with value between `1` and `60_000` inclusive.
- **REQ-005 (`entrypoints` Constraints):** WHEN validating `PluginManifest`, THE SYSTEM SHALL require `entrypoints` to be a `tuple[str, ...]` containing between `1` and `16` items inclusive, where every item is a non-empty `str` with length between `1` and `128` inclusive.
- **REQ-006 (Forbid Extra Keys):** WHEN a JSON payload or input contains any key not declared on `PluginManifest`, THE SYSTEM SHALL raise a `pydantic.ValidationError`.
- **REQ-007 (Forbid Coercion & Inf/NaN):** WHEN a JSON payload provides a `bool`, `float`, or `str` for an `int` field, a non-string for a `str` field, or `NaN`/`Infinity`/`-Infinity`, THE SYSTEM SHALL raise a `pydantic.ValidationError`.

### 4.2 Path Containment & Input Validation (`loader.py`)

- **REQ-008 (`max_bytes` Bounds):** WHEN `load_plugin_manifest` is called with `max_bytes` that is not an `int` (including `bool`) or is outside the inclusive range `1..1_048_576`, THE SYSTEM SHALL raise a descriptive `ValueError` before opening any file.
- **REQ-009 (Root Directory Validation):** WHEN `root_dir` does not exist or is not a directory, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-010 (Relative Path Validation):** WHEN `relative_path` is empty, contains NUL bytes (`\x00`), or is an absolute path outside `root_dir` (or any absolute path when rejecting absolute escapes), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-011 (Traversal & Symlink Containment):** WHEN canonicalizing `root_dir` and the target path via `Path.resolve()`, IF the resolved target path is not contained within the resolved `root_dir` (including escapes via `../` segments, outside absolute paths, or symlinks pointing outside `root_dir`), THEN THE SYSTEM SHALL raise a descriptive `ValueError` without reading the target file.
- **REQ-012 (Regular File Check):** WHEN the resolved target path does not exist or is not a regular file (e.g., it is a directory), THE SYSTEM SHALL raise a descriptive `ValueError` or `FileNotFoundError` (specifically `FileNotFoundError` if missing, `ValueError` if not a regular file, or consistent descriptive exceptions documented in design).

### 4.3 Bounded Reading & Direct JSON Validation (`loader.py`)

- **REQ-013 (Pre-Parse Byte Ceiling):** WHEN reading the resolved manifest file, THE SYSTEM SHALL read at most `max_bytes + 1` bytes from the file stream; IF the read payload length exceeds `max_bytes`, THEN THE SYSTEM SHALL raise a descriptive `ValueError` before invoking JSON parsing.
- **REQ-014 (Direct `model_validate_json`):** WHEN parsing the bounded payload bytes, THE SYSTEM SHALL invoke `PluginManifest.model_validate_json(...)` directly and SHALL NOT call `json.loads`.
- **REQ-015 (Fault Handling):** WHEN invalid JSON syntax, invalid UTF-8, or schema violations occur, THE SYSTEM SHALL propagate a descriptive `ValueError` (note: `pydantic.ValidationError` is a subclass of `ValueError`) and SHALL NOT silently swallow exceptions.

## 5. Acceptance Scenarios

#### Scenario: Load a valid plugin manifest within `root_dir`
- **GIVEN** a trusted `root_dir` containing `plugins/sample/manifest.json` with valid JSON `{"plugin_id": "sample-plugin", "version_major": 1, "timeout_ms": 5000, "entrypoints": ["sample:main"]}` and size `<= 65_536` bytes
- **WHEN** `load_plugin_manifest(root_dir, "plugins/sample/manifest.json")` is called
- **THEN** it returns a `PluginManifest` instance with `plugin_id == "sample-plugin"`, `version_major == 1`, `timeout_ms == 5000`, and `entrypoints == ("sample:main",)`

#### Scenario: Boundary values accepted on `PluginManifest`
- **GIVEN** a manifest JSON with `plugin_id` of length 1 (or 64), `version_major` of 0 (or 100), `timeout_ms` of 1 (or 60_000), and `entrypoints` containing 1 (or 16) strings each of length 1 (or 128)
- **WHEN** `PluginManifest.model_validate_json` or `load_plugin_manifest` is called
- **THEN** validation succeeds and returns a valid `PluginManifest`

#### Scenario: Reject extra keys in manifest JSON
- **GIVEN** a manifest JSON containing an unexpected key `"extra_field": 123`
- **WHEN** `load_plugin_manifest` validates the file
- **THEN** a `pydantic.ValidationError` is raised rejecting the extra key

#### Scenario: Reject bool and string coercion on integer fields
- **GIVEN** a manifest JSON with `"version_major": true` or `"timeout_ms": "5000"` or `"version_major": 1.0`
- **WHEN** `load_plugin_manifest` validates the file
- **THEN** a `pydantic.ValidationError` is raised without coercing the values

#### Scenario: Reject `NaN` or `Infinity` in manifest JSON
- **GIVEN** a manifest JSON containing `NaN`, `Infinity`, or `-Infinity`
- **WHEN** `load_plugin_manifest` validates the file
- **THEN** a `pydantic.ValidationError` is raised

#### Scenario: Reject out-of-range field values and invalid `entrypoints`
- **GIVEN** a manifest JSON with any of: empty `plugin_id`, `plugin_id` length 65, `version_major` -1 or 101, `timeout_ms` 0 or 60_001, empty `entrypoints`, 17 `entrypoints`, or an entrypoint string of length 0 or 129
- **WHEN** `PluginManifest.model_validate_json` is called
- **THEN** a `pydantic.ValidationError` is raised

#### Scenario: Reject `../` path traversal escape
- **GIVEN** a file located outside `root_dir` (e.g., `root_dir.parent / "secret.json"`)
- **WHEN** `load_plugin_manifest(root_dir, "../secret.json")` or `load_plugin_manifest(root_dir, "sub/../../secret.json")` is called
- **THEN** a `ValueError` is raised indicating a path escape outside `root_dir`

#### Scenario: Reject outside absolute path
- **GIVEN** an absolute path `/etc/hosts` or another file path outside `root_dir`
- **WHEN** `load_plugin_manifest(root_dir, str(outside_file))` is called
- **THEN** a `ValueError` is raised rejecting the outside absolute path

#### Scenario: Reject symlink escaping `root_dir`
- **GIVEN** a symlink inside `root_dir` (e.g., `root_dir / "link.json"`) pointing to a valid manifest file outside `root_dir`
- **WHEN** `load_plugin_manifest(root_dir, "link.json")` is called
- **THEN** a `ValueError` is raised rejecting the symlink escape

#### Scenario: Allow internal symlink staying within `root_dir`
- **GIVEN** a symlink inside `root_dir` pointing to another regular file that resolves inside `root_dir`
- **WHEN** `load_plugin_manifest(root_dir, "internal_link.json")` is called
- **THEN** the manifest is loaded and validated successfully

#### Scenario: Reject `max_bytes` outside `1..1_048_576`
- **GIVEN** `max_bytes=0`, `max_bytes=-1`, `max_bytes=1_048_577`, or `max_bytes=True`
- **WHEN** `load_plugin_manifest(root_dir, "manifest.json", max_bytes=...)` is called
- **THEN** a `ValueError` is raised before reading any file

#### Scenario: Enforce `max_bytes` ceiling before parsing
- **GIVEN** a file inside `root_dir` whose size is `max_bytes + 1` bytes (even if it contains invalid JSON)
- **WHEN** `load_plugin_manifest(root_dir, "large.json", max_bytes=max_bytes)` is called
- **THEN** a `ValueError` is raised for exceeding `max_bytes` before `PluginManifest.model_validate_json` is invoked

#### Scenario: Direct validation via `PluginManifest.model_validate_json` without `json.loads`
- **GIVEN** a valid manifest file inside `root_dir`
- **WHEN** `load_plugin_manifest` executes
- **THEN** `PluginManifest.model_validate_json` is called directly on the read payload and `json.loads` is never called
