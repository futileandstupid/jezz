# Specification: `artifact_loader` Plugin Manifest Loader

## 1. Overview

The `artifact_loader` package provides a secure, strictly validated loader for plugin manifest JSON artifacts stored within a trusted root directory. It enforces path confinement against directory traversal and symlink escapes, enforces a bounded byte-read ceiling prior to JSON parsing, and validates manifest payloads directly via Pydantic v2's `model_validate_json` without intermediate `json.loads` deserialization.

### Target Layout & Exact Public Surface

- Package root: `src/artifact_loader/`
  - `src/artifact_loader/contracts.py`
  - `src/artifact_loader/loader.py`
- Test suite: `tests/test_artifact_loader.py`
- Target runtime: Python 3.14 with explicit type annotations and Pydantic v2 (`pydantic.BaseModel`).

### Exact Public Signatures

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

---

## 2. User Stories

### US-1: Strict Plugin Manifest Schema Contract
As a platform engineer, I want a strictly typed `PluginManifest` Pydantic model that forbids extra keys, type coercion (such as booleans or strings coerced to integers), and `Inf`/`NaN` values, so that malformed or ambiguous plugin metadata is deterministically rejected at the boundary.

### US-2: Path-Confined Manifest Loading
As a security engineer, I want `load_plugin_manifest` to canonicalize both `root_dir` and the target path and reject `../` traversal, absolute paths outside `root_dir`, and symlinks resolving outside `root_dir`, so that untrusted manifest paths cannot read arbitrary host files.

### US-3: Bounded Memory & Direct JSON Validation
As a runtime reliability engineer, I want `load_plugin_manifest` to enforce a configurable `max_bytes` ceiling (`1..1_048_576`, default `65_536`) before parsing and validate bytes directly via `PluginManifest.model_validate_json` without calling `json.loads`, so that oversized payloads cannot exhaust memory and validation remains single-pass and strict.

### US-4: Comprehensive Verification Suite
As a maintainer, I want `tests/test_artifact_loader.py` to test valid manifests, boundary values, strict schema rejections, path/symlink escape attempts, and byte-limit enforcement, so that security and contract regressions are caught automatically via `pytest`.

---

## 3. EARS Functional & Security Requirements

### 3.1 `PluginManifest` Contract (`src/artifact_loader/contracts.py`)

- **REQ-CONTRACT-01**: THE SYSTEM SHALL define `PluginManifest(BaseModel)` in `src/artifact_loader/contracts.py` configured with `extra="forbid"`, `strict=True`, and `allow_inf_nan=False`.
- **REQ-CONTRACT-02**: WHEN `plugin_id` is validated, THE SYSTEM SHALL require a `str` with character length between `1` and `64` inclusive, and reject non-strings, empty strings, or strings longer than `64` characters.
- **REQ-CONTRACT-03**: WHEN `version_major` is validated, THE SYSTEM SHALL require an `int` in the inclusive range `0..100`, and reject booleans (`true`/`false`), numeric strings (e.g., `"1"`), floats (e.g., `1.0`), `NaN`/`Inf`, or out-of-range integers.
- **REQ-CONTRACT-04**: WHEN `timeout_ms` is validated, THE SYSTEM SHALL require an `int` in the inclusive range `1..60_000`, and reject booleans, strings, floats, `NaN`/`Inf`, zero, negative integers, or integers greater than `60_000`.
- **REQ-CONTRACT-05**: WHEN `entrypoints` is validated, THE SYSTEM SHALL require `tuple[str, ...]` containing between `1` and `16` items inclusive, where every item is a non-empty `str` with character length between `1` and `128` inclusive.
- **REQ-CONTRACT-06**: WHEN an input payload contains any unknown/undeclared field, THE SYSTEM SHALL reject it with a Pydantic `ValidationError` (which subclasses `ValueError`).

### 3.2 `load_plugin_manifest` Loader (`src/artifact_loader/loader.py`)

