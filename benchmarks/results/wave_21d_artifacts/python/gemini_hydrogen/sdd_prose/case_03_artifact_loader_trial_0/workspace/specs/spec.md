# Specification: `artifact_loader` Plugin Manifest Loader

## 1. Overview
The `artifact_loader` package provides a strict, security-hardened loader for plugin manifest JSON artifacts. It confines all filesystem reads within a trusted root directory, enforces a bounded byte-read ceiling prior to parsing, and validates manifest payloads directly via Pydantic v2 strict JSON validation without intermediate `json.loads` calls.

## 2. Package Layout & Public Signatures

### 2.1 File Paths
- `src/artifact_loader/contracts.py`
- `src/artifact_loader/loader.py`
- `tests/test_artifact_loader.py`

### 2.2 `src/artifact_loader/contracts.py`
```python
from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr

class PluginManifest(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        allow_inf_nan=False,
    )

    plugin_id: str        # length 1..64
    version_major: int    # range 0..100
    timeout_ms: int       # range 1..60_000
    entrypoints: tuple[str, ...]  # 1..16 items, each non-empty string length 1..128
```

### 2.3 `src/artifact_loader/loader.py`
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

## 3. User Stories

### US-1: Strict Plugin Manifest Schema
As a platform integrator, I want `PluginManifest` to enforce strict types, value bounds, and closed schemas, so that malformed, coerced, or unexpected manifest fields are rejected before plugin execution.

### US-2: Root-Confined Artifact Loading
As a security engineer, I want `load_plugin_manifest` to canonicalize paths and block directory traversal, absolute paths outside `root_dir`, and symlink escapes, so that untrusted manifest paths cannot read arbitrary host files.

### US-3: Bounded Pre-Parse Read & Direct JSON Validation
As a runtime reliability engineer, I want `load_plugin_manifest` to enforce a `max_bytes` ceiling before parsing and validate directly with `PluginManifest.model_validate_json`, so that oversized files cannot exhaust memory and no intermediate `json.loads` parsing occurs.

---

## 4. EARS Requirements

### 4.1 Schema & Validation (`contracts.py`)
- **REQ-01**: WHEN `PluginManifest` validates an input payload, THE SYSTEM SHALL forbid extra keys (`extra="forbid"`), forbid implicit `bool` or `str` coercion (`strict=True`), and forbid `Inf`/`NaN` numeric values (`allow_inf_nan=False`).
- **REQ-02**: WHEN `plugin_id` is validated, THE SYSTEM SHALL require a `str` with length in `1..64` inclusive.
- **REQ-03**: WHEN `version_major` is validated, THE SYSTEM SHALL require an `int` (excluding `bool`) in `0..100` inclusive.
- **REQ-04**: WHEN `timeout_ms` is validated, THE SYSTEM SHALL require an `int` (excluding `bool`) in `1..60_000` inclusive.
- **REQ-05**: WHEN `entrypoints` is validated, THE SYSTEM SHALL require a `tuple[str, ...]` (or JSON array coerced by `model_validate_json` to `tuple[str, ...]`) containing `1..16` items, where each item is a non-empty `str` with length in `1..128` inclusive.

### 4.2 Path Containment & Bounded Loading (`loader.py`)
- **REQ-06**: WHEN `load_plugin_manifest` is called with `max_bytes`, THE SYSTEM SHALL validate that `max_bytes` is an `int` (not `bool`) within `1..1_048_576` inclusive, raising `ValueError` otherwise.
- **REQ-07**: WHEN `load_plugin_manifest` is called with `relative_path`, THE SYSTEM SHALL reject empty paths, absolute paths outside `root_dir` (and any non-relative path), and `../` traversal escapes.
- **REQ-08**: WHEN `load_plugin_manifest` resolves `root_dir` and the target path via canonicalization, THE SYSTEM SHALL verify that the resolved target path is strictly contained within the resolved `root_dir`, rejecting any symlink that resolves outside `root_dir` with `ValueError`.
- **REQ-09**: WHEN the resolved target file is missing or is not a regular file, THE SYSTEM SHALL raise a descriptive `ValueError` (or `FileNotFoundError` / `ValueError` as specified; `ValueError` for containment/type errors) without silently swallowing exceptions.
- **REQ-10**: WHEN reading the target file, THE SYSTEM SHALL enforce the `max_bytes` read ceiling before parsing (reading at most `max_bytes + 1` bytes and raising `ValueError` if the payload exceeds `max_bytes`).
- **REQ-11**: WHEN parsing and validating the read bytes, THE SYSTEM SHALL call `PluginManifest.model_validate_json` directly without calling `json.loads`, and SHALL raise `ValueError` (or `pydantic.ValidationError`, which subclasses `ValueError`) on invalid JSON or schema violations.

