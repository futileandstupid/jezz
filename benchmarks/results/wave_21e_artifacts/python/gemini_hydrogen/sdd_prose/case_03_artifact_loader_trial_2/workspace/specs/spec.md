# Specification: `artifact_loader`

## 1. Overview

`artifact_loader` is a Python 3.14 package for securely loading and strictly validating plugin manifest JSON artifacts from a confined root directory. It enforces path canonicalization against traversal and symlink escapes, bounds file reads by a configurable byte ceiling prior to parsing, and validates manifest payloads directly via Pydantic v2 JSON validation without intermediate `json.loads` calls.

### Package Layout

- `src/artifact_loader/contracts.py` — Strict Pydantic data model `PluginManifest`.
- `src/artifact_loader/loader.py` — Confined filesystem loader `load_plugin_manifest`.
- `tests/test_artifact_loader.py` — `pytest` unit tests covering valid manifests, strict schema rejections, path/symlink escape rejections, and `max_bytes` enforcement.

---

## 2. Persona User Stories

- **US-1 (Plugin Host Developer):** As a plugin host developer, I want to load `PluginManifest` files from a trusted root directory using `load_plugin_manifest`, so that malformed, oversized, or untrusted manifest files are rejected before execution.
- **US-2 (Security Engineer):** As a security engineer, I want `load_plugin_manifest` to canonicalize paths and reject `../` traversals, outside absolute paths, and symlinks escaping `root_dir`, so that attackers cannot read arbitrary files outside the plugin directory.
- **US-3 (Platform Maintainer):** As a platform maintainer, I want `PluginManifest` to enforce strict schema validation (forbidding extra keys, bool/str coercion, and `inf`/`nan`, and bounding all fields), so that manifest contracts remain deterministic and type-safe.
- **US-4 (Operations Engineer):** As an operations engineer, I want `load_plugin_manifest` to enforce a `max_bytes` read ceiling before parsing and validate directly via `PluginManifest.model_validate_json`, so that oversized payloads cannot exhaust memory or CPU.

---

## 3. Exact Public Signatures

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
    entrypoints: tuple[str, ...] = Field(min_length=1, max_length=16)
