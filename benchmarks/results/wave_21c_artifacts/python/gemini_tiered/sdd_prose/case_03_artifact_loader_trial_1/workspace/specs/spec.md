# Specification: `artifact_loader`

## 1. Overview

The `artifact_loader` package provides a secure, strictly validated loader for plugin manifest JSON files in Python 3.14. It confines all file access to a caller-supplied trusted root directory, enforces a strict byte-size read ceiling prior to deserialization, and parses manifest payloads directly through Pydantic v2 strict JSON validation (`PluginManifest.model_validate_json`) without calling `json.loads`.

---

## 2. Package Structure & Exact Public Signatures

### 2.1 File Layout

- `src/artifact_loader/__init__.py`
- `src/artifact_loader/contracts.py`
- `src/artifact_loader/loader.py`
- `tests/test_artifact_loader.py`

### 2.2 Public Data Contract (`src/artifact_loader/contracts.py`)

```python
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from typing import Annotated

class PluginManifest(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        allow_inf_nan=False,
    )

    plugin_id: str  # length 1..64
    version_major: int  # 0..100
    timeout_ms: int  # 1..60_000
    entrypoints: tuple[str, ...]  # 1..16 items, each non-empty str with length 1..128
```

### 2.3 Public Loader API (`src/artifact_loader/loader.py`)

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

---

## 3. Persona User Stories

### US-1: Strict Manifest Schema Enforcement
As a plugin platform engineer, I want plugin manifests modeled as a strict `PluginManifest` Pydantic model, so that unknown fields, implicit type coercions (such as booleans or numeric strings), and non-finite numbers are rejected deterministically.

### US-2: Root-Confined Filesystem Loading
As a security engineer, I want `load_plugin_manifest` to canonicalize paths and confine reads strictly inside `root_dir`, so that malicious `../` traversals, outside absolute paths, and symlinks pointing outside `root_dir` cannot disclose arbitrary host files.

### US-3: Bounded Memory & Direct JSON Validation
As a runtime reliability engineer, I want `load_plugin_manifest` to enforce a configurable `max_bytes` ceiling before parsing and validate raw bytes/text directly via `PluginManifest.model_validate_json`, so that oversized artifacts cannot exhaust memory and redundant `json.loads` parsing is avoided.

### US-4: Automated Verification
As a maintainer, I want a comprehensive `pytest` test suite in `tests/test_artifact_loader.py`, so that normal manifest loading, boundary values, schema strictness, and path-containment attacks are continuously verified.

---

## 4. Requirements (EARS)

### 4.1 `PluginManifest` Contract (`src/artifact_loader/contracts.py`)

- **REQ-01 (Strict Schema Configuration):** THE SYSTEM SHALL define `PluginManifest(BaseModel)` with strict Pydantic v2 validation configured to forbid extra keys (`extra="forbid"`), forbid implicit type coercion including `bool`-to-`int` and `str`-to-`int` (`strict=True`), and forbid `NaN`/`Infinity`/`-Infinity` values (`allow_inf_nan=False`).
- **REQ-02 (`plugin_id` Constraints):** WHEN validating `plugin_id`, THE SYSTEM SHALL require a `str` with length between `1` and `64` characters inclusive.
- **REQ-03 (`version_major` Constraints):** WHEN validating `version_major`, THE SYSTEM SHALL require an exact `int` (rejecting `bool`, `float`, and `str`) with value between `0` and `100` inclusive.
- **REQ-04 (`timeout_ms` Constraints):** WHEN validating `timeout_ms`, THE SYSTEM SHALL require an exact `int` (rejecting `bool`, `float`, and `str`) with value between `1` and `60_000` inclusive.
- **REQ-05 (`entrypoints` Constraints):** WHEN validating `entrypoints`, THE SYSTEM SHALL require a `tuple[str, ...]` (accepted from a JSON array when validating JSON) containing between `1` and `16` items inclusive, where each item is a non-empty `str` with length between `1` and `128` characters inclusive.
- **REQ-06 (Unknown Fields):** IF an input payload contains any key not declared on `PluginManifest`, THEN THE SYSTEM SHALL reject the payload with a Pydantic `ValidationError` (which subclasses `ValueError`).

