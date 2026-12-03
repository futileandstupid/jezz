# Specification: `artifact_loader` Plugin Manifest Loader

## 1. Overview

The `artifact_loader` package provides a security-hardened, strictly typed loader for plugin manifest JSON artifacts. It confines all filesystem reads within a trusted `root_dir`, enforces a bounded byte-read ceiling prior to JSON parsing, and validates manifest payloads directly with Pydantic v2 strict mode (`PluginManifest.model_validate_json`) without intermediate `json.loads` calls.

Target runtime: Python 3.14, `pydantic>=2.0`, `pytest`.

---

## 2. Exact Public Module, Type, and Function Signatures

### Package Layout

- `src/artifact_loader/contracts.py`
- `src/artifact_loader/loader.py`
- `tests/test_artifact_loader.py`

### `src/artifact_loader/contracts.py`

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
    entrypoints: tuple[str, ...]  # 1..16 non-empty strings, each length 1..128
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

---

## 3. Persona User Stories

1. **Platform Security Engineer**
   - *As a* platform security engineer, *I want* `load_plugin_manifest` to canonicalize paths and reject `../` traversals, outside absolute paths, and symlinks escaping `root_dir`, *so that* untrusted manifest path inputs cannot read arbitrary files on the host filesystem.

2. **Plugin Runtime Maintainer**
   - *As a* plugin runtime maintainer, *I want* `PluginManifest` to enforce strict schema validation (forbidding extra keys, bool/str coercion, and `inf`/`nan` values) via `PluginManifest.model_validate_json`, *so that* malformed or ambiguous plugin configurations fail fast before plugin execution.

3. **Reliability / SRE Engineer**
   - *As an* SRE engineer, *I want* `load_plugin_manifest` to enforce a `max_bytes` read ceiling (default `65_536`, allowed range `1..1_048_576`) before parsing JSON, *so that* oversized files cannot exhaust memory or CPU during manifest ingestion.

---

## 4. EARS Requirements

### 4.1 `PluginManifest` Schema & Validation (`src/artifact_loader/contracts.py`)

- **REQ-01 (Strict Model Configuration):** `PluginManifest` SHALL subclass `pydantic.BaseModel` with `extra="forbid"`, `strict=True`, and `allow_inf_nan=False`.
- **REQ-02 (Extra Keys Rejection):** WHEN a JSON payload contains any key not declared on `PluginManifest`, THE SYSTEM SHALL reject validation with a `ValidationError`.
- **REQ-03 (No Type Coercion):** WHEN a JSON payload provides a boolean for an `int` field (e.g., `true`/`false` for `version_major` or `timeout_ms`) or a numeric string for an `int` field (e.g., `"1"`) or a non-string for `plugin_id`/`entrypoints`, THE SYSTEM SHALL reject validation with a `ValidationError`.
- **REQ-04 (No Inf/NaN):** WHEN a JSON payload contains `NaN`, `Infinity`, or `-Infinity`, THE SYSTEM SHALL reject validation with a `ValidationError`.
- **REQ-05 (`plugin_id` Bounds):** `plugin_id` SHALL be a `str` with length `1..64` inclusive.
- **REQ-06 (`version_major` Bounds):** `version_major` SHALL be an `int` in range `0..100` inclusive.
- **REQ-07 (`timeout_ms` Bounds):** `timeout_ms` SHALL be an `int` in range `1..60_000` inclusive.
- **REQ-08 (`entrypoints` Bounds):** `entrypoints` SHALL be a `tuple[str, ...]` containing `1..16` items inclusive, where each item is a non-empty `str` of length `1..128` inclusive.

### 4.2 Path Containment & Bounded Loading (`src/artifact_loader/loader.py`)

