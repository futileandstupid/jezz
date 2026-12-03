# Specification: `artifact_loader`

## 1. Overview
The `artifact_loader` package provides a strict, security-hardened loader for plugin manifest JSON artifacts. It defines a strict Pydantic v2 contract (`PluginManifest`) and a path-confined, size-bounded loader (`load_plugin_manifest`) targeting Python 3.14.

## 2. User Stories

- **US-1 (Plugin Host Security):** As a plugin runtime maintainer, I want manifest files to be strictly confined within a trusted `root_dir`, so that malicious `../` traversals, outside absolute paths, and symlink escapes cannot read arbitrary files on the host.
- **US-2 (Resource Protection):** As a platform engineer, I want manifest reads to enforce a configurable `max_bytes` ceiling before JSON parsing, so that oversized files cannot exhaust memory or stall the loader.
- **US-3 (Strict Schema Enforcement):** As a plugin platform developer, I want `PluginManifest` to reject extra fields, type coercions (such as `bool` or `str` into `int`), and non-finite numbers (`inf`/`nan`), so that malformed or ambiguous manifests fail fast with explicit validation errors.
- **US-4 (Direct JSON Validation):** As a security-conscious developer, I want `load_plugin_manifest` to validate raw JSON bytes/text directly via `PluginManifest.model_validate_json` without calling `json.loads`, so that parsing and strict validation happen in a single deterministic pass.

## 3. EARS Requirements

### 3.1 `PluginManifest` Contract (`src/artifact_loader/contracts.py`)
- **REQ-1:** WHEN `PluginManifest` is defined, THE SYSTEM SHALL configure strict Pydantic validation with `extra="forbid"`, `strict=True`, and `allow_inf_nan=False`.
- **REQ-2:** WHEN `plugin_id` is validated, THE SYSTEM SHALL require a `str` with length between `1` and `64` inclusive.
- **REQ-3:** WHEN `version_major` is validated, THE SYSTEM SHALL require a strict `int` (rejecting `bool`, `float`, and `str` coercion) between `0` and `100` inclusive.
- **REQ-4:** WHEN `timeout_ms` is validated, THE SYSTEM SHALL require a strict `int` (rejecting `bool`, `float`, and `str` coercion) between `1` and `60_000` inclusive.
- **REQ-5:** WHEN `entrypoints` is validated, THE SYSTEM SHALL require a `tuple[str, ...]` containing between `1` and `16` items inclusive, where each item is a non-empty `str` of length `1` to `128` inclusive.
- **REQ-6:** WHEN an unexpected/extra key is present in manifest input, THE SYSTEM SHALL reject the manifest with a validation error.

### 3.2 `load_plugin_manifest` Loader (`src/artifact_loader/loader.py`)
- **REQ-7:** WHEN `load_plugin_manifest` is called with `max_bytes` outside `1..1_048_576` (or non-int / bool), THE SYSTEM SHALL raise `ValueError` before accessing the filesystem.
- **REQ-8:** WHEN `relative_path` is empty, an absolute path outside `root_dir`, contains `..` traversal escaping `root_dir`, or resolves through a symlink to a target outside the canonical `root_dir`, THE SYSTEM SHALL raise `ValueError`.
- **REQ-9:** WHEN the resolved target path does not exist or is not a regular file, THE SYSTEM SHALL raise `ValueError`.
- **REQ-10:** WHEN reading the target file, THE SYSTEM SHALL enforce the `max_bytes` ceiling before parsing (reading at most `max_bytes + 1` bytes) and SHALL raise `ValueError` if the file exceeds `max_bytes`.
- **REQ-11:** WHEN the file bytes are within `max_bytes`, THE SYSTEM SHALL validate the payload directly using `PluginManifest.model_validate_json(...)` without invoking `json.loads`.

## 4. Public Module & Function Signatures

### Package Layout
- `src/artifact_loader/__init__.py`
- `src/artifact_loader/contracts.py`
- `src/artifact_loader/loader.py`
- `tests/test_artifact_loader.py`

### `src/artifact_loader/contracts.py`
```python
from pydantic import BaseModel, ConfigDict, Field
from typing import Annotated

class PluginManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    plugin_id: Annotated[str, Field(min_length=1, max_length=64)]
    version_major: Annotated[int, Field(ge=0, le=100)]
    timeout_ms: Annotated[int, Field(ge=1, le=60_000)]
    entrypoints: Annotated[
        tuple[Annotated[str, Field(min_length=1, max_length=128)], ...],
        Field(min_length=1, max_length=16),
    ]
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

## 5. Acceptance Scenarios

#### Scenario: Load a valid plugin manifest within `root_dir`
- **GIVEN** a canonical `root_dir` containing `plugins/sample/manifest.json` with valid JSON (`plugin_id`: `"acme.search"`, `version_major`: `1`, `timeout_ms`: `5000`, `entrypoints`: `["run"]`) within `max_bytes`
- **WHEN** `load_plugin_manifest(root_dir, "plugins/sample/manifest.json")` is called
- **THEN** it returns a `PluginManifest` instance with matching fields and `entrypoints == ("run",)`.

#### Scenario: Reject extra keys in manifest JSON
- **GIVEN** a manifest JSON file containing an unknown key `"unexpected": true`
- **WHEN** `load_plugin_manifest` validates the JSON via `PluginManifest.model_validate_json`
- **THEN** a `ValidationError` is raised.

#### Scenario: Reject bool and string coercion for integer fields
- **GIVEN** a manifest JSON payload where `version_major` is `true` or `"1"`, or `timeout_ms` is `false` or `"5000"`
- **WHEN** `PluginManifest.model_validate_json` is invoked
- **THEN** a `ValidationError` is raised due to `strict=True`.

#### Scenario: Reject `NaN` and `Infinity` tokens
- **GIVEN** a JSON payload containing `NaN` or `Infinity`
- **WHEN** `PluginManifest.model_validate_json` is invoked
- **THEN** a `ValidationError` is raised due to `allow_inf_nan=False`.

#### Scenario: Enforce field length and numeric bounds
- **GIVEN** manifest payloads violating `plugin_id` (`""` or len 65), `version_major` (`-1` or `101`), `timeout_ms` (`0` or `60001`), or `entrypoints` (`[]`, 17 items, `[""]`, or an item of len 129)
- **WHEN** `PluginManifest.model_validate_json` is invoked
- **THEN** each invalid payload raises a `ValidationError`.

#### Scenario: Reject invalid `max_bytes` parameter
- **GIVEN** `max_bytes` set to `0`, `-1`, `1_048_577`, or `True`
- **WHEN** `load_plugin_manifest(root_dir, "manifest.json", max_bytes=max_bytes)` is called
- **THEN** `ValueError` is raised.

#### Scenario: Enforce `max_bytes` read ceiling before parsing
- **GIVEN** a file inside `root_dir` whose size is `max_bytes + 1` bytes
- **WHEN** `load_plugin_manifest(root_dir, "oversized.json", max_bytes=max_bytes)` is called
- **THEN** `ValueError` is raised without parsing the oversized payload.

#### Scenario: Reject `../` traversal, outside absolute paths, and symlink escapes
- **GIVEN** `relative_path` values such as `"../secret.json"`, `"/etc/passwd"`, or a symlink inside `root_dir` pointing outside `root_dir`
- **WHEN** `load_plugin_manifest` is called
- **THEN** `ValueError` is raised and the external file is never read or parsed.

#### Scenario: Validate directly without `json.loads`
- **GIVEN** a valid manifest file
- **WHEN** `load_plugin_manifest` executes
- **THEN** `PluginManifest.model_validate_json` is used directly and `json.loads` is not called.