### 4.2 `load_plugin_manifest` Loader (`src/artifact_loader/loader.py`)

- **REQ-07 (Function Signature & Defaults):** THE SYSTEM SHALL expose `load_plugin_manifest(root_dir: Path, relative_path: str, *, max_bytes: int = 65_536) -> PluginManifest` in `src/artifact_loader/loader.py`.
- **REQ-08 (`max_bytes` Bounds Validation):** WHEN `max_bytes` is not an exact `int` (including when a `bool` is passed) or is outside the inclusive range `1..1_048_576`, THE SYSTEM SHALL raise a descriptive `ValueError` before performing any file read.
- **REQ-09 (Root Directory Validation):** WHEN `root_dir` does not exist or is not a directory, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-10 (Path Containment & Traversal Rejection):** WHEN `relative_path` is empty, contains NUL bytes (`\x00`), is an absolute path outside `root_dir`, contains `../` traversal components escaping `root_dir`, or resolves via one or more symlinks to a target outside the canonicalized `root_dir`, THE SYSTEM SHALL raise a descriptive `ValueError` and SHALL NOT read the target file.
- **REQ-11 (Regular File Check):** WHEN the canonicalized target path inside `root_dir` does not exist or is not a regular file (e.g., is a directory), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-12 (Pre-Parse Byte Ceiling):** WHEN reading the target manifest file, THE SYSTEM SHALL enforce `max_bytes` before JSON parsing by reading at most `max_bytes + 1` bytes (and/or checking file size prior to full read); IF the payload exceeds `max_bytes` bytes, THEN THE SYSTEM SHALL raise a descriptive `ValueError` without invoking `PluginManifest.model_validate_json`.
- **REQ-13 (Direct Pydantic JSON Validation):** WHEN the file payload is within `max_bytes`, THE SYSTEM SHALL validate it directly by calling `PluginManifest.model_validate_json(...)` and SHALL NOT call `json.loads` anywhere in the loader.
- **REQ-14 (Error Propagation):** WHEN `PluginManifest.model_validate_json` fails due to malformed JSON or schema violations, THE SYSTEM SHALL let the `ValidationError` (a `ValueError` subclass) propagate without silently swallowing exceptions.

### 4.3 Verification (`tests/test_artifact_loader.py`)

- **REQ-15 (Test Coverage):** THE SYSTEM SHALL provide `pytest` unit tests in `tests/test_artifact_loader.py` verifying valid manifest loading, boundary values, strict validation failures (extra keys, bool/str coercion, inf/nan, out-of-range fields), `max_bytes` bounds and oversize rejection before parsing, path-escape rejections (`../`, outside absolute paths, escaping symlinks), and direct `PluginManifest.model_validate_json` usage without `json.loads`.

---

## 5. Acceptance Scenarios

#### Scenario: Load a valid plugin manifest inside `root_dir`
- **GIVEN** a trusted directory `root_dir` containing `plugins/sample/manifest.json` with valid JSON `{"plugin_id": "alpha", "version_major": 1, "timeout_ms": 5000, "entrypoints": ["alpha.cli:main"]}`
- **WHEN** `load_plugin_manifest(root_dir, "plugins/sample/manifest.json")` is called
- **THEN** the function returns a `PluginManifest` instance with `plugin_id == "alpha"`, `version_major == 1`, `timeout_ms == 5000`, and `entrypoints == ("alpha.cli:main",)`.

