# Specification: `artifact_loader`

## 1. Overview & Governance

This specification defines the `artifact_loader` Python 3.14 package, providing strict schema validation for plugin manifests and secure, bounded filesystem loading confined to a trusted root directory.

### Target Package Layout
- `src/artifact_loader/__init__.py`
- `src/artifact_loader/contracts.py`
- `src/artifact_loader/loader.py`
- `tests/test_artifact_loader.py`

### Constitutional Alignment
- **Article I (Specification Primacy):** Exact package paths, class names, field names, types, bounds, and function signatures defined in this document are authoritative.
- **Article II (Type Safety & Data Modeling):** Python 3.14 with explicit type annotations and `pydantic.BaseModel` strict schema modeling.
- **Article III (Exact Integer Arithmetic):** All integer bounds and byte-size ceilings use exact `int` comparisons (rejecting `bool` and `float`).
- **Article IV (Security & Input Containment):** Filesystem access is strictly confined to `root_dir`, rejecting `../` traversals, outside absolute paths, and symlink escapes; unexpected or malformed JSON fields are rejected.
- **Article V (Fault Handling & Bounded Execution):** Descriptive exceptions (`ValueError` / `pydantic.ValidationError` / `FileNotFoundError`) are raised without swallowing errors; file reads are strictly bounded by `max_bytes` before JSON parsing.
- **Article VI (Cohesion & Clean Control Flow):** Contracts reside in `contracts.py` and filesystem/loading logic resides in `loader.py`.
- **Article VII (Verification):** Complete `pytest` unit test coverage in `tests/test_artifact_loader.py`.

---

## 2. Public API & Signatures

### 2.1 `src/artifact_loader/contracts.py`

```python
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
    entrypoints: tuple[str, ...] = Field(min_length=1, max_length=16)
```

- Each element of `entrypoints` MUST be a `str` with `min_length=1` and `max_length=128` (e.g., `tuple[Annotated[str, StringConstraints(min_length=1, max_length=128)], ...]`).
- Strict mode MUST reject `bool` values (e.g., `true`/`false`) and `str` values (e.g., `"10"`) for integer fields, and non-string values for string fields.
- `extra="forbid"` MUST reject any unknown top-level keys.
- `allow_inf_nan=False` MUST reject `NaN`, `Infinity`, and `-Infinity`.

### 2.2 `src/artifact_loader/loader.py`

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

- `root_dir`: Trusted base directory containing plugin manifests.
- `relative_path`: Relative path to the manifest JSON file within `root_dir`.
- `max_bytes`: Keyword-only integer byte ceiling in `1..1_048_576` (default `65_536`).
- Parsing MUST call `PluginManifest.model_validate_json(...)` directly without calling `json.loads`.

---

## 3. Persona User Stories

### US-1: Strict Plugin Manifest Contract
As a **platform engineer**, I want plugin manifests modeled by a strict `PluginManifest` Pydantic model so that malformed payloads, unexpected keys, implicit type coercions (`bool`/`str` to `int`), and `inf`/`nan` values are rejected deterministically.

### US-2: Root-Confined Filesystem Loading
As a **security engineer**, I want `load_plugin_manifest` to canonicalize paths and confine file reads strictly inside `root_dir` so that `../` path traversals, outside absolute paths, and symlink escapes cannot expose files outside the trusted root.

### US-3: Bounded Memory & Direct JSON Validation
As a **runtime reliability engineer**, I want `load_plugin_manifest` to enforce a `max_bytes` read ceiling before parsing and validate directly via `PluginManifest.model_validate_json` without `json.loads` so that oversized artifacts cannot exhaust memory and validation happens in a single strict pass.

### US-4: Automated Verification
As a **maintainer**, I want a `pytest` test suite in `tests/test_artifact_loader.py` covering nominal flows, boundary values, schema rejections, path escapes, symlink escapes, and byte-limit enforcement so that regressions are caught automatically.

---

## 4. EARS Requirements