- **REQ-LOADER-01**: THE SYSTEM SHALL expose `load_plugin_manifest(root_dir: Path, relative_path: str, *, max_bytes: int = 65_536) -> PluginManifest` in `src/artifact_loader/loader.py`.
- **REQ-LOADER-02**: WHEN `max_bytes` is not an `int` (or is a `bool`) or falls outside `1..1_048_576` inclusive, THE SYSTEM SHALL raise a descriptive `ValueError` before accessing the filesystem.
- **REQ-LOADER-03**: WHEN `root_dir` does not exist or is not a directory, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-LOADER-04**: WHEN `relative_path` is empty, contains null bytes, or is an absolute path outside `root_dir` (or any absolute path rejected by containment policy), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-LOADER-05**: WHEN resolving `(root_dir / relative_path)` via canonicalization (`Path.resolve()`), THE SYSTEM SHALL verify that the resolved target path is strictly contained within the canonicalized `root_dir` (blocking `../` traversal escapes and symlink targets resolving outside `root_dir`); IF the resolved path escapes `root_dir`, THEN THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-LOADER-06**: WHEN the resolved target path does not exist or is not a regular file (e.g., it is a directory), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-LOADER-07**: WHEN reading the manifest file, THE SYSTEM SHALL enforce the `max_bytes` ceiling BEFORE JSON parsing by reading at most `max_bytes + 1` bytes from the opened file handle; IF the file exceeds `max_bytes` bytes, THEN THE SYSTEM SHALL raise a descriptive `ValueError` without invoking `PluginManifest.model_validate_json`.
- **REQ-LOADER-08**: WHEN the file payload is within `max_bytes`, THE SYSTEM SHALL validate the raw bytes (or decoded UTF-8 text) directly via `PluginManifest.model_validate_json(...)` and SHALL NOT call `json.loads` anywhere in the loading or validation path.
- **REQ-LOADER-09**: WHEN the file contains invalid JSON, non-UTF-8 bytes, or schema-violating fields, THE SYSTEM SHALL raise a descriptive `ValueError` (including Pydantic `ValidationError`) and SHALL NOT silently swallow exceptions.

### 3.3 Verification (`tests/test_artifact_loader.py`)

- **REQ-TEST-01**: THE SYSTEM SHALL provide `pytest` unit tests in `tests/test_artifact_loader.py` verifying valid manifest loading, boundary values for all fields and `max_bytes`, strict schema rejection (extra keys, bool/str coercion, inf/nan, out-of-range lengths/integers), path traversal (`../`), outside absolute paths, symlink escapes, oversized file rejection before parsing, and direct `model_validate_json` usage without `json.loads`.

---

## 4. Acceptance Scenarios

#### Scenario: Load a valid plugin manifest within `root_dir`
- **GIVEN** a trusted directory `root_dir` containing `plugins/sample/manifest.json` with valid JSON `{"plugin_id": "acme-auth", "version_major": 1, "timeout_ms": 5000, "entrypoints": ["acme.auth:main"]}`
- **WHEN** `load_plugin_manifest(root_dir, "plugins/sample/manifest.json")` is called
- **THEN** the function returns a `PluginManifest` instance with `plugin_id == "acme-auth"`, `version_major == 1`, `timeout_ms == 5000`, and `entrypoints == ("acme.auth:main",)`.

#### Scenario: Accept exact inclusive boundary values
- **GIVEN** a manifest with `plugin_id` of length 1 (or 64), `version_major` of 0 (or 100), `timeout_ms` of 1 (or 60_000), and `entrypoints` containing 1 (or 16) strings each of length 1 (or 128)
- **WHEN** validated via `PluginManifest.model_validate_json` or `load_plugin_manifest` with `max_bytes` equal to exact payload byte length (within `1..1_048_576`)
- **THEN** validation succeeds and returns a valid `PluginManifest`.

