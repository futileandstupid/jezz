# Specification: `artifact_loader`

## 1. Overview

The `artifact_loader` package provides secure, strictly validated loading of plugin manifest JSON artifacts from a confined root directory. It prevents path traversal, symlink escapes, oversized payload reads, and loose JSON deserialization by enforcing path jailing, a pre-parse byte ceiling, and direct Pydantic v2 strict JSON validation (`PluginManifest.model_validate_json`) without using `json.loads`.

Target runtime: Python 3.14 with explicit type annotations and `pydantic.BaseModel`.

---

## 2. Package Layout & Public API Signatures

### 2.1 Required Files
- `src/artifact_loader/__init__.py`
- `src/artifact_loader/contracts.py`
- `src/artifact_loader/loader.py`
- `tests/test_artifact_loader.py`

### 2.2 `src/artifact_loader/contracts.py`
```python
from typing import Annotated
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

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

Field constraints:
- `plugin_id: str` — length `1..64` inclusive; strict string (no coercion).
- `version_major: int` — integer range `0..100` inclusive; strict int (rejects `bool`, `str`, `float`, `NaN`, `Inf`).
- `timeout_ms: int` — integer range `1..60_000` inclusive; strict int (rejects `bool`, `str`, `float`, `NaN`, `Inf`).
- `entrypoints: tuple[str, ...]` — `1..16` items inclusive; each item is a non-empty `str` with length `1..128` inclusive; strict strings (no coercion).
- Schema config: `extra="forbid"` (reject any undeclared metadata keys), `strict=True` (forbid bool/str/float coercion), `allow_inf_nan=False` (forbid `NaN`/`Infinity`/`-Infinity`).

### 2.3 `src/artifact_loader/loader.py`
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

Parameter constraints:
- `root_dir: Path` — trusted base directory; must exist and be a directory.
- `relative_path: str` — non-empty relative path inside `root_dir`; must not be absolute and must not escape `root_dir` via `..` segments or symlinks.
- `max_bytes: int = 65_536` — keyword-only byte ceiling in `1..1_048_576` inclusive (rejects `bool` and out-of-range integers).

---

## 3. Persona User Stories

### US-1: Strict Manifest Contract Enforcement
As a **platform engineer**, I want `PluginManifest` to enforce strict schema validation with exact bounds and forbidden extra keys, so that malformed manifests, unexpected metadata fields, and implicit type coercions (such as `true` for `version_major` or `"100"` for `timeout_ms`) are rejected immediately.

### US-2: Jailed Filesystem Artifact Loading
As a **security engineer**, I want `load_plugin_manifest` to canonicalize both `root_dir` and the target path and reject any path traversal, outside absolute path, or symlink escaping `root_dir`, so that untrusted or convenience caller paths can never read files outside the trusted root.

### US-3: Pre-Parse Size Bounding & Direct JSON Validation
As a **reliability engineer**, I want `load_plugin_manifest` to enforce `max_bytes` before parsing and deserialize directly through `PluginManifest.model_validate_json` without calling `json.loads`, so that oversized files cannot cause unbounded memory allocation and untyped intermediate dicts are never constructed.

### US-4: Automated Verification
As a **maintainer**, I want a comprehensive `pytest` suite in `tests/test_artifact_loader.py` covering valid loads, strict schema violations, path/symlink escapes, and byte ceiling enforcement, so that regressions in security or validation guarantees are caught automatically.

---

## 4. EARS Requirements

### 4.1 Schema & Data Contract (`contracts.py`)
- **REQ-01**: THE SYSTEM SHALL define `PluginManifest(BaseModel)` in `src/artifact_loader/contracts.py` with `strict=True`, `extra="forbid"`, and `allow_inf_nan=False`.
- **REQ-02**: WHEN `plugin_id` is empty or exceeds 64 characters or is not a `str`, THE SYSTEM SHALL reject validation with a `ValidationError` (subclass of `ValueError`).
- **REQ-03**: WHEN `version_major` is less than `0`, greater than `100`, or is not a strict `int` (including `bool`, `str`, `float`, `NaN`, or `Infinity`), THE SYSTEM SHALL reject validation with a `ValidationError`.
- **REQ-04**: WHEN `timeout_ms` is less than `1`, greater than `60_000`, or is not a strict `int` (including `bool`, `str`, `float`, `NaN`, or `Infinity`), THE SYSTEM SHALL reject validation with a `ValidationError`.
- **REQ-05**: WHEN `entrypoints` has fewer than 1 item, more than 16 items, or contains any item that is not a `str` or has length outside `1..128`, THE SYSTEM SHALL reject validation with a `ValidationError`.
- **REQ-06**: WHEN the JSON payload contains any unknown or extra metadata key not declared on `PluginManifest`, THE SYSTEM SHALL reject validation with a `ValidationError`.

### 4.2 Path Containment & Input Validation (`loader.py`)
- **REQ-07**: WHEN `max_bytes` is a `bool`, not an `int`, less than `1`, or greater than `1_048_576`, THE SYSTEM SHALL raise `ValueError` before accessing the filesystem.
- **REQ-08**: WHEN `root_dir` does not exist or is not a directory, THE SYSTEM SHALL raise `ValueError`.
- **REQ-09**: WHEN `relative_path` is empty, contains null bytes, or is an absolute path, THE SYSTEM SHALL raise `ValueError`.
- **REQ-10**: WHEN `relative_path` contains `..` traversal segments or resolves (after canonicalization via `Path.resolve()`) outside the canonicalized `root_dir`, THE SYSTEM SHALL raise `ValueError`.
- **REQ-11**: WHEN any path component or the target file is a symlink whose canonical target lies outside the canonicalized `root_dir`, THE SYSTEM SHALL raise `ValueError`.
- **REQ-12**: WHEN the canonicalized target path does not exist or is not a regular file (e.g., is a directory), THE SYSTEM SHALL raise `ValueError`.

### 4.3 Bounded Read & Direct Validation (`loader.py`)
- **REQ-13**: WHEN reading the target manifest file, THE SYSTEM SHALL enforce the `max_bytes` ceiling prior to JSON parsing (both checking size and reading at most `max_bytes + 1` bytes) and SHALL raise `ValueError` if the file size exceeds `max_bytes`.
- **REQ-14**: THE SYSTEM SHALL validate raw manifest bytes/text directly via `PluginManifest.model_validate_json(...)` and SHALL NOT call `json.loads` anywhere in `src/artifact_loader/`.
- **REQ-15**: WHEN the file contains malformed JSON or violates `PluginManifest` constraints, THE SYSTEM SHALL propagate the descriptive `ValidationError` / `ValueError` without silently swallowing errors.

---

## 5. Acceptance Scenarios

#### Scenario: Load a valid plugin manifest from a nested relative path
- **GIVEN** a trusted `root_dir` containing `plugins/alpha/manifest.json` with valid JSON `{"plugin_id": "alpha", "version_major": 1, "timeout_ms": 5000, "entrypoints": ["alpha:run"]}`
- **WHEN** `load_plugin_manifest(root_dir, "plugins/alpha/manifest.json")` is called
- **THEN** it returns a `PluginManifest` instance with `plugin_id == "alpha"`, `version_major == 1`, `timeout_ms == 5000`, and `entrypoints == ("alpha:run",)`.

#### Scenario: Reject extra metadata keys in manifest JSON
- **GIVEN** a manifest JSON file inside `root_dir` containing all required fields plus an extra key `"author": "team-x"`
- **WHEN** `load_plugin_manifest(root_dir, "manifest.json")` is called
- **THEN** it raises `ValidationError` (a `ValueError`) rejecting the unexpected field.

#### Scenario: Reject boolean and string coercion on integer fields
- **GIVEN** a manifest JSON file with `"version_major": true` or `"timeout_ms": "5000"` or `"version_major": 1.0`
- **WHEN** `load_plugin_manifest(root_dir, "manifest.json")` is called
- **THEN** it raises `ValidationError` without coercing the values.

#### Scenario: Reject NaN or Infinity values
- **GIVEN** a manifest JSON file or validation input containing `NaN` or `Infinity` for a numeric field
- **WHEN** validated by `PluginManifest.model_validate_json`
- **THEN** it raises `ValidationError`.

#### Scenario: Reject boundary violations on manifest fields
- **GIVEN** manifest payloads with `plugin_id` of length 0 or 65, `version_major` of `-1` or `101`, `timeout_ms` of `0` or `60_001`, `entrypoints` of length 0 or 17, or an entrypoint string of length 0 or 129
- **WHEN** validated against `PluginManifest`
- **THEN** each invalid payload raises `ValidationError`, while boundary values (`len(plugin_id) in {1, 64}`, `version_major in {0, 100}`, `timeout_ms in {1, 60_000}`, `len(entrypoints) in {1, 16}`, `len(entrypoint) in {1, 128}`) succeed.

#### Scenario: Reject relative path traversal using `../`
- **GIVEN** a file `secret.json` located in the parent directory of `root_dir`
- **WHEN** `load_plugin_manifest(root_dir, "../secret.json")` or `load_plugin_manifest(root_dir, "sub/../../secret.json")` is called
- **THEN** it raises `ValueError` and does not read the file.

#### Scenario: Reject absolute paths
- **GIVEN** a valid manifest file at an absolute path `<HOST_PATH> (or even an absolute path pointing inside `root_dir`)
- **WHEN** `load_plugin_manifest(root_dir, str(abs_path))` is called
- **THEN** it raises `ValueError`.