### 4.1 Schema Validation (`PluginManifest`)
- **REQ-01:** WHEN a valid JSON payload matching all `PluginManifest` fields and bounds is validated via `PluginManifest.model_validate_json`, THE SYSTEM SHALL return a `PluginManifest` instance with exact typed field values (`str`, `int`, `tuple[str, ...]`).
- **REQ-02:** WHEN a payload contains any field not defined on `PluginManifest`, THE SYSTEM SHALL reject the payload with `pydantic.ValidationError`.
- **REQ-03:** WHEN a payload supplies a `bool`, `str`, or `float` for `version_major` or `timeout_ms`, or supplies a non-`str` for `plugin_id` or any `entrypoints` element, THE SYSTEM SHALL reject the payload with `pydantic.ValidationError` without type coercion.
- **REQ-04:** WHEN a payload contains `NaN`, `Infinity`, or `-Infinity`, THE SYSTEM SHALL reject the payload with `pydantic.ValidationError`.
- **REQ-05:** WHEN `plugin_id` has length `< 1` or `> 64`, THE SYSTEM SHALL reject the payload with `pydantic.ValidationError`.
- **REQ-06:** WHEN `version_major` is `< 0` or `> 100`, THE SYSTEM SHALL reject the payload with `pydantic.ValidationError`.
- **REQ-07:** WHEN `timeout_ms` is `< 1` or `> 60_000`, THE SYSTEM SHALL reject the payload with `pydantic.ValidationError`.
- **REQ-08:** WHEN `entrypoints` has `< 1` or `> 16` items, OR any item in `entrypoints` has length `< 1` or `> 128`, THE SYSTEM SHALL reject the payload with `pydantic.ValidationError`.

### 4.2 Parameter & Path Containment (`load_plugin_manifest`)
- **REQ-09:** WHEN `max_bytes` is a `bool`, not an `int`, `< 1`, or `> 1_048_576`, THE SYSTEM SHALL raise `ValueError` before accessing the filesystem.
- **REQ-10:** WHEN `root_dir` does not exist or is not a directory, THE SYSTEM SHALL raise `ValueError`.
- **REQ-11:** WHEN `relative_path` is empty, contains null bytes (`\x00`), or is an absolute path outside `root_dir` (or any absolute path), THE SYSTEM SHALL raise `ValueError`.
- **REQ-12:** WHEN `relative_path` uses `../` segments or symlink hops that canonicalize outside the resolved `root_dir`, THE SYSTEM SHALL raise `ValueError` without reading the target file.
- **REQ-13:** WHEN the canonicalized target path is inside `root_dir` and does not exist, THE SYSTEM SHALL raise `FileNotFoundError`.
- **REQ-14:** WHEN the canonicalized target path is inside `root_dir` and is not a regular file (e.g., a directory), THE SYSTEM SHALL raise `ValueError`.

### 4.3 Bounded Read & Direct Parsing
- **REQ-15:** WHEN reading a manifest file, THE SYSTEM SHALL read at most `max_bytes + 1` bytes from the file stream; IF the bytes read exceed `max_bytes`, THEN THE SYSTEM SHALL raise `ValueError` before invoking JSON validation.
- **REQ-16:** WHEN the file size is less than or equal to `max_bytes`, THE SYSTEM SHALL validate the raw bytes directly via `PluginManifest.model_validate_json` without calling `json.loads`.
- **REQ-17:** WHEN the file contains malformed JSON or violates `PluginManifest` constraints, THE SYSTEM SHALL raise `pydantic.ValidationError`.

---

## 5. Acceptance Scenarios

#### Scenario: Load a valid plugin manifest within root_dir
- **GIVEN** a trusted `root_dir` containing `plugins/sample/manifest.json` with valid JSON `{"plugin_id": "acme.search", "version_major": 2, "timeout_ms": 5000, "entrypoints": ["acme.search:run"]}`
- **WHEN** `load_plugin_manifest(root_dir, "plugins/sample/manifest.json")` is called
- **THEN** it returns a `PluginManifest` instance with `plugin_id == "acme.search"`, `version_major == 2`, `timeout_ms == 5000`, and `entrypoints == ("acme.search:run",)`

