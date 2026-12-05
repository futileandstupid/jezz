# Specification: `artifact_loader`

## 1. Overview

The `artifact_loader` package provides a secure, strictly validated loader for plugin manifest JSON artifacts. It confines all filesystem reads within a trusted root directory, enforces a strict byte-size ceiling before parsing, and validates JSON payloads directly against a strict Pydantic v2 schema (`PluginManifest`) targeting Python 3.14.

## 2. Package Structure & Exact Public Signatures

### Package Layout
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
) -> PluginManifest:
    ...
```

## 3. User Stories

### US-1: Strict Plugin Manifest Schema Validation
As a platform engineer, I want plugin manifests to be validated against a strict Pydantic schema (`PluginManifest`), so that unexpected keys, implicit type coercions (such as booleans or numeric strings), invalid numeric literals (`NaN`/`Infinity`), and out-of-range values are rejected before a plugin is registered.

### US-2: Root-Confined Artifact Path Resolution
As a security engineer, I want `load_plugin_manifest` to canonicalize paths and block directory traversal (`../`), outside absolute paths, and escaping symlinks, so that untrusted manifest path inputs cannot read arbitrary files outside `root_dir`.

### US-3: Bounded Memory Read & Direct JSON Parsing
As a runtime reliability engineer, I want `load_plugin_manifest` to enforce a bounded `max_bytes` read ceiling prior to parsing and parse directly with `PluginManifest.model_validate_json`, so that oversized artifacts cannot exhaust memory and redundant `json.loads` allocations are avoided.

## 4. Requirements (EARS)

### REQ-1: `PluginManifest` Strict Configuration
- THE SYSTEM SHALL define `PluginManifest` as a `pydantic.BaseModel` subclass in `src/artifact_loader/contracts.py` with `strict=True`, `extra="forbid"`, and `allow_inf_nan=False`.
- WHEN a JSON payload contains any key not declared on `PluginManifest`, THE SYSTEM SHALL reject the payload with a `pydantic.ValidationError`.
- WHEN a JSON payload supplies a `bool` or `str` for an `int` field (e.g., `true` or `"1"` for `version_major` or `timeout_ms`), or a non-string for a `str` field, THE SYSTEM SHALL reject the payload without type coercion.
- WHEN a JSON payload contains `NaN`, `Infinity`, or `-Infinity`, THE SYSTEM SHALL reject the payload.

### REQ-2: `PluginManifest` Field Constraints
- THE SYSTEM SHALL constrain `plugin_id: str` to a length of `1..64` characters inclusive.
- THE SYSTEM SHALL constrain `version_major: int` to the inclusive range `0..100`.
- THE SYSTEM SHALL constrain `timeout_ms: int` to the inclusive range `1..60_000`.
- THE SYSTEM SHALL constrain `entrypoints: tuple[str, ...]` to contain between `1` and `16` items inclusive, where each item is a non-empty `str` with length `1..128` characters inclusive.

### REQ-3: `max_bytes` Parameter Validation
- THE SYSTEM SHALL default `max_bytes` in `load_plugin_manifest` to `65_536`.
- IF `max_bytes` is a `bool`, not an `int`, less than `1`, or greater than `1_048_576`, THEN THE SYSTEM SHALL raise a descriptive `ValueError` before accessing the filesystem.

### REQ-4: Path Canonicalization & Root Containment
- WHEN `load_plugin_manifest(root_dir, relative_path, *, max_bytes=65_536)` is called, THE SYSTEM SHALL resolve `root_dir` to its canonical absolute path and verify it is an existing directory, raising `ValueError` otherwise.
- IF `relative_path` is empty, contains null bytes, or is an absolute path outside `root_dir` (or any absolute path disallowed by relative-path confinement), THEN THE SYSTEM SHALL raise a descriptive `ValueError`.
- WHEN resolving the candidate path joined with `root_dir`, THE SYSTEM SHALL canonicalize the target path (following symlinks via `Path.resolve()`) and verify it resides strictly inside the canonical `root_dir` (using `Path.is_relative_to(canonical_root)`).
- IF the canonicalized target path escapes `root_dir` via `../` traversal, an outside absolute path, or a symlink pointing outside `root_dir`, THEN THE SYSTEM SHALL raise a descriptive `ValueError` without reading the target file.
- IF the resolved target path does not exist or is not a regular file, THEN THE SYSTEM SHALL raise `FileNotFoundError` (for missing files) or `ValueError` (for non-regular files such as directories).

### REQ-5: Pre-Parse Size Ceiling & Direct Validation
- WHEN reading the canonicalized manifest file, THE SYSTEM SHALL enforce the `max_bytes` ceiling before invoking JSON parsing by reading at most `max_bytes + 1` bytes from the file.
- IF the file size exceeds `max_bytes` bytes, THEN THE SYSTEM SHALL raise a descriptive `ValueError` without invoking `PluginManifest.model_validate_json`.
- WHEN the file bytes are within `max_bytes`, THE SYSTEM SHALL validate the raw bytes/JSON directly using `PluginManifest.model_validate_json` and SHALL NOT call `json.loads`.
- IF the payload is malformed JSON or fails schema validation, THE SYSTEM SHALL propagate `pydantic.ValidationError` (a `ValueError` subclass) without silently swallowing exceptions.

## 5. Acceptance Scenarios

#### Scenario: Load valid plugin manifest within root directory
- GIVEN a trusted `root_dir` containing `plugins/sample/manifest.json` with valid JSON `{"plugin_id": "acme.sync", "version_major": 2, "timeout_ms": 5000, "entrypoints": ["acme.sync:main"]}`
- WHEN `load_plugin_manifest(root_dir, "plugins/sample/manifest.json")` is called
- THEN the function returns a `PluginManifest` instance with `plugin_id == "acme.sync"`, `version_major == 2`, `timeout_ms == 5000`, and `entrypoints == ("acme.sync:main",)`.

#### Scenario: Reject extra keys in manifest JSON
- GIVEN a manifest file inside `root_dir` containing an undeclared key `"unexpected": 123`
- WHEN `load_plugin_manifest(root_dir, "manifest.json")` is called
- THEN `PluginManifest.model_validate_json` raises `pydantic.ValidationError` rejecting the extra field.

#### Scenario: Reject boolean and string coercion for integer fields
- GIVEN a manifest file with `"version_major": true` or `"timeout_ms": "1000"`
- WHEN `load_plugin_manifest(root_dir, "manifest.json")` is called
- THEN validation fails with `pydantic.ValidationError` without coercing `bool` or `str` to `int`.

#### Scenario: Reject NaN and Infinity literals
- GIVEN a manifest file containing `NaN` or `Infinity` as a numeric value
- WHEN `load_plugin_manifest(root_dir, "manifest.json")` is called
- THEN validation fails with `pydantic.ValidationError`.

#### Scenario: Enforce boundary constraints on all `PluginManifest` fields
- GIVEN manifests violating boundaries (`plugin_id` length 0 or 65; `version_major` -1 or 101; `timeout_ms` 0 or 60_001; `entrypoints` empty, 17 items, an empty string item, or an item of length 129)
- WHEN `PluginManifest.model_validate_json` is invoked
- THEN each invalid manifest raises `pydantic.ValidationError`, while boundary-inclusive valid values (`plugin_id` len 1 and 64, `version_major` 0 and 100, `timeout_ms` 1 and 60_000, `entrypoints` 1 and 16 items of len 1 and 128) succeed.

#### Scenario: Reject `../` path traversal escape
- GIVEN a file `secret.json` located in the parent directory of `root_dir`
- WHEN `load_plugin_manifest(root_dir, "../secret.json")` is called
- THEN `load_plugin_manifest` raises `ValueError` and does not read `secret.json`.

#### Scenario: Reject outside absolute path
- GIVEN a valid manifest file `<HOST_PATH>` outside `root_dir`
- WHEN `load_plugin_manifest(root_dir, "<HOST_PATH>")` is called
- THEN `load_plugin_manifest` raises `ValueError` and does not read the file.

#### Scenario: Reject symlink escaping `root_dir`
- GIVEN a symlink `root_dir/link.json` pointing to a file outside `root_dir`
- WHEN `load_plugin_manifest(root_dir, "link.json")` is called
- THEN `load_plugin_manifest` raises `ValueError` and does not read the symlink target.

#### Scenario: Allow symlink staying within `root_dir`
- GIVEN a symlink `root_dir/current.json` pointing to `root_dir/v1/manifest.json` (which is inside `root_dir`)
- WHEN `load_plugin_manifest(root_dir, "current.json")` is called
- THEN `load_plugin_manifest` resolves the symlink inside `root_dir` and returns the validated `PluginManifest`.

#### Scenario: Enforce `max_bytes` range and pre-parse read ceiling
- GIVEN a manifest file inside `root_dir` whose byte length is `max_bytes + 1`
- WHEN `load_plugin_manifest(root_dir, "large.json", max_bytes=128)` is called
- THEN `load_plugin_manifest` raises `ValueError` before parsing JSON.
- GIVEN `max_bytes=0`, `max_bytes=1_048_577`, or `max_bytes=True`
- WHEN `load_plugin_manifest(root_dir, "manifest.json", max_bytes=...)` is called
- THEN `load_plugin_manifest` raises `ValueError`.

#### Scenario: Validate directly with `model_validate_json` without `json.loads`
- GIVEN `src/artifact_loader/loader.py`
- WHEN `load_plugin_manifest` parses a valid manifest
- THEN it invokes `PluginManifest.model_validate_json` directly on the bounded raw bytes and does not import or call `json.loads`.

## 6. Verification
- Unit tests in `tests/test_artifact_loader.py` SHALL be executable with `pytest` and cover all acceptance scenarios above, including valid boundary values, schema violations, path traversal/absolute/symlink escapes, `max_bytes` bounds and oversize payloads, and confirmation that `json.loads` is not used.
