# Specification: artifact_loader

## 1. Overview

The `artifact_loader` package provides a secure, strictly-typed mechanism for loading and validating plugin manifest JSON files from a confined root directory. It enforces filesystem path containment (blocking directory traversal, outside absolute paths, and symlink escapes), bounded byte reading prior to parsing, and strict Pydantic v2 JSON schema validation without intermediate `json.loads` calls.

## 2. Target Layout & Public API Signatures

### Package Files
- `src/artifact_loader/contracts.py`
- `src/artifact_loader/loader.py`
- `tests/test_artifact_loader.py`

### Public Signatures

#### `src/artifact_loader/contracts.py`
```python
from pydantic import BaseModel, ConfigDict, Field

class PluginManifest(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        allow_inf_nan=False,
    )
    plugin_id: str  # length 1..64
    version_major: int  # 0..100
    timeout_ms: int  # 1..60_000
    entrypoints: tuple[str, ...]  # 1..16 non-empty strings, each length 1..128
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
) -> PluginManifest: ...
```

## 3. Persona User Stories

1. **Platform Security Engineer — Path Containment**
   - **As a** Platform Security Engineer,
   - **I want** manifest loading to canonicalize target paths and reject `../` traversals, outside absolute paths, and symlinks pointing outside `root_dir`,
   - **so that** untrusted manifest path inputs cannot read arbitrary files on the host filesystem.

2. **Platform Reliability Engineer — Bounded Resource Consumption**
   - **As a** Platform Reliability Engineer,
   - **I want** `load_plugin_manifest` to enforce a `max_bytes` ceiling (default `65_536`, allowed range `1..1_048_576`) before JSON parsing,
   - **so that** oversized or maliciously large files cannot exhaust memory or stall the parser.

3. **Plugin Runtime Maintainer — Strict Schema Validation**
   - **As a** Plugin Runtime Maintainer,
   - **I want** `PluginManifest` to validate JSON directly via `PluginManifest.model_validate_json` with strict type checking, no extra keys, no `bool`/`str` coercion, and no `inf`/`nan` values,
   - **so that** malformed or ambiguous plugin configurations fail fast with clear validation errors.

## 4. EARS Requirements

### 4.1 Schema & Data Modeling (`contracts.py`)
- **REQ-01**: THE SYSTEM SHALL define `PluginManifest` as a `pydantic.BaseModel` subclass in `src/artifact_loader/contracts.py` targeting Python 3.14.
- **REQ-02**: WHEN validating a `PluginManifest`, THE SYSTEM SHALL forbid extra/unknown fields (`extra="forbid"`), forbid implicit type coercion such as `bool` to `int` or `str` to `int` (`strict=True`), and forbid `inf`/`nan` numeric literals (`allow_inf_nan=False`).
- **REQ-03**: THE SYSTEM SHALL constrain `plugin_id` to a `str` with length in `1..64` inclusive.
- **REQ-04**: THE SYSTEM SHALL constrain `version_major` to an `int` in `0..100` inclusive.
- **REQ-05**: THE SYSTEM SHALL constrain `timeout_ms` to an `int` in `1..60_000` inclusive.
- **REQ-06**: THE SYSTEM SHALL constrain `entrypoints` to a `tuple[str, ...]` containing `1..16` items inclusive, where each item is a non-empty `str` with length in `1..128` inclusive.

### 4.2 Path Containment & Bounded Loading (`loader.py`)
- **REQ-07**: WHEN `max_bytes` is not an `int` (or is a `bool`) or falls outside `1..1_048_576` inclusive, THE SYSTEM SHALL raise `ValueError`.
- **REQ-08**: WHEN `root_dir` does not exist or is not a directory, THE SYSTEM SHALL raise `ValueError`.
- **REQ-09**: WHEN `relative_path` is empty, an absolute path outside `root_dir` (or any absolute path), or contains `..` traversal escaping `root_dir`, THE SYSTEM SHALL raise `ValueError`.
- **REQ-10**: WHEN the canonicalized (`Path.resolve()`) target path is not strictly contained within the canonicalized `root_dir` (including via symlinks pointing outside `root_dir`), THE SYSTEM SHALL raise `ValueError`.
- **REQ-11**: WHEN the target path does not exist or is not a regular file, THE SYSTEM SHALL raise `ValueError`.
- **REQ-12**: WHEN reading the target file, THE SYSTEM SHALL read at most `max_bytes + 1` bytes before parsing; IF the byte count exceeds `max_bytes`, THE SYSTEM SHALL raise `ValueError` without calling `model_validate_json`.
- **REQ-13**: WHEN the bounded bytes are read, THE SYSTEM SHALL validate the payload directly via `PluginManifest.model_validate_json` without invoking `json.loads`.
- **REQ-14**: WHEN `PluginManifest.model_validate_json` fails (e.g., invalid JSON syntax, missing required fields, extra keys, type coercion attempt, or constraint violation), THE SYSTEM SHALL allow the `pydantic.ValidationError` (a `ValueError` subclass) to propagate without silently swallowing errors.

