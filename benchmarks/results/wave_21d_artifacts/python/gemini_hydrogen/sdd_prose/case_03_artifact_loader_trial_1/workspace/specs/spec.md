# Specification: `artifact_loader` Package

## 1. Overview

The `artifact_loader` package provides a secure, strictly-typed mechanism for loading and validating plugin manifest JSON files from a trusted root directory. It enforces strict Pydantic v2 schema validation on manifest fields and prevents path traversal, symlink escapes, and oversized file reads prior to JSON parsing.

## 2. Target Files & Public Signatures

- `src/artifact_loader/__init__.py` (package initialization)
- `src/artifact_loader/contracts.py`
  - `class PluginManifest(BaseModel)`
    - `model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False, frozen=True)` (or equivalent strict configuration forbidding extra keys, bool/str coercion, and inf/nan)
    - `plugin_id: str` (length `1..64`)
    - `version_major: int` (range `0..100`)
    - `timeout_ms: int` (range `1..60_000`)
    - `entrypoints: tuple[str, ...]` (length `1..16` items, each item a non-empty `str` of length `1..128`)
- `src/artifact_loader/loader.py`
  - `def load_plugin_manifest(root_dir: Path, relative_path: str, *, max_bytes: int = 65_536) -> PluginManifest:`
- `tests/test_artifact_loader.py`
  - `pytest` unit test suite covering normal flows, schema validation boundaries, path confinement, symlink escape rejection, and `max_bytes` enforcement.

## 3. Persona User Stories

### Story 1: Strict Manifest Schema Enforcement
**As a** platform security engineer,  
**I want** `PluginManifest` to strictly validate manifest fields without type coercion or unknown keys,  
**so that** malformed, ambiguous, or unexpected JSON payloads are rejected deterministically at the boundary.

### Story 2: Confined Manifest Loading
**As a** host runtime developer,  
**I want** `load_plugin_manifest` to confine file reads strictly within a designated `root_dir`,  
**so that** untrusted `relative_path` inputs cannot read arbitrary files via `../` traversal, absolute paths, or symlinks pointing outside `root_dir`.

### Story 3: Bounded Memory & Direct JSON Validation
**As a** reliability engineer,  
**I want** `load_plugin_manifest` to enforce a `max_bytes` ceiling before reading/parsing and validate directly via `PluginManifest.model_validate_json` without `json.loads`,  
**so that** oversized files cannot exhaust memory and JSON parsing/validation occurs in a single strict pass.

## 4. Functional & Security Requirements (EARS)

### 4.1 Schema Validation (`contracts.py`)
- **REQ-001:** `PluginManifest` SHALL subclass `pydantic.BaseModel` and configure strict validation that forbids extra keys (`extra="forbid"`), forbids implicit type coercion (including `bool` to `int` and `str` to `int`), and forbids non-finite floats (`inf`, `-inf`, `nan`).
- **REQ-002:** WHEN validating `plugin_id`, THE SYSTEM SHALL require a `str` with character length between `1` and `64` inclusive.
- **REQ-003:** WHEN validating `version_major`, THE SYSTEM SHALL require a strict `int` (rejecting `bool` and `str`) with value between `0` and `100` inclusive.
- **REQ-004:** WHEN validating `timeout_ms`, THE SYSTEM SHALL require a strict `int` (rejecting `bool` and `str`) with value between `1` and `60_000` inclusive.
- **REQ-005:** WHEN validating `entrypoints`, THE SYSTEM SHALL require a `tuple[str, ...]` containing between `1` and `16` items inclusive, where each item is a non-empty `str` with character length between `1` and `128` inclusive.
- **REQ-006:** WHEN any unexpected key is present in the manifest payload, THE SYSTEM SHALL reject the payload with a Pydantic `ValidationError`.

