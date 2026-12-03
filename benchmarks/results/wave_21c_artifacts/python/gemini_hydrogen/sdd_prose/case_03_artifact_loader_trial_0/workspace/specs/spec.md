# Specification: `artifact_loader`

## 1. Overview
The `artifact_loader` package provides a secure, strictly typed loader for plugin manifest JSON artifacts. It confines all filesystem access within a trusted `root_dir`, enforces a bounded byte-read ceiling prior to parsing, and validates manifest payloads directly via Pydantic v2 JSON validation without intermediate `json.loads` calls.

## 2. Package & Public Interface Signatures

Target runtime: Python 3.14.

### `src/artifact_loader/contracts.py`
```python
from pydantic import BaseModel

class PluginManifest(BaseModel):
    plugin_id: str
    version_major: int
    timeout_ms: int
    entrypoints: tuple[str, ...]
```

**Model Configuration & Field Constraints:**
- `model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)`
- `plugin_id: str`: length `1..64`
- `version_major: int`: integer in range `0..100` (strict `int`, no `bool` or `str` coercion)
- `timeout_ms: int`: integer in range `1..60_000` (strict `int`, no `bool` or `str` coercion)
- `entrypoints: tuple[str, ...]`: tuple of `1..16` items, where each item is a non-empty `str` with length `1..128`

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

### `tests/test_artifact_loader.py`
- `pytest` unit test suite covering valid manifest loading, strict schema constraints, path traversal and symlink escape rejection, `max_bytes` bounds and payload size ceiling enforcement, and malformed JSON handling.

---

## 3. User Stories

### Story 1: Strict Manifest Contract Validation
As a platform maintainer, I want `PluginManifest` to enforce strict JSON schema and type boundaries, so that malformed, coerced, or unexpected manifest fields are rejected before plugin execution.

### Story 2: Confined Filesystem Loading
As a security engineer, I want `load_plugin_manifest` to canonicalize paths and block directory traversal, outside absolute paths, and escaping symlinks, so that untrusted manifest paths cannot read files outside `root_dir`.

### Story 3: Bounded Read & Direct JSON Validation
As a runtime reliability engineer, I want `load_plugin_manifest` to enforce a `max_bytes` read ceiling before parsing and validate directly with `PluginManifest.model_validate_json`, so that oversized or malformed files cannot exhaust memory or bypass strict validation.

---

## 4. EARS Requirements

### Contract & Schema (`contracts.py`)
- **REQ-01 (Strict Schema):** WHEN validating a `PluginManifest`, THE SYSTEM SHALL forbid extra keys (`extra="forbid"`), forbid `bool` and `str` coercion into `int` (`strict=True`), and forbid `Inf`/`NaN` values (`allow_inf_nan=False`).
- **REQ-02 (Field Bounds):** WHEN validating `PluginManifest` fields, THE SYSTEM SHALL require `plugin_id` length in `1..64`, `version_major` in `0..100`, `timeout_ms` in `1..60_000`, and `entrypoints` to contain `1..16` strings each with length `1..128`.

### Path Containment (`loader.py`)
- **REQ-03 (Root Validation):** WHEN `root_dir` does not exist or is not a directory, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-04 (Path Containment):** WHEN `relative_path` is empty, is an absolute path, contains `../` traversal escaping `root_dir`, or resolves (including via symlinks) outside the canonicalized `root_dir`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-05 (Regular File Check):** WHEN the canonicalized target path does not exist or is not a regular file, THE SYSTEM SHALL raise a descriptive `ValueError`.

### Bounded Read & Parsing (`loader.py`)
- **REQ-06 (`max_bytes` Bounds):** WHEN `max_bytes` is not a strict `int` or is outside `1..1_048_576`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-07 (Read Ceiling):** WHEN reading the target file, THE SYSTEM SHALL enforce the `max_bytes` ceiling before JSON parsing and raise a descriptive `ValueError` if the file exceeds `max_bytes` bytes.
- **REQ-08 (Direct JSON Validation):** WHEN parsing the bounded raw bytes, THE SYSTEM SHALL validate directly using `PluginManifest.model_validate_json` without calling `json.loads`, and raise `ValueError` (or `pydantic.ValidationError`, a subclass of `ValueError`) on invalid UTF-8, malformed JSON, or schema violations.

---

## 5. Acceptance Scenarios

#### Scenario: Load a valid plugin manifest within `root_dir`
- **GIVEN** a `root_dir` containing `plugins/sample/manifest.json` with valid JSON `{"plugin_id": "sample-plugin", "version_major": 1, "timeout_ms": 5000, "entrypoints": ["sample:run"]}`
- **WHEN** `load_plugin_manifest(root_dir, "plugins/sample/manifest.json")` is called
- **THEN** it returns a `PluginManifest` instance with `entrypoints == ("sample:run",)` and exact matching field values.

#### Scenario: Reject extra keys and type coercion in `PluginManifest`
- **GIVEN** a manifest JSON containing an unknown key `"extra": 1` or boolean/string coercion such as `"version_major": true` or `"timeout_ms": "1000"`
- **WHEN** `PluginManifest.model_validate_json` or `load_plugin_manifest` is called
- **THEN** a `ValidationError` (`ValueError`) is raised.

#### Scenario: Reject `Inf`/`NaN` and out-of-range field values
- **GIVEN** a manifest JSON with `NaN`, `plugin_id` of length 0 or 65, `version_major` of `-1` or `101`, `timeout_ms` of `0` or `60_001`, or `entrypoints` empty / >16 items / item >128 chars
- **WHEN** `PluginManifest.model_validate_json` is called
- **THEN** a `ValidationError` (`ValueError`) is raised.

#### Scenario: Reject `../` traversal and outside absolute paths
- **GIVEN** a valid `root_dir` and a `relative_path` of `"../secret.json"` or an absolute path outside `root_dir` such as `"/etc/passwd"`
- **WHEN** `load_plugin_manifest(root_dir, relative_path)` is called
- **THEN** a `ValueError` is raised without reading the target file.

#### Scenario: Reject symlinks escaping `root_dir`
- **GIVEN** a symlink inside `root_dir` pointing to a valid JSON file outside `root_dir`
- **WHEN** `load_plugin_manifest(root_dir, symlink_relative_path)` is called
- **THEN** a `ValueError` is raised.

#### Scenario: Enforce `max_bytes` bounds and read ceiling before parsing
- **GIVEN** a manifest file inside `root_dir` whose size is `max_bytes + 1` bytes, or a `max_bytes` argument outside `1..1_048_576`
- **WHEN** `load_plugin_manifest(root_dir, relative_path, max_bytes=...)` is called
- **THEN** a `ValueError` is raised prior to JSON parsing.
