# Specification: `artifact_loader`

## 1. Overview

The `artifact_loader` package provides secure, bounded, and strictly typed loading of JSON plugin manifest artifacts from a confined root directory. Targeting Python 3.14 and Pydantic v2, it enforces strict filesystem containment (blocking directory traversal, outside absolute paths, and symlink escapes), enforces a pre-parse byte-size ceiling, and validates JSON payloads directly through `PluginManifest.model_validate_json` without invoking `json.loads`.

## 2. Package Layout & Exact Public API

### 2.1 Package Files

- `src/artifact_loader/__init__.py` (re-exports public symbols `PluginManifest` and `load_plugin_manifest`)
- `src/artifact_loader/contracts.py`
- `src/artifact_loader/loader.py`
- `tests/test_artifact_loader.py`

### 2.2 Public Signatures

#### `src/artifact_loader/contracts.py`

```python
from typing import Annotated
from pydantic import BaseModel, ConfigDict, Field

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

## 3. Persona User Stories

### US-1: Strict Manifest Schema Enforcement
**As a** plugin runtime engineer,  
**I want** `PluginManifest` to strictly validate field types, value bounds, and allowed keys without implicit coercion,  
**so that** malformed, unexpected, or subtly mistyped manifest configurations fail fast before plugin execution.

### US-2: Root-Confined Artifact Path Resolution
**As a** platform security engineer,  
**I want** `load_plugin_manifest` to canonicalize paths and reject `../` traversal, outside absolute paths, and symlinks resolving outside `root_dir`,  
**so that** untrusted manifest path inputs cannot read arbitrary files from the host filesystem.

### US-3: Bounded Pre-Parse File Reading & Direct JSON Validation
**As a** reliability engineer,  
**I want** `load_plugin_manifest` to enforce a `max_bytes` ceiling (within `1..1_048_576`) before parsing and validate payloads directly via `PluginManifest.model_validate_json` without `json.loads`,  
**so that** oversized payloads cannot exhaust memory and strict JSON-level validation is applied in a single pass.

## 4. EARS Functional & Security Requirements

### 4.1 `PluginManifest` Contract (`src/artifact_loader/contracts.py`)

- **REQ-01 (Strict Schema Configuration):** THE SYSTEM SHALL define `PluginManifest(BaseModel)` with `strict=True`, `extra="forbid"`, and `allow_inf_nan=False`.
- **REQ-02 (Extra Key Rejection):** WHEN a manifest payload contains any key not declared on `PluginManifest`, THE SYSTEM SHALL reject it with `pydantic.ValidationError`.
- **REQ-03 (No Coercion):** WHEN a manifest payload supplies a `bool` for an `int` field (e.g., `true` for `version_major` or `timeout_ms`) or a numeric string for an `int` field (e.g., `"10"` for `timeout_ms`) or a non-string for a `str` field, THE SYSTEM SHALL reject it with `pydantic.ValidationError`.
- **REQ-04 (Inf/NaN Rejection):** WHEN a manifest payload contains `NaN`, `Infinity`, or `-Infinity` tokens or values, THE SYSTEM SHALL reject it with `pydantic.ValidationError`.
- **REQ-05 (`plugin_id` Bounds):** WHEN `plugin_id` is not a `str` or has length `< 1` or `> 64`, THE SYSTEM SHALL reject it with `pydantic.ValidationError`.
- **REQ-06 (`version_major` Bounds):** WHEN `version_major` is not a strict `int` or is `< 0` or `> 100`, THE SYSTEM SHALL reject it with `pydantic.ValidationError`.
- **REQ-07 (`timeout_ms` Bounds):** WHEN `timeout_ms` is not a strict `int` or is `< 1` or `> 60_000`, THE SYSTEM SHALL reject it with `pydantic.ValidationError`.
- **REQ-08 (`entrypoints` Bounds):** WHEN `entrypoints` is not a JSON array of strings (validated into `tuple[str, ...]`), has fewer than `1` or more than `16` items, or contains any item that is not a `str` with length `1..128`, THE SYSTEM SHALL reject it with `pydantic.ValidationError`.

### 4.2 `load_plugin_manifest` Loader (`src/artifact_loader/loader.py`)

- **REQ-09 (`max_bytes` Validation):** WHEN `max_bytes` is a `bool`, is not an `int`, or is outside `1..1_048_576` (inclusive), THE SYSTEM SHALL raise a descriptive `ValueError` before accessing the target file.
- **REQ-10 (`root_dir` Validation):** WHEN `root_dir` does not exist or is not a directory, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-11 (`relative_path` Validation & Escape Rejection):** WHEN `relative_path` is empty, contains NUL bytes, is an absolute path outside `root_dir`, contains `..` traversal escaping `root_dir`, or resolves (including through symlinks) to a path outside the canonicalized `root_dir`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-12 (Symlink Containment):** WHEN a symlink inside `root_dir` points to a target outside the canonicalized `root_dir`, THE SYSTEM SHALL reject it with a descriptive `ValueError`. WHEN a symlink inside `root_dir` resolves to a regular file strictly inside the canonicalized `root_dir`, THE SYSTEM SHALL allow loading it.
- **REQ-13 (Regular File Check):** WHEN the canonicalized target path does not exist or is not a regular file (e.g., it is a directory), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-14 (Pre-Parse Byte Ceiling):** WHEN reading the target file, THE SYSTEM SHALL read at most `max_bytes + 1` bytes in binary mode (`"rb"`) without loading the entire file into memory. IF the bytes read exceed `max_bytes`, THE SYSTEM SHALL raise a descriptive `ValueError` without invoking JSON parsing or model validation.
- **REQ-15 (Direct Pydantic JSON Validation):** WHEN the raw bytes are within `max_bytes`, THE SYSTEM SHALL validate them directly by calling `PluginManifest.model_validate_json(raw_bytes)` without calling `json.loads`.
- **REQ-16 (Invalid UTF-8 / Malformed JSON Propagation):** WHEN the payload contains invalid UTF-8 or malformed JSON, THE SYSTEM SHALL allow `PluginManifest.model_validate_json` to raise `pydantic.ValidationError` without swallowing exceptions.

## 5. Acceptance Scenarios

#### Scenario: Load valid plugin manifest inside root directory
- **GIVEN** a `root_dir` containing `plugins/sample.json` with valid JSON `{"plugin_id": "alpha", "version_major": 1, "timeout_ms": 5000, "entrypoints": ["alpha:run"]}`
- **WHEN** `load_plugin_manifest(root_dir, "plugins/sample.json")` is called
- **THEN** it returns a `PluginManifest` instance with `plugin_id == "alpha"`, `version_major == 1`, `timeout_ms == 5000`, and `entrypoints == ("alpha:run",)`

#### Scenario: Reject extra keys in manifest JSON
- **GIVEN** a manifest JSON containing an undeclared key `"unexpected": 123`
- **WHEN** `load_plugin_manifest(root_dir, "extra.json")` is called
- **THEN** `pydantic.ValidationError` is raised

#### Scenario: Reject bool and string coercion for integer fields
- **GIVEN** a manifest JSON with `"version_major": true` or `"timeout_ms": "1000"`
- **WHEN** `load_plugin_manifest(root_dir, "coerced.json")` is called
- **THEN** `pydantic.ValidationError` is raised

#### Scenario: Reject NaN and Infinity tokens in manifest JSON
- **GIVEN** a manifest JSON containing `NaN` or `Infinity`
- **WHEN** `load_plugin_manifest(root_dir, "nan.json")` is called
- **THEN** `pydantic.ValidationError` is raised

#### Scenario: Enforce boundary values on all PluginManifest fields
- **GIVEN** manifests at exact valid boundaries (`plugin_id` len 1 and 64, `version_major` 0 and 100, `timeout_ms` 1 and 60_000, `entrypoints` count 1 and 16 with item lengths 1 and 128) and just outside each boundary
- **WHEN** `PluginManifest.model_validate_json` is called
- **THEN** exact boundary payloads succeed and out-of-bounds payloads raise `pydantic.ValidationError`

#### Scenario: Reject `../` path traversal escaping root_dir
- **GIVEN** a file `secret.json` located in `root_dir.parent`
- **WHEN** `load_plugin_manifest(root_dir, "../secret.json")` is called
- **THEN** `ValueError` is raised

#### Scenario: Reject absolute path outside root_dir
- **GIVEN** an absolute path string pointing to a file outside `root_dir`
- **WHEN** `load_plugin_manifest(root_dir, str(outside_file))` is called
- **THEN** `ValueError` is raised

#### Scenario: Reject symlink escaping root_dir
- **GIVEN** a symlink `root_dir/link.json` whose target is a file outside `root_dir`
- **WHEN** `load_plugin_manifest(root_dir, "link.json")` is called
- **THEN** `ValueError` is raised

#### Scenario: Reject oversized file before parsing
- **GIVEN** a file inside `root_dir` whose size is `max_bytes + 1` bytes (even if its content is invalid JSON)
- **WHEN** `load_plugin_manifest(root_dir, "large.json", max_bytes=128)` is called
- **THEN** `ValueError` is raised before `PluginManifest.model_validate_json` is invoked

#### Scenario: Reject invalid `max_bytes` parameter values
- **GIVEN** `max_bytes` set to `0`, `-1`, `1_048_577`, or `True`
- **WHEN** `load_plugin_manifest(root_dir, "valid.json", max_bytes=...)` is called
- **THEN** `ValueError` is raised

#### Scenario: Validate directly via `PluginManifest.model_validate_json` without `json.loads`
- **GIVEN** `json.loads` is monkeypatched to fail if called
- **WHEN** `load_plugin_manifest(root_dir, "valid.json")` is called
- **THEN** `load_plugin_manifest` succeeds without invoking `json.loads`
