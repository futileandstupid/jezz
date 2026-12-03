# Specification: `artifact_loader`

## 1. Overview & Governance

This specification defines the `artifact_loader` Python 3.14 package for safely loading and strictly validating plugin manifest JSON artifacts confined within a trusted root directory.

### Package Layout

- `src/artifact_loader/__init__.py` — Package exports (`PluginManifest`, `load_plugin_manifest`).
- `src/artifact_loader/contracts.py` — Strict Pydantic v2 data model (`PluginManifest`).
- `src/artifact_loader/loader.py` — Containment-enforced, byte-bounded manifest loader (`load_plugin_manifest`).
- `tests/test_artifact_loader.py` — Comprehensive `pytest` verification suite covering normal flows, boundary values, schema strictness, and security containment.

### Constitutional Alignment

- **Article I (Specification Primacy):** Exact package paths, class names, field names, types, and function signatures are preserved verbatim.
- **Article II (Type Safety & Data Modeling):** Python 3.14 explicit type annotations and `pydantic.BaseModel` with strict configuration.
- **Article IV (Security & Input Containment):** Canonical filesystem path containment blocking `../` escapes, outside absolute paths, and symlink escapes; strict JSON rejection of extra or malformed fields.
- **Article V (Fault Handling & Bounded Execution):** Descriptive `ValueError` (including `pydantic.ValidationError`, which inherits from `ValueError`) on invalid inputs and bounded byte reading prior to parsing, with no swallowed exceptions.
- **Article VII (Verification):** Unit tests in `tests/test_artifact_loader.py` covering nominal and edge/adversarial scenarios.

---

## 2. Public API & Exact Signatures

### `src/artifact_loader/contracts.py`

```python
from pydantic import BaseModel, ConfigDict, Field
from typing import Annotated

class PluginManifest(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        allow_inf_nan=False,
        frozen=True,
    )

    plugin_id: str  # min_length=1, max_length=64
    version_major: int  # ge=0, le=100 (strict int; no bool/str coercion)
    timeout_ms: int  # ge=1, le=60_000 (strict int; no bool/str coercion)
    entrypoints: tuple[Annotated[str, Field(min_length=1, max_length=128)], ...]  # min_length=1, max_length=16
```

> **Note on JSON array deserialization with `strict=True`:** In Pydantic v2, `PluginManifest.model_validate_json(...)` natively accepts JSON arrays for `tuple[str, ...]` even when `strict=True`, while still rejecting booleans and numeric strings for `int` fields and rejecting non-string items.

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

---

## 3. User Stories

### US-1: Strict Plugin Manifest Contract
**As a** platform security engineer,
**I want** `PluginManifest` to enforce strict schema validation with explicit field bounds and forbidden extra keys,
**so that** malformed, coerced, or unexpected JSON fields cannot silently alter plugin runtime behavior.

### US-2: Contained Filesystem Loading
**As a** plugin host maintainer,
**I want** `load_plugin_manifest` to canonicalize target paths and reject `../` traversals, outside absolute paths, and symlinks escaping `root_dir`,
**so that** untrusted manifest paths cannot read arbitrary files outside the trusted plugin directory.

### US-3: Bounded Memory & Direct JSON Validation
**As a** reliability engineer,
**I want** `load_plugin_manifest` to enforce a `max_bytes` read ceiling (`1..1_048_576`) before parsing and validate directly via `PluginManifest.model_validate_json` without `json.loads`,
**so that** oversized payloads cannot exhaust memory and JSON parsing adheres directly to Pydantic's strict validator.

---

## 4. Requirements (EARS)

### Schema & Strictness (`contracts.py`)