#### Scenario: Accept exact boundary values on PluginManifest fields
- **GIVEN** valid JSON payloads testing minimum boundaries (`plugin_id` length 1, `version_major` 0, `timeout_ms` 1, 1 entrypoint of length 1) and maximum boundaries (`plugin_id` length 64, `version_major` 100, `timeout_ms` 60_000, 16 entrypoints each of length 128)
- **WHEN** `PluginManifest.model_validate_json` is called for each payload
- **THEN** both payloads succeed and return valid `PluginManifest` instances

#### Scenario: Reject extra keys in manifest JSON
- **GIVEN** a manifest JSON containing an unknown field `"unexpected": true`
- **WHEN** `load_plugin_manifest` validates the file
- **THEN** `pydantic.ValidationError` is raised

#### Scenario: Reject bool and string coercion for integer fields
- **GIVEN** manifest JSON payloads where `version_major` is `true` or `"1"`, or `timeout_ms` is `false` or `"1000"`
- **WHEN** `PluginManifest.model_validate_json` is called
- **THEN** `pydantic.ValidationError` is raised for every coerced input

#### Scenario: Reject inf and nan tokens in manifest JSON
- **GIVEN** manifest JSON payloads containing `NaN`, `Infinity`, or `-Infinity`
- **WHEN** `PluginManifest.model_validate_json` is called
- **THEN** `pydantic.ValidationError` is raised

#### Scenario: Reject out-of-bounds field values
- **GIVEN** manifest JSON payloads violating any bound (`plugin_id` empty or length 65, `version_major` -1 or 101, `timeout_ms` 0 or 60_001, `entrypoints` empty or length 17, or an entrypoint string empty or length 129)
- **WHEN** `PluginManifest.model_validate_json` is called
- **THEN** `pydantic.ValidationError` is raised

#### Scenario: Reject parent-directory traversal (`../`) escape
- **GIVEN** a file placed outside `root_dir` (e.g., `root_dir.parent / "secret.json"`)
- **WHEN** `load_plugin_manifest(root_dir, "../secret.json")` or `load_plugin_manifest(root_dir, "subdir/../../secret.json")` is called
- **THEN** `ValueError` is raised and the outside file is not loaded

#### Scenario: Reject outside absolute path
- **GIVEN** an absolute path `<HOST_PATH>` outside `root_dir`
- **WHEN** `load_plugin_manifest(root_dir, "<HOST_PATH>")` is called
- **THEN** `ValueError` is raised

#### Scenario: Reject symlink escaping root_dir
- **GIVEN** a symlink inside `root_dir` (`root_dir / "escape.json"`) pointing to a valid manifest file outside `root_dir`
- **WHEN** `load_plugin_manifest(root_dir, "escape.json")` is called
- **THEN** `ValueError` is raised

#### Scenario: Allow symlink resolving strictly inside root_dir
- **GIVEN** a symlink `root_dir / "link.json"` pointing to `root_dir / "real/manifest.json"` inside `root_dir`
- **WHEN** `load_plugin_manifest(root_dir, "link.json")` is called
- **THEN** the canonicalized path remains inside `root_dir` and returns the validated `PluginManifest`

#### Scenario: Enforce max_bytes ceiling before parsing
- **GIVEN** a file inside `root_dir` whose size is `max_bytes + 1` bytes (even if invalid or valid JSON)
- **WHEN** `load_plugin_manifest(root_dir, "large.json", max_bytes=128)` is called
- **THEN** `ValueError` is raised before `PluginManifest.model_validate_json` is invoked

#### Scenario: Reject invalid max_bytes argument
- **GIVEN** `max_bytes` values `0`, `-1`, `1_048_577`, or `True`
- **WHEN** `load_plugin_manifest(root_dir, "manifest.json", max_bytes=...)` is called
- **THEN** `ValueError` is raised

#### Scenario: Validate directly via model_validate_json without json.loads
- **GIVEN** a valid manifest file inside `root_dir` and `json.loads` monkeypatched to raise `AssertionError`
- **WHEN** `load_plugin_manifest(root_dir, "manifest.json")` is called
- **THEN** loading succeeds without invoking `json.loads`