## 5. Acceptance Scenarios

#### Scenario: Load valid plugin manifest
- **GIVEN** a `root_dir` containing `plugins/sample.json` with valid JSON `{"plugin_id": "auth-plugin", "version_major": 2, "timeout_ms": 5000, "entrypoints": ["auth:init", "auth:run"]}`
- **WHEN** `load_plugin_manifest(root_dir, "plugins/sample.json")` is called
- **THEN** it returns a `PluginManifest` instance with `plugin_id == "auth-plugin"`, `version_major == 2`, `timeout_ms == 5000`, and `entrypoints == ("auth:init", "auth:run")`

#### Scenario: Reject extra keys in manifest JSON
- **GIVEN** a manifest file containing `{"plugin_id": "p1", "version_major": 1, "timeout_ms": 100, "entrypoints": ["main"], "unexpected": true}`
- **WHEN** `load_plugin_manifest(root_dir, "manifest.json")` is called
- **THEN** validation fails with `ValidationError` (subclass of `ValueError`) rejecting the extra key

#### Scenario: Reject bool and str coercion in strict mode
- **GIVEN** a manifest file where `version_major` is `true` or `"1"`, or `timeout_ms` is `false` or `"500"`
- **WHEN** `load_plugin_manifest(root_dir, "manifest.json")` is called
- **THEN** validation fails with `ValidationError` without coercing `bool` or `str` to `int`

#### Scenario: Reject inf and nan values
- **GIVEN** a manifest file containing `NaN` or `Infinity` for a numeric field
- **WHEN** `load_plugin_manifest(root_dir, "manifest.json")` is called
- **THEN** validation fails with `ValidationError`

#### Scenario: Enforce field bounds on PluginManifest
- **GIVEN** manifest payloads violating `plugin_id` length (`""` or 65 chars), `version_major` (`-1` or `101`), `timeout_ms` (`0` or `60001`), or `entrypoints` (`[]`, 17 items, `[""]`, or an item of 129 chars)
- **WHEN** `PluginManifest.model_validate_json` is invoked
- **THEN** each invalid payload raises `ValidationError`

#### Scenario: Reject directory traversal via ../
- **GIVEN** a `relative_path` of `"../secret.json"` or `"sub/../../secret.json"`
- **WHEN** `load_plugin_manifest(root_dir, relative_path)` is called
- **THEN** `ValueError` is raised before reading any file outside `root_dir`

#### Scenario: Reject absolute path outside root_dir
- **GIVEN** an absolute `relative_path` such as `"/etc/passwd"` or a path outside `root_dir`
- **WHEN** `load_plugin_manifest(root_dir, relative_path)` is called
- **THEN** `ValueError` is raised

#### Scenario: Reject symlink escaping root_dir
- **GIVEN** a symlink inside `root_dir` (`root_dir/link.json`) pointing to a valid JSON file outside `root_dir`
- **WHEN** `load_plugin_manifest(root_dir, "link.json")` is called
- **THEN** canonicalization detects the escape and raises `ValueError`

#### Scenario: Enforce max_bytes ceiling before parsing
- **GIVEN** a file inside `root_dir` whose byte size is `max_bytes + 1` (e.g., 101 bytes when `max_bytes=100`)
- **WHEN** `load_plugin_manifest(root_dir, "large.json", max_bytes=100)` is called
- **THEN** `ValueError` is raised prior to JSON parsing

#### Scenario: Reject invalid max_bytes parameter
- **GIVEN** `max_bytes=0`, `max_bytes=-5`, `max_bytes=1_048_577`, or `max_bytes=True`
- **WHEN** `load_plugin_manifest(root_dir, "manifest.json", max_bytes=max_bytes)` is called
- **THEN** `ValueError` is raised