### 4.2 Path Confinement & Bounded Loading (`loader.py`)
- **REQ-007:** WHEN `max_bytes` is provided to `load_plugin_manifest`, THE SYSTEM SHALL validate that `max_bytes` is an `int` (not a `bool`) within `1..1_048_576` inclusive, and SHALL raise `ValueError` if out of range or invalid.
- **REQ-008:** WHEN `relative_path` is empty, contains null bytes, is an absolute path, or attempts to escape `root_dir` via `..` segments, THE SYSTEM SHALL reject the request by raising `ValueError` before reading any file contents.
- **REQ-009:** WHEN `root_dir` or the resolved target path is evaluated, THE SYSTEM SHALL canonicalize `root_dir` and the target path (resolving symlinks) and SHALL raise `ValueError` if the resolved target path is not strictly inside the resolved `root_dir` (including symlinks whose target escapes `root_dir`).
- **REQ-010:** WHEN the target path does not exist or is not a regular file, THE SYSTEM SHALL raise `ValueError` (or `FileNotFoundError` / `ValueError` as appropriate—explicitly raising `ValueError` or preserving descriptive error without silent swallowing).
- **REQ-011:** WHEN reading the target file, THE SYSTEM SHALL enforce the `max_bytes` ceiling before parsing (e.g., checking file size / reading at most `max_bytes + 1` bytes) and SHALL raise `ValueError` if the file size exceeds `max_bytes`.
- **REQ-012:** WHEN parsing the bounded file bytes, THE SYSTEM SHALL validate the JSON payload directly via `PluginManifest.model_validate_json(...)` without calling `json.loads`.

## 5. Acceptance Scenarios

#### Scenario: Valid plugin manifest loads successfully
- **GIVEN** a `root_dir` containing `plugins/sample/manifest.json` with valid JSON `{"plugin_id": "sample-plugin", "version_major": 1, "timeout_ms": 5000, "entrypoints": ["main:run"]}`
- **WHEN** `load_plugin_manifest(root_dir, "plugins/sample/manifest.json")` is called
- **THEN** the function returns a `PluginManifest` instance with matching `plugin_id`, `version_major`, `timeout_ms`, and `entrypoints` as a `tuple[str, ...]`, without invoking `json.loads`.

#### Scenario: Extra keys are rejected
- **GIVEN** a manifest JSON containing an unexpected field `"unknown_key": 123`
- **WHEN** `PluginManifest.model_validate_json` or `load_plugin_manifest` processes the payload
- **THEN** a `ValidationError` is raised.

#### Scenario: Bool and string coercion are rejected
- **GIVEN** a manifest JSON where `version_major` is `true` or `"1"`, or `timeout_ms` is `false` or `"500"`
- **WHEN** `PluginManifest.model_validate_json` processes the payload
- **THEN** a `ValidationError` is raised.

#### Scenario: Field boundary violations are rejected
- **GIVEN** manifest JSON payloads violating bounds (`plugin_id` empty or length 65, `version_major` `-1` or `101`, `timeout_ms` `0` or `60001`, `entrypoints` empty `[]`, 17 items, or an item of length `0` or `129`)
- **WHEN** `PluginManifest.model_validate_json` processes each payload
- **THEN** a `ValidationError` is raised for each violation.

#### Scenario: Path traversal and absolute path escapes are rejected
- **GIVEN** a `relative_path` such as `"../secret.json"`, `"sub/../../secret.json"`, or `"/etc/passwd"`
- **WHEN** `load_plugin_manifest(root_dir, relative_path)` is called
- **THEN** `ValueError` is raised and the external file is never opened or read.

#### Scenario: Symlink escaping root_dir is rejected
- **GIVEN** a symlink inside `root_dir` (e.g., `root_dir/link.json`) pointing to a file outside `root_dir`
- **WHEN** `load_plugin_manifest(root_dir, "link.json")` is called
- **THEN** `ValueError` is raised after canonicalization detects that the resolved target escapes `root_dir`.

#### Scenario: Oversized file exceeding max_bytes is rejected before parsing
- **GIVEN** a file inside `root_dir` whose byte length is `max_bytes + 1`
- **WHEN** `load_plugin_manifest(root_dir, "large.json", max_bytes=1024)` is called
- **THEN** `ValueError` is raised before `PluginManifest.model_validate_json` is called.

#### Scenario: Invalid max_bytes parameter is rejected
- **GIVEN** `max_bytes` values `0`, `-1`, `1_048_577`, or `True`
- **WHEN** `load_plugin_manifest(root_dir, "manifest.json", max_bytes=...)` is called
- **THEN** `ValueError` is raised immediately.
