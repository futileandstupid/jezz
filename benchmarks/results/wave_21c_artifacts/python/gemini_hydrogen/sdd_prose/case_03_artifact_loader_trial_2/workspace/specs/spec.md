# Specification: artifact_loader

## 1. Overview
The `artifact_loader` package provides secure, bounded, and strictly validated loading of plugin manifest JSON files from a trusted root directory.

### Target Layout & Public API
- `src/artifact_loader/contracts.py`
  - `class PluginManifest(BaseModel)`
    - `plugin_id: str` (length `1..64`)
    - `version_major: int` (range `0..100`)
    - `timeout_ms: int` (range `1..60_000`)
    - `entrypoints: tuple[str, ...]` (`1..16` items; each non-empty `str` with length `1..128`)
    - Strict Pydantic configuration: `extra="forbid"`, `strict=True` (forbids bool/str coercion to `int`, etc.), `allow_inf_nan=False`
- `src/artifact_loader/loader.py`
  - `def load_plugin_manifest(root_dir: Path, relative_path: str, *, max_bytes: int = 65_536) -> PluginManifest:`
- `tests/test_artifact_loader.py`
  - `pytest` unit test suite covering normal flows, schema strictness, path containment, and byte-limit enforcement.

## 2. Persona User Stories

### US-1: Platform Engineer — Strict Manifest Contract
As a platform engineer, I want `PluginManifest` to enforce strict types, bounds, and forbidden extra fields, so that malformed or coerced plugin metadata is rejected before execution.

### US-2: Security Engineer — Path & Symlink Containment
As a security engineer, I want `load_plugin_manifest` to canonicalize paths and block `../` traversal, outside absolute paths, and escaping symlinks, so that untrusted manifest paths cannot read arbitrary files outside `root_dir`.

### US-3: Runtime Reliability Engineer — Bounded Read & Direct JSON Validation
As a runtime reliability engineer, I want `load_plugin_manifest` to enforce a `max_bytes` ceiling (`1..1_048_576`, default `65_536`) before parsing and validate directly with `PluginManifest.model_validate_json`, so that oversized payloads cannot exhaust memory and no intermediate `json.loads` step is used.

## 3. EARS Requirements

### REQ-1: Manifest Schema & Strict Validation
- **REQ-1.1**: WHEN `PluginManifest` is validated, THE SYSTEM SHALL require `plugin_id: str` with length `>= 1` and `<= 64`, `version_major: int` with value `>= 0` and `<= 100`, `timeout_ms: int` with value `>= 1` and `<= 60_000`, and `entrypoints: tuple[str, ...]` containing `1` to `16` items where each item is a non-empty `str` of length `1..128`.
- **REQ-1.2**: WHEN `PluginManifest` receives unknown/extra keys, boolean or string values for integer fields, or non-finite numeric values (`Inf`, `-Inf`, `NaN`), THE SYSTEM SHALL reject the input with a `pydantic.ValidationError`.

### REQ-2: Root & Path Containment
- **REQ-2.1**: WHEN `load_plugin_manifest(root_dir, relative_path, *, max_bytes=65_536)` is called, THE SYSTEM SHALL canonicalize `root_dir` and the target path and verify that the resolved target resides within the resolved `root_dir`.
- **REQ-2.2**: WHEN `relative_path` is empty, contains `../` segments that escape `root_dir`, is an absolute path outside `root_dir`, or resolves through a symlink to a location outside `root_dir`, THE SYSTEM SHALL raise `ValueError` without reading the target file.
- **REQ-2.3**: WHEN `root_dir` does not exist or is not a directory, or the resolved target does not exist or is not a regular file, THE SYSTEM SHALL raise `ValueError`.

### REQ-3: Bounded Byte Ceiling & Direct Parsing
- **REQ-3.1**: WHEN `max_bytes` is outside `1..1_048_576` (or not a valid integer), THE SYSTEM SHALL raise `ValueError` before opening or reading the target file.
- **REQ-3.2**: WHEN the target file size exceeds `max_bytes` (checked via bounded read of `max_bytes + 1` bytes or equivalent pre-parse ceiling), THE SYSTEM SHALL raise `ValueError` before attempting JSON parsing.
- **REQ-3.3**: WHEN the bounded raw bytes are read, THE SYSTEM SHALL validate them directly via `PluginManifest.model_validate_json` without calling `json.loads`.

## 4. Acceptance Scenarios

#### Scenario: Valid manifest loads successfully
- **GIVEN** a `root_dir` containing `plugins/demo/manifest.json` with valid JSON `{"plugin_id": "demo-plugin", "version_major": 1, "timeout_ms": 5000, "entrypoints": ["demo:run"]}`
- **WHEN** `load_plugin_manifest(root_dir, "plugins/demo/manifest.json")` is called
- **THEN** it returns a `PluginManifest` instance with `plugin_id == "demo-plugin"`, `version_major == 1`, `timeout_ms == 5000`, and `entrypoints == ("demo:run",)`.

#### Scenario: Extra keys or type coercion are rejected
- **GIVEN** a manifest JSON containing an unknown field `"extra_key": 1` OR a coerced field such as `"version_major": true` or `"timeout_ms": "5000"`
- **WHEN** `PluginManifest.model_validate_json` or `load_plugin_manifest` is invoked
- **THEN** validation fails with `ValidationError`.

#### Scenario: Non-finite numbers and out-of-bounds fields are rejected
- **GIVEN** a manifest JSON with `NaN`/`Infinity`, or `plugin_id` length outside `1..64`, `version_major` outside `0..100`, `timeout_ms` outside `1..60_000`, or `entrypoints` empty / >16 items / item length outside `1..128`
- **WHEN** `PluginManifest.model_validate_json` is invoked
- **THEN** validation fails with `ValidationError`.

#### Scenario: Path traversal and outside absolute paths are blocked
- **GIVEN** a `relative_path` such as `"../secret.json"` or an outside absolute path `"/etc/passwd"`
- **WHEN** `load_plugin_manifest(root_dir, relative_path)` is called
- **THEN** `ValueError` is raised and no file outside `root_dir` is read.

#### Scenario: Symlink escaping root_dir is blocked
- **GIVEN** a symlink inside `root_dir` pointing to a JSON file outside `root_dir`
- **WHEN** `load_plugin_manifest(root_dir, "escape_link.json")` is called
- **THEN** `ValueError` is raised.

#### Scenario: File exceeding max_bytes is rejected before parsing
- **GIVEN** a file inside `root_dir` whose byte size is `max_bytes + 1` (e.g., `1025` bytes with `max_bytes=1024`)
- **WHEN** `load_plugin_manifest(root_dir, "oversized.json", max_bytes=1024)` is called
- **THEN** `ValueError` is raised before `PluginManifest.model_validate_json` is called.

#### Scenario: Invalid max_bytes parameter is rejected
- **GIVEN** `max_bytes=0` or `max_bytes=1_048_577`
- **WHEN** `load_plugin_manifest(root_dir, "manifest.json", max_bytes=max_bytes)` is called
- **THEN** `ValueError` is raised.
