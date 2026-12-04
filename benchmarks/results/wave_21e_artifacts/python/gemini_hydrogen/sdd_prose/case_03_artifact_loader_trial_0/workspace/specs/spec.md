# Specification: `artifact_loader` Plugin Manifest Loader

## 1. Overview

The `artifact_loader` package provides a type-safe, path-confined loader for plugin manifest JSON artifacts. It enforces strict Pydantic v2 schema validation via `PluginManifest.model_validate_json` without intermediate `json.loads` parsing, confines all filesystem reads within a trusted `root_dir` (blocking `../` traversal, outside absolute paths, and symlink escapes), and enforces a configurable `max_bytes` read ceiling prior to parsing.

## 2. Package Layout & Public Signatures

### Target Files
- `src/artifact_loader/contracts.py`
- `src/artifact_loader/loader.py`
- `tests/test_artifact_loader.py`

### Exact Public Signatures

#### `src/artifact_loader/contracts.py`
```python
from pydantic import BaseModel, ConfigDict, Field

class PluginManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    plugin_id: str = Field(min_length=1, max_length=64)
    version_major: int = Field(ge=0, le=100)
    timeout_ms: int = Field(ge=1, le=60_000)
    entrypoints: tuple[str, ...] = Field(min_length=1, max_length=16)
    # Each element in `entrypoints` must be a non-empty `str` with length 1..128.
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

## 3. Persona User Stories

- **US-1 (Plugin Host Developer):** As a plugin host developer, I want to load a `PluginManifest` from a relative path under a trusted root directory, so that only well-typed, schema-compliant manifests are accepted by the runtime.
- **US-2 (Security Engineer):** As a security engineer, I want `load_plugin_manifest` to canonicalize paths and reject `../` escapes, outside absolute paths, and symlinks pointing outside `root_dir`, so that untrusted manifest paths cannot read arbitrary files on the host filesystem.
- **US-3 (Platform Reliability Engineer):** As a platform reliability engineer, I want `load_plugin_manifest` to validate `max_bytes` within `1..1_048_576` and enforce the byte ceiling before JSON parsing, so that oversized or maliciously crafted files cannot exhaust memory or CPU.
- **US-4 (QA / Test Engineer):** As a QA engineer, I want strict schema validation that rejects extra keys, boolean/string coercion, and `inf`/`nan` values directly via `PluginManifest.model_validate_json`, so that subtle type bugs and non-standard JSON numbers are caught deterministically.

---

## 4. EARS Requirements

### 4.1 Schema & Contract Validation (`contracts.py`)
- **REQ-1 (Strict Schema):** WHEN `PluginManifest` validates input data, THE SYSTEM SHALL forbid extra keys (`extra="forbid"`), forbid type coercion between booleans/strings/numbers (`strict=True`), and forbid `inf`, `-inf`, and `nan` values (`allow_inf_nan=False`).
- **REQ-2 (`plugin_id` Bounds):** WHEN `PluginManifest` validates `plugin_id`, THE SYSTEM SHALL require a `str` with character length between `1` and `64` inclusive.
- **REQ-3 (`version_major` Bounds):** WHEN `PluginManifest` validates `version_major`, THE SYSTEM SHALL require an `int` (excluding `bool`) between `0` and `100` inclusive.
- **REQ-4 (`timeout_ms` Bounds):** WHEN `PluginManifest` validates `timeout_ms`, THE SYSTEM SHALL require an `int` (excluding `bool`) between `1` and `60_000` inclusive.
- **REQ-5 (`entrypoints` Bounds):** WHEN `PluginManifest` validates `entrypoints`, THE SYSTEM SHALL require a sequence/tuple of `1` to `16` non-empty `str` items, where each item has character length between `1` and `128` inclusive.

### 4.2 Path Containment & File Loading (`loader.py`)
- **REQ-6 (`max_bytes` Parameter Validation):** WHEN `load_plugin_manifest` is called with `max_bytes`, THE SYSTEM SHALL require `max_bytes` to be an `int` (not `bool`) within `1..1_048_576` inclusive, and raise `ValueError` otherwise.
- **REQ-7 (Path Canonicalization & Escape Rejection):** WHEN `load_plugin_manifest` resolves `relative_path` against `root_dir`, THE SYSTEM SHALL canonicalize both `root_dir` and the target path, and SHALL raise `ValueError` if `relative_path` is an absolute path outside `root_dir`, contains `../` traversal escaping `root_dir`, or traverses a symlink whose resolved target escapes `root_dir`.
- **REQ-8 (Pre-Parse Byte Ceiling):** WHEN `load_plugin_manifest` reads the target manifest file, THE SYSTEM SHALL enforce the `max_bytes` read ceiling before invoking JSON parsing (reading at most `max_bytes + 1` bytes or checking size and bounded-reading) and SHALL raise `ValueError` if the file exceeds `max_bytes`.
- **REQ-9 (Direct JSON Model Validation):** WHEN the raw manifest bytes are within `max_bytes`, THE SYSTEM SHALL validate the payload directly via `PluginManifest.model_validate_json` without calling `json.loads`.
- **REQ-10 (Fault Handling):** WHEN `root_dir` does not exist or is not a directory, the target path is missing or not a regular file, or the payload is invalid UTF-8 / malformed JSON / schema-invalid, THE SYSTEM SHALL raise a descriptive exception (`ValueError`, `ValidationError`, or `OSError` subclass) without silently swallowing errors.

---

## 5. Acceptance Scenarios

#### Scenario: Load a valid plugin manifest within `root_dir`
- **GIVEN** a trusted `root_dir` containing `plugins/sample/manifest.json` with valid JSON `{"plugin_id": "sample-plugin", "version_major": 1, "timeout_ms": 5000, "entrypoints": ["main:run"]}`
- **WHEN** `load_plugin_manifest(root_dir, "plugins/sample/manifest.json")` is called
- **THEN** it returns a `PluginManifest` instance with `plugin_id == "sample-plugin"`, `version_major == 1`, `timeout_ms == 5000`, and `entrypoints == ("main:run",)`.

#### Scenario: Reject extra keys in manifest JSON
- **GIVEN** a manifest JSON containing an unexpected key `"unknown_field": 123`
- **WHEN** `PluginManifest.model_validate_json` or `load_plugin_manifest` validates the payload
- **THEN** a `ValidationError` (subclass of `ValueError`) is raised rejecting the extra field.

#### Scenario: Reject boolean and string coercion
- **GIVEN** a manifest JSON with `"version_major": true`, `"timeout_ms": "5000"`, or `"plugin_id": 42`
- **WHEN** `PluginManifest.model_validate_json` validates the payload
- **THEN** a `ValidationError` is raised without coercing booleans to integers, strings to integers, or integers to strings.

#### Scenario: Reject `inf` and `nan` numeric literals
- **GIVEN** a manifest JSON containing `NaN`, `Infinity`, or `-Infinity` for a numeric field
- **WHEN** `PluginManifest.model_validate_json` validates the payload
- **THEN** a `ValidationError` is raised.

#### Scenario: Enforce field bounds on `plugin_id`, `version_major`, `timeout_ms`, and `entrypoints`
- **GIVEN** manifest payloads violating any bound (`plugin_id` length `0` or `65`, `version_major` `-1` or `101`, `timeout_ms` `0` or `60001`, `entrypoints` empty `[]`, `17` items, or containing `""` or a `129`-char string)
- **WHEN** `PluginManifest.model_validate_json` validates each payload
- **THEN** a `ValidationError` is raised for each out-of-bounds value, while boundary values (`len=1`, `len=64`, `version_major=0`, `version_major=100`, `timeout_ms=1`, `timeout_ms=60_000`, `1` entrypoint, `16` entrypoints, entrypoint `len=1`, entrypoint `len=128`) succeed.

#### Scenario: Reject `../` path traversal escape
- **GIVEN** a `relative_path` such as `"../outside.json"` or `"sub/../../outside.json"` that resolves outside `root_dir`
- **WHEN** `load_plugin_manifest(root_dir, relative_path)` is called
- **THEN** a `ValueError` is raised before any file outside `root_dir` is read.

#### Scenario: Reject outside absolute path
- **GIVEN** a `relative_path` that is an absolute path outside `root_dir` (e.g., `"/etc/passwd"` or an adjacent temp directory path)
- **WHEN** `load_plugin_manifest(root_dir, relative_path)` is called
- **THEN** a `ValueError` is raised.

#### Scenario: Reject symlink escaping `root_dir`
- **GIVEN** a symlink inside `root_dir` whose target resolves to a file outside `root_dir`
- **WHEN** `load_plugin_manifest(root_dir, symlink_relative_path)` is called
- **THEN** canonicalization detects that the resolved path is outside `root_dir` and raises `ValueError`.

#### Scenario: Reject `max_bytes` outside `1..1_048_576`
- **GIVEN** `max_bytes` set to `0`, `-1`, `1_048_577`, or `True`
- **WHEN** `load_plugin_manifest(root_dir, "manifest.json", max_bytes=max_bytes)` is called
- **THEN** a `ValueError` is raised.

#### Scenario: Enforce `max_bytes` read ceiling before parsing
- **GIVEN** a file inside `root_dir` whose byte length is `max_bytes + 1` (e.g., `65_537` bytes with default `max_bytes=65_536`, or `129` bytes with `max_bytes=128`)
- **WHEN** `load_plugin_manifest(root_dir, "large.json", max_bytes=max_bytes)` is called
- **THEN** a `ValueError` is raised prior to invoking `PluginManifest.model_validate_json`.

#### Scenario: Validate directly via `PluginManifest.model_validate_json` without `json.loads`
- **GIVEN** `loader.py` processes a manifest payload
- **WHEN** `load_plugin_manifest` parses and validates the file bytes
- **THEN** it calls `PluginManifest.model_validate_json` directly and does not import or invoke `json.loads`.

---

## 6. Governance & Verification
- Target Python 3.14 with full explicit type annotations on all functions, methods, and model fields.
- `tests/test_artifact_loader.py` shall implement `pytest` unit tests covering all acceptance scenarios above (including symlink escape tests, bounded read tests, and `json.loads` non-usage verification).