#### Scenario: Reject symlinks escaping `root_dir`
- **GIVEN** a symlink inside `root_dir` pointing to a file or directory outside `root_dir`
- **WHEN** `load_plugin_manifest(root_dir, "escape_link.json")` is called
- **THEN** canonicalization detects the escape and raises `ValueError`.

#### Scenario: Allow symlinks whose canonical target stays within `root_dir`
- **GIVEN** a valid manifest at `root_dir/real/manifest.json` and a symlink `root_dir/alias.json -> real/manifest.json`
- **WHEN** `load_plugin_manifest(root_dir, "alias.json")` is called
- **THEN** canonicalization confirms the target stays within `root_dir` and returns the validated `PluginManifest`.

#### Scenario: Enforce `max_bytes` ceiling before parsing
- **GIVEN** a manifest file of 200 bytes inside `root_dir`
- **WHEN** `load_plugin_manifest(root_dir, "manifest.json", max_bytes=100)` is called
- **THEN** it raises `ValueError` before attempting JSON validation.

#### Scenario: Reject invalid `max_bytes` parameter values
- **GIVEN** a valid `root_dir` and `relative_path`
- **WHEN** `load_plugin_manifest` is called with `max_bytes=0`, `max_bytes=-1`, `max_bytes=1_048_577`, or `max_bytes=True`
- **THEN** it raises `ValueError`.

#### Scenario: Direct `model_validate_json` without `json.loads`
- **GIVEN** the implementation of `src/artifact_loader/loader.py`
- **WHEN** `load_plugin_manifest` parses a valid manifest
- **THEN** it invokes `PluginManifest.model_validate_json` directly on the bounded raw bytes without importing or calling `json.loads`.

---

## 6. Non-Functional & Governance Constraints
- **No `json.loads`**: `src/artifact_loader/loader.py` must not use `json.loads` or build untyped `dict` intermediates.
- **No Unjailed Path Joins**: All filesystem reads must operate only on a canonicalized path verified via `resolved_target.is_relative_to(resolved_root)`.
- **Bounded Memory**: File reading must cap bytes read at `max_bytes + 1` so even files that grow concurrently or special files cannot exhaust memory before failing.
- **Type Safety**: Full Python 3.14 type annotations across `contracts.py` and `loader.py`.