- **REQ-001 (Strict Model Configuration):** THE SYSTEM SHALL define `PluginManifest(BaseModel)` in `src/artifact_loader/contracts.py` configured to forbid extra keys (`extra="forbid"`), forbid type coercion such as `bool` or `str` to `int` (`strict=True`), and forbid non-finite numbers (`allow_inf_nan=False`).
- **REQ-002 (`plugin_id` Constraints):** WHEN validating `PluginManifest.plugin_id`, THE SYSTEM SHALL require a `str` with length in `1..64` (inclusive) and reject empty strings, strings exceeding 64 characters, or non-string values.
- **REQ-003 (`version_major` Constraints):** WHEN validating `PluginManifest.version_major`, THE SYSTEM SHALL require an `int` in `0..100` (inclusive) and reject booleans (`true`/`false`), stringified integers (e.g., `"1"`), floats (e.g., `1.0`), `NaN`/`Infinity`, or out-of-range integers.
- **REQ-004 (`timeout_ms` Constraints):** WHEN validating `PluginManifest.timeout_ms`, THE SYSTEM SHALL require an `int` in `1..60_000` (inclusive) and reject booleans, stringified integers, floats, `NaN`/`Infinity`, or out-of-range integers.
- **REQ-005 (`entrypoints` Constraints):** WHEN validating `PluginManifest.entrypoints`, THE SYSTEM SHALL require a `tuple[str, ...]` containing between `1` and `16` (inclusive) non-empty `str` items, where each item has length in `1..128` (inclusive).

### Loader Inputs & Path Containment (`loader.py`)

- **REQ-006 (`max_bytes` Validation):** WHEN `load_plugin_manifest` is called with `max_bytes`, THE SYSTEM SHALL verify that `max_bytes` is a strict `int` (not `bool`) within `1..1_048_576` (inclusive); IF `max_bytes` is invalid or out of range, THEN THE SYSTEM SHALL raise `ValueError`.
- **REQ-007 (`root_dir` Validation):** WHEN `load_plugin_manifest` is called with `root_dir`, THE SYSTEM SHALL canonicalize `root_dir` via `Path.resolve()` and verify it exists and is a directory; IF `root_dir` does not exist or is not a directory, THEN THE SYSTEM SHALL raise `ValueError`.
- **REQ-008 (Relative Path & Traversal Containment):** WHEN `load_plugin_manifest` resolves `relative_path` against `root_dir`, THE SYSTEM SHALL reject empty paths, paths containing NUL bytes, outside absolute paths, `../` traversal escapes, and symlinks whose canonical target resolves outside the canonical `root_dir` by raising `ValueError`.
- **REQ-009 (Regular File Enforcement):** WHEN the canonical target path is verified to lie within canonical `root_dir`, THE SYSTEM SHALL verify that the target exists and is a regular file (not a directory); IF not, THEN THE SYSTEM SHALL raise `ValueError`.

### Bounded Reading & Direct Validation (`loader.py`)

- **REQ-010 (Pre-Parse Byte Ceiling):** WHEN reading the manifest file, THE SYSTEM SHALL enforce the `max_bytes` ceiling before JSON parsing by reading at most `max_bytes + 1` bytes from the opened file handle; IF the read payload exceeds `max_bytes`, THEN THE SYSTEM SHALL raise `ValueError` without invoking `PluginManifest.model_validate_json`.
- **REQ-011 (Direct Pydantic JSON Validation):** WHEN the file payload is within `max_bytes`, THE SYSTEM SHALL validate the raw bytes directly via `PluginManifest.model_validate_json(...)` and SHALL NOT call `json.loads`.
- **REQ-012 (Descriptive Fault Handling):** WHEN any path, size, or schema validation fails, THE SYSTEM SHALL raise a descriptive `ValueError` (or `pydantic.ValidationError`, which is a subclass of `ValueError`) and SHALL NOT silently swallow exceptions.

---

## 5. Acceptance Scenarios

#### Scenario: Load valid plugin manifest from nested path
- **GIVEN** a `root_dir` containing `plugins/alpha/manifest.json` with valid JSON `{"plugin_id": "alpha", "version_major": 0, "timeout_ms": 1, "entrypoints": ["alpha:main"]}`
- **WHEN** `load_plugin_manifest(root_dir, "plugins/alpha/manifest.json")` is called
- **THEN** it returns a `PluginManifest` instance with `plugin_id == "alpha"`, `version_major == 0`, `timeout_ms == 1`, and `entrypoints == ("alpha:main",)`.

#### Scenario: Accept exact upper boundary values
- **GIVEN** a valid manifest JSON with `len(plugin_id) == 64`, `version_major == 100`, `timeout_ms == 60_000`, and `entrypoints` containing 16 strings each of length 128
- **WHEN** `load_plugin_manifest(root_dir, "max_bounds.json")` is called
- **THEN** it returns a valid `PluginManifest` matching all boundary values.