#### Scenario: Accept exact boundary values for all manifest fields
- **GIVEN** a manifest JSON with `plugin_id` of length `1` and another with length `64`, `version_major` of `0` and `100`, `timeout_ms` of `1` and `60_000`, `entrypoints` of `1` item (length `1`) and `16` items (each length `128`)
- **WHEN** validated via `PluginManifest.model_validate_json` or `load_plugin_manifest`
- **THEN** validation succeeds and returns a valid `PluginManifest`.

#### Scenario: Reject extra unknown keys in manifest JSON
- **GIVEN** a manifest JSON containing all required fields plus an unexpected key `"extra_flag": true`
- **WHEN** `load_plugin_manifest` loads the file
- **THEN** a `pydantic.ValidationError` is raised rejecting the extra field.

#### Scenario: Reject boolean and string coercion for integer fields
- **GIVEN** a manifest JSON with `"version_major": true` or `"version_major": "1"` or `"timeout_ms": "1000"` or `"timeout_ms": false`
- **WHEN** validated via `PluginManifest.model_validate_json` or `load_plugin_manifest`
- **THEN** a `pydantic.ValidationError` is raised because strict mode forbids `bool` and `str` coercion.

#### Scenario: Reject `NaN` and `Infinity` values
- **GIVEN** a manifest payload containing `NaN`, `Infinity`, or `-Infinity` in a numeric field
- **WHEN** validated via `PluginManifest.model_validate_json` or `load_plugin_manifest`
- **THEN** a `pydantic.ValidationError` is raised.

#### Scenario: Reject out-of-range field values and invalid `entrypoints`
- **GIVEN** manifests violating any constraint: empty `plugin_id` or length `65`, `version_major` `< 0` or `> 100`, `timeout_ms` `< 1` or `> 60_000`, empty `entrypoints` (`[]`), `17` `entrypoints`, an empty entrypoint string `""`, or an entrypoint string of length `129`
- **WHEN** validated via `PluginManifest.model_validate_json`
- **THEN** each case raises `pydantic.ValidationError`.

#### Scenario: Reject `../` path traversal escaping `root_dir`
- **GIVEN** a valid manifest file located at `root_dir.parent / "outside.json"`
- **WHEN** `load_plugin_manifest(root_dir, "../outside.json")` is called
- **THEN** a `ValueError` is raised and the outside file is not loaded.

#### Scenario: Reject outside absolute path
- **GIVEN** a valid manifest file at an absolute path outside `root_dir`
- **WHEN** `load_plugin_manifest(root_dir, str(outside_file))` is called
- **THEN** a `ValueError` is raised and the outside file is not loaded.

#### Scenario: Reject symlink inside `root_dir` that escapes `root_dir`
- **GIVEN** a symlink `root_dir / "link.json"` pointing to a valid manifest file outside `root_dir`
- **WHEN** `load_plugin_manifest(root_dir, "link.json")` is called
- **THEN** canonicalization detects the escape and raises a `ValueError`.

#### Scenario: Reject invalid `max_bytes` argument
- **GIVEN** a valid manifest file inside `root_dir`
- **WHEN** `load_plugin_manifest` is called with `max_bytes=0`, `max_bytes=-1`, `max_bytes=1_048_577`, or `max_bytes=True`
- **THEN** a `ValueError` is raised.

#### Scenario: Enforce `max_bytes` ceiling before JSON parsing
- **GIVEN** a manifest file inside `root_dir` whose byte size is `max_bytes + 1` (e.g., 129 bytes when `max_bytes=128`)
- **WHEN** `load_plugin_manifest(root_dir, "large.json", max_bytes=128)` is called
- **THEN** a `ValueError` is raised before `PluginManifest.model_validate_json` is invoked.

#### Scenario: Validate directly via `PluginManifest.model_validate_json` without `json.loads`
- **GIVEN** a valid manifest file inside `root_dir` and a test spy/patch that fails if `json.loads` is called
- **WHEN** `load_plugin_manifest(root_dir, "manifest.json")` is called
- **THEN** `PluginManifest.model_validate_json` is invoked directly and `json.loads` is never called.