#### Scenario: Reject extra keys in manifest JSON
- **GIVEN** a manifest JSON containing an undeclared key `"unexpected": true`
- **WHEN** `load_plugin_manifest` validates the file
- **THEN** a `ValidationError` (subclass of `ValueError`) is raised indicating extra inputs are not permitted.

#### Scenario: Reject bool and string coercion under strict mode
- **GIVEN** a manifest JSON where `version_major` is `true` or `"1"`, or `timeout_ms` is `false` or `"5000"`, or `plugin_id` is `123`
- **WHEN** `PluginManifest.model_validate_json` or `load_plugin_manifest` is called
- **THEN** a `ValidationError` is raised without coercing booleans, strings, or numbers across types.

#### Scenario: Reject `NaN` and `Infinity` JSON tokens
- **GIVEN** a manifest JSON containing `NaN` or `Infinity` (e.g., `"timeout_ms": NaN` or `"version_major": Infinity`)
- **WHEN** `PluginManifest.model_validate_json` or `load_plugin_manifest` is called
- **THEN** a `ValidationError` is raised.

#### Scenario: Reject out-of-range field values and invalid entrypoints
- **GIVEN** a manifest JSON violating any constraint (`plugin_id` empty or 65 chars; `version_major` -1 or 101; `timeout_ms` 0 or 60_001; `entrypoints` empty, 17 items, containing `""`, or containing a 129-char string)
- **WHEN** `PluginManifest.model_validate_json` is called
- **THEN** a `ValidationError` is raised.

#### Scenario: Reject `../` directory traversal escape
- **GIVEN** a valid JSON file located outside `root_dir` at `root_dir.parent / "secret.json"`
- **WHEN** `load_plugin_manifest(root_dir, "../secret.json")` is called
- **THEN** `ValueError` is raised and the outside file is not loaded.

#### Scenario: Reject outside absolute path
- **GIVEN** a valid JSON file located at an absolute path `outside_file` not contained in `root_dir`
- **WHEN** `load_plugin_manifest(root_dir, str(outside_file))` is called
- **THEN** `ValueError` is raised.

#### Scenario: Reject symlink escaping `root_dir`
- **GIVEN** a symlink `root_dir / "link.json"` pointing to a file outside `root_dir`
- **WHEN** `load_plugin_manifest(root_dir, "link.json")` is called
- **THEN** `ValueError` is raised after canonicalization detects that the resolved target escapes `root_dir`.

#### Scenario: Allow symlink staying within `root_dir`
- **GIVEN** a valid manifest at `root_dir / "real/manifest.json"` and a symlink `root_dir / "alias.json"` pointing to `root_dir / "real/manifest.json"`
- **WHEN** `load_plugin_manifest(root_dir, "alias.json")` is called
- **THEN** the resolved path remains within `root_dir` and the function returns the validated `PluginManifest`.

#### Scenario: Reject invalid `max_bytes` argument
- **GIVEN** `max_bytes` set to `0`, `-1`, `1_048_577`, or `True`
- **WHEN** `load_plugin_manifest(root_dir, "manifest.json", max_bytes=...)` is called
- **THEN** `ValueError` is raised.

#### Scenario: Enforce `max_bytes` ceiling before JSON parsing
- **GIVEN** a file inside `root_dir` whose size is `max_bytes + 1` bytes (even if invalid or valid JSON)
- **WHEN** `load_plugin_manifest(root_dir, "large.json", max_bytes=max_bytes)` is called
- **THEN** `ValueError` is raised before `PluginManifest.model_validate_json` is invoked.

#### Scenario: Direct `model_validate_json` validation without `json.loads`
- **GIVEN** a valid manifest file inside `root_dir` and `json.loads` monkeypatched to fail if called
- **WHEN** `load_plugin_manifest(root_dir, "manifest.json")` is called
- **THEN** the function succeeds by validating directly via `PluginManifest.model_validate_json` without invoking `json.loads`.