```

Constraints on `entrypoints` elements: each element MUST be a `str` with `1 <= len(element) <= 128` (non-empty string, max length 128).

### `src/artifact_loader/loader.py`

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

## 4. EARS Requirements

### 4.1 Schema & Data Modeling (`contracts.py`)

- **REQ-1:** WHEN `PluginManifest` is instantiated or validated from JSON, THE SYSTEM SHALL forbid any extra/unexpected fields (`extra="forbid"`).
- **REQ-2:** WHEN `PluginManifest` validates field types, THE SYSTEM SHALL operate in strict mode (`strict=True`), rejecting boolean values (e.g., `true`/`false`) or string values (e.g., `"1"`) for integer fields and rejecting non-string values for string fields.
- **REQ-3:** WHEN `PluginManifest` parses numeric or JSON inputs, THE SYSTEM SHALL forbid `Infinity`, `-Infinity`, and `NaN` (`allow_inf_nan=False`).
- **REQ-4:** WHEN `plugin_id` is validated, THE SYSTEM SHALL require a `str` with length in `1..64` (inclusive).
- **REQ-5:** WHEN `version_major` is validated, THE SYSTEM SHALL require an `int` (excluding `bool`) in `0..100` (inclusive).
- **REQ-6:** WHEN `timeout_ms` is validated, THE SYSTEM SHALL require an `int` (excluding `bool`) in `1..60_000` (inclusive).
- **REQ-7:** WHEN `entrypoints` is validated, THE SYSTEM SHALL require a `tuple[str, ...]` containing `1..16` (inclusive) elements, where each element is a non-empty `str` of length `1..128` (inclusive).

### 4.2 Path Containment & Canonicalization (`loader.py`)

- **REQ-8:** WHEN `load_plugin_manifest` is called with `max_bytes` outside `1..1_048_576` (inclusive) or a non-`int` / `bool` `max_bytes`, THE SYSTEM SHALL raise `ValueError` before accessing the target file.
- **REQ-9:** WHEN `load_plugin_manifest` is called with an empty `relative_path` or an absolute `relative_path` (e.g., `/etc/passwd`), THE SYSTEM SHALL raise `ValueError`.
- **REQ-10:** WHEN `load_plugin_manifest` resolves `root_dir` and `relative_path`, THE SYSTEM SHALL canonicalize both paths (resolving symlinks and `..` segments) and verify that the canonical target path is strictly contained within the canonical `root_dir`, raising `ValueError` on any `../` escape, outside absolute path, or symlink escaping `root_dir`.
- **REQ-11:** WHEN the canonical target path does not exist or is not a regular file, THE SYSTEM SHALL raise `ValueError` (or `FileNotFoundError` / `ValueError` — specifically a descriptive `ValueError` or `OSError` subclass as documented; raising `ValueError` ensures consistent fault handling).

### 4.3 Bounded Reading & Direct JSON Validation (`loader.py`)

- **REQ-12:** WHEN reading the target manifest file, THE SYSTEM SHALL enforce the `max_bytes` ceiling before parsing (e.g., reading at most `max_bytes + 1` bytes and raising `ValueError` if the payload exceeds `max_bytes` bytes).
- **REQ-13:** WHEN validating the read bytes/text, THE SYSTEM SHALL invoke `PluginManifest.model_validate_json(...)` directly without calling `json.loads`.
- **REQ-14:** WHEN `PluginManifest.model_validate_json(...)` fails due to malformed JSON or schema violations, THE SYSTEM SHALL propagate `pydantic.ValidationError` (which is a `ValueError` subclass) without silently swallowing the error.

---

## 5. Acceptance Scenarios

#### Scenario: Load a valid plugin manifest
- **GIVEN** a `root_dir` containing `plugins/sample/manifest.json` with valid JSON `{"plugin_id": "sample-plugin", "version_major": 1, "timeout_ms": 5000, "entrypoints": ["main:run"]}` within `max_bytes`
- **WHEN** `load_plugin_manifest(root_dir, "plugins/sample/manifest.json")` is called
- **THEN** it returns a `PluginManifest` instance with `plugin_id == "sample-plugin"`, `version_major == 1`, `timeout_ms == 5000`, and `entrypoints == ("main:run",)`.

#### Scenario: Reject extra keys in manifest
- **GIVEN** a manifest JSON containing an unexpected field `"unknown_key": 123`
- **WHEN** `PluginManifest.model_validate_json` or `load_plugin_manifest` is called
- **THEN** validation fails with a `ValidationError` rejecting the extra field.

#### Scenario: Reject bool and string coercion for integer fields
- **GIVEN** a manifest JSON with `"version_major": true` or `"timeout_ms": "5000"`
- **WHEN** `PluginManifest.model_validate_json` is called
- **THEN** validation fails with a `ValidationError` because strict mode forbids `bool` and `str` coercion to `int`.

#### Scenario: Reject inf and nan values
- **GIVEN** a manifest JSON containing `NaN` or `Infinity`
- **WHEN** `PluginManifest.model_validate_json` is called
- **THEN** validation fails with a `ValidationError`.

#### Scenario: Reject out-of-bounds field values
- **GIVEN** a manifest JSON where `plugin_id` is empty or 65 chars, `version_major` is `-1` or `101`, `timeout_ms` is `0` or `60001`, or `entrypoints` is empty, has 17 items, or has an item of length 0 or 129
- **WHEN** `PluginManifest.model_validate_json` is called
- **THEN** validation fails with a `ValidationError`.

#### Scenario: Reject path traversal via `../` escape
- **GIVEN** a `root_dir` and a `relative_path` such as `"../secret.json"` or `"sub/../../secret.json"`
- **WHEN** `load_plugin_manifest(root_dir, relative_path)` is called
- **THEN** it raises `ValueError` without reading the target file.

#### Scenario: Reject outside absolute path
- **GIVEN** a `root_dir` and an absolute `relative_path` such as `"/etc/passwd"`
- **WHEN** `load_plugin_manifest(root_dir, relative_path)` is called
- **THEN** it raises `ValueError`.

#### Scenario: Reject symlink escaping `root_dir`
- **GIVEN** a symlink inside `root_dir` whose target resolves to a file outside `root_dir`
- **WHEN** `load_plugin_manifest(root_dir, "link.json")` is called
- **THEN** it raises `ValueError` after canonicalizing paths and detecting the escape.

#### Scenario: Enforce `max_bytes` range and read ceiling
- **GIVEN** `max_bytes` outside `1..1_048_576`, OR a valid `max_bytes` (e.g., `128`) and a manifest file of `129` bytes inside `root_dir`
- **WHEN** `load_plugin_manifest(root_dir, "manifest.json", max_bytes=max_bytes)` is called
- **THEN** it raises `ValueError` before parsing JSON.

#### Scenario: Validate directly without `json.loads`
- **GIVEN** a valid manifest file inside `root_dir`
- **WHEN** `load_plugin_manifest` executes
- **THEN** it calls `PluginManifest.model_validate_json` directly on the bounded payload without calling `json.loads`.