- **REQ-09 (`max_bytes` Parameter Bounds):** WHEN `max_bytes` is less than `1` or greater than `1_048_576` (or is a `bool`), THE SYSTEM SHALL raise `ValueError` before accessing the target file.
- **REQ-10 (`root_dir` Validation):** WHEN `root_dir` does not exist or is not a directory after resolution, THE SYSTEM SHALL raise `ValueError`.
- **REQ-11 (`relative_path` Validation & Traversal Prevention):** WHEN `relative_path` is empty, is an absolute path outside `root_dir`, or contains path traversal segments (`..`) that escape `root_dir`, THE SYSTEM SHALL raise `ValueError`.
- **REQ-12 (Symlink Escape Prevention):** WHEN `relative_path` (or any intermediate symlink component) resolves via `Path.resolve()` to a location outside the resolved `root_dir`, THE SYSTEM SHALL raise `ValueError`.
- **REQ-13 (Non-Regular File Rejection):** WHEN the resolved target path does not exist or is not a regular file, THE SYSTEM SHALL raise `ValueError` (or `FileNotFoundError` / `ValueError` consistently; `ValueError` for non-regular files and missing targets inside `root_dir` as specified).
- **REQ-14 (Bounded Read Ceiling):** WHEN reading the target file, THE SYSTEM SHALL read at most `max_bytes + 1` bytes from the file stream; IF the number of bytes read exceeds `max_bytes`, THE SYSTEM SHALL raise `ValueError` without invoking JSON parsing.
- **REQ-15 (Direct Pydantic JSON Validation):** WHEN the raw bytes are within `max_bytes`, THE SYSTEM SHALL validate the payload directly using `PluginManifest.model_validate_json(...)` without calling `json.loads`.

---

## 5. Acceptance Scenarios

#### Scenario: Valid plugin manifest loads successfully
GIVEN a trusted `root_dir` containing `manifests/sample.json` with valid JSON `{"plugin_id": "auth-plugin", "version_major": 2, "timeout_ms": 5000, "entrypoints": ["auth:init"]}`
WHEN `load_plugin_manifest(root_dir, "manifests/sample.json")` is called
THEN it returns a `PluginManifest` instance with `plugin_id == "auth-plugin"`, `version_major == 2`, `timeout_ms == 5000`, and `entrypoints == ("auth:init",)`.

#### Scenario: Reject extra keys in manifest JSON
GIVEN a manifest file inside `root_dir` containing an unexpected key `"unknown_field": 123`
WHEN `load_plugin_manifest(root_dir, "extra.json")` is called
THEN `pydantic.ValidationError` is raised.

#### Scenario: Reject bool-to-int and str-to-int coercion
GIVEN a manifest file inside `root_dir` where `version_major` is `true` or `"2"`
WHEN `load_plugin_manifest(root_dir, "coerced.json")` is called
THEN `pydantic.ValidationError` is raised.

#### Scenario: Reject NaN and Infinity literals
GIVEN a manifest file inside `root_dir` containing `NaN` or `Infinity`
WHEN `load_plugin_manifest(root_dir, "inf_nan.json")` is called
THEN `pydantic.ValidationError` is raised.

#### Scenario: Enforce field length and numeric bounds
GIVEN manifest payloads violating bounds (`plugin_id` empty or length 65, `version_major` -1 or 101, `timeout_ms` 0 or 60_001, `entrypoints` empty, 17 items, or an item of length 0 or 129)
WHEN `PluginManifest.model_validate_json` or `load_plugin_manifest` is called
THEN `pydantic.ValidationError` is raised for each out-of-bounds case.

#### Scenario: Reject `../` path traversal escape
GIVEN a `root_dir` and a `relative_path` such as `"../outside.json"` or `"sub/../../outside.json"`
WHEN `load_plugin_manifest(root_dir, relative_path)` is called
THEN `ValueError` is raised and the outside file is not read.

#### Scenario: Reject outside absolute path
GIVEN a `root_dir` and an absolute `relative_path` pointing outside `root_dir` (e.g., `"/etc/passwd"` or a sibling temp file)
WHEN `load_plugin_manifest(root_dir, relative_path)` is called
THEN `ValueError` is raised.

#### Scenario: Reject symlink escaping `root_dir`
GIVEN a symlink inside `root_dir` whose target resolves to a file outside `root_dir`
WHEN `load_plugin_manifest(root_dir, "escape_link.json")` is called
THEN `ValueError` is raised and the symlink target is not read.

#### Scenario: Enforce `max_bytes` parameter bounds and read ceiling
GIVEN `max_bytes` outside `1..1_048_576` (e.g., `0` or `1_048_577`), OR a valid `max_bytes` where the target file size is `max_bytes + 1` bytes
WHEN `load_plugin_manifest(root_dir, "large.json", max_bytes=...)` is called
THEN `ValueError` is raised before JSON parsing occurs.

#### Scenario: Validate directly with `PluginManifest.model_validate_json` without `json.loads`
GIVEN `load_plugin_manifest` reads a valid manifest file within `max_bytes`
WHEN `json.loads` is patched/spied on in tests
THEN `json.loads` is never called during `load_plugin_manifest` execution.