---

## 5. Acceptance Scenarios

#### Scenario: Valid manifest loads within root directory
- **GIVEN** a `root_dir` containing `plugins/sample/manifest.json` with valid JSON `{"plugin_id": "sample-plugin", "version_major": 1, "timeout_ms": 5000, "entrypoints": ["main:run"]}`
- **WHEN** `load_plugin_manifest(root_dir, "plugins/sample/manifest.json")` is called
- **THEN** it returns a `PluginManifest` instance with matching field values and `entrypoints == ("main:run",)`.

#### Scenario: Extra key or type coercion rejected by PluginManifest
- **GIVEN** a JSON payload containing an unexpected key `"unknown": 1`, a boolean `version_major: true`, a string `timeout_ms: "100"`, or `NaN`/`Infinity`
- **WHEN** `PluginManifest.model_validate_json` validates the payload
- **THEN** validation fails with a `ValidationError` (`ValueError`).

#### Scenario: Field bounds enforced on PluginManifest
- **GIVEN** payloads violating `plugin_id` length (`""` or 65 chars), `version_major` (`-1` or `101`), `timeout_ms` (`0` or `60001`), or `entrypoints` (`[]`, 17 items, `[""]`, or 129-char item)
- **WHEN** `PluginManifest.model_validate_json` validates each payload
- **THEN** validation fails with a `ValidationError` (`ValueError`).

#### Scenario: Directory traversal and outside absolute path rejected
- **GIVEN** a `root_dir` and `relative_path` set to `"../secret.json"` or an outside absolute path `"/etc/passwd"`
- **WHEN** `load_plugin_manifest(root_dir, relative_path)` is called
- **THEN** it raises `ValueError` before opening or reading the target file.

#### Scenario: Symlink escaping root_dir rejected
- **GIVEN** a symlink inside `root_dir` pointing to a file outside `root_dir`
- **WHEN** `load_plugin_manifest(root_dir, "link.json")` is called
- **THEN** canonicalization detects the escape and raises `ValueError`.

#### Scenario: Oversized file rejected before parsing
- **GIVEN** a file inside `root_dir` whose size exceeds `max_bytes` (e.g., `max_bytes=128` and file is `129` bytes)
- **WHEN** `load_plugin_manifest(root_dir, "large.json", max_bytes=128)` is called
- **THEN** it raises `ValueError` without invoking `PluginManifest.model_validate_json`.

#### Scenario: Invalid max_bytes parameter rejected
- **GIVEN** `max_bytes` set to `0`, `-1`, `1_048_577`, or `True`
- **WHEN** `load_plugin_manifest(root_dir, "manifest.json", max_bytes=max_bytes)` is called
- **THEN** it raises `ValueError`.

#### Scenario: Direct model_validate_json without json.loads
- **GIVEN** `load_plugin_manifest` executes on a valid manifest file
- **WHEN** `json.loads` is spied or patched to fail in tests
- **THEN** `load_plugin_manifest` succeeds without invoking `json.loads`.

---

## 6. Verification Plan
- `tests/test_artifact_loader.py` SHALL use `pytest` to cover all scenarios above, including valid loads, boundary values for every field and `max_bytes`, strictness checks (extra keys, bool/str coercion, inf/nan), path traversal, outside absolute paths, symlink escapes, oversized payload rejection, and verification that `json.loads` is not called.