#### Scenario: Reject extra unknown keys in manifest JSON
- **GIVEN** a manifest JSON containing an unexpected field `"extra_key": "unexpected"`
- **WHEN** `load_plugin_manifest(root_dir, "extra.json")` is called
- **THEN** `PluginManifest.model_validate_json` raises `ValidationError` (a `ValueError`).

#### Scenario: Reject boolean and string coercion for integer fields
- **GIVEN** manifest JSON files where `version_major` is `true` or `"1"`, or `timeout_ms` is `false` or `"500"`
- **WHEN** `load_plugin_manifest` is called on each file
- **THEN** each call raises `ValidationError`.

#### Scenario: Reject non-finite numbers and malformed JSON
- **GIVEN** manifest JSON files containing `NaN`, `Infinity`, `-Infinity`, or truncated/invalid JSON syntax
- **WHEN** `load_plugin_manifest` is called on each file
- **THEN** each call raises `ValidationError`.

#### Scenario: Reject out-of-range fields and invalid entrypoints
- **GIVEN** manifest JSON files violating any of: `plugin_id == ""`, `len(plugin_id) == 65`, `version_major == -1`, `version_major == 101`, `timeout_ms == 0`, `timeout_ms == 60_001`, `entrypoints == []`, `len(entrypoints) == 17`, an entrypoint `""`, or an entrypoint of length 129
- **WHEN** `load_plugin_manifest` is called on each file
- **THEN** each call raises `ValidationError`.

#### Scenario: Reject parent-directory traversal (`../`) escape
- **GIVEN** a valid manifest file located outside `root_dir` (e.g., `root_dir.parent / "secret.json"`)
- **WHEN** `load_plugin_manifest(root_dir, "../secret.json")` is called
- **THEN** the loader raises `ValueError` indicating a path containment violation.

#### Scenario: Reject outside absolute path
- **GIVEN** a valid manifest file at an absolute path outside `root_dir`
- **WHEN** `load_plugin_manifest(root_dir, str(outside_file))` is called
- **THEN** the loader raises `ValueError` indicating a path containment violation.

#### Scenario: Reject symlink escaping `root_dir`
- **GIVEN** a symlink inside `root_dir` (`root_dir / "link.json"`) pointing to a valid manifest file outside `root_dir`
- **WHEN** `load_plugin_manifest(root_dir, "link.json")` is called
- **THEN** the loader canonicalizes the path, detects the escape outside `root_dir`, and raises `ValueError`.

#### Scenario: Allow internal symlink staying within `root_dir`
- **GIVEN** a symlink inside `root_dir` (`root_dir / "current.json"`) pointing to `root_dir / "v1" / "manifest.json"`
- **WHEN** `load_plugin_manifest(root_dir, "current.json")` is called
- **THEN** the canonical path remains inside `root_dir` and the loader returns the validated `PluginManifest`.

#### Scenario: Enforce `max_bytes` read ceiling before parsing
- **GIVEN** a file whose byte size is `max_bytes + 1` (e.g., 129 bytes with `max_bytes=128`)
- **WHEN** `load_plugin_manifest(root_dir, "oversized.json", max_bytes=128)` is called
- **THEN** the loader raises `ValueError` before calling `PluginManifest.model_validate_json`.

#### Scenario: Reject invalid `max_bytes` parameter values
- **GIVEN** `max_bytes` values `0`, `-10`, `1_048_577`, or `True`
- **WHEN** `load_plugin_manifest(root_dir, "manifest.json", max_bytes=...)` is called
- **THEN** the loader raises `ValueError`.

#### Scenario: Validate directly via `PluginManifest.model_validate_json` without `json.loads`
- **GIVEN** a valid manifest file and `json.loads` monkeypatched to raise `AssertionError`
- **WHEN** `load_plugin_manifest(root_dir, "manifest.json")` is called
- **THEN** the loader succeeds without invoking `json.loads`.

---

## 6. Verification Requirements

- `tests/test_artifact_loader.py` SHALL exercise all acceptance scenarios above using `pytest` and `tmp_path`.
- Tests SHALL verify both `contracts.py` direct validation and `loader.py` end-to-end containment, byte ceiling, and non-usage of `json.loads`.
