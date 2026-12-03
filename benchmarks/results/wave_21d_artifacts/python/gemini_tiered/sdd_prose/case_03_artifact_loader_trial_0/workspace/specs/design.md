# Design Document: `artifact_loader`

## 1. Architectural Overview

The `artifact_loader` package provides a cohesive, security-hardened pipeline for loading and validating plugin manifest JSON files from a confined root directory in Python 3.14. Responsibilities are separated into two focused modules plus a package facade:

```text
src/artifact_loader/
├── __init__.py      # Public package facade re-exporting PluginManifest and load_plugin_manifest
├── contracts.py     # Strict Pydantic v2 data contract (PluginManifest)
└── loader.py        # Path containment, bounded binary I/O, and direct JSON validation
tests/
└── test_artifact_loader.py  # Unit, boundary, and security regression tests (pytest)
```

### Design Principles
- **Single Responsibility:** `contracts.py` owns only the declarative schema and validation constraints; `loader.py` owns only argument validation, filesystem containment, bounded reading, and delegating raw bytes to `PluginManifest.model_validate_json`.
- **Defense in Depth:** Input bounds (`max_bytes`, `root_dir`, `relative_path`) are validated before filesystem traversal; canonical containment is verified before inspecting file existence or opening streams; bytes are read with a hard `max_bytes + 1` cap before any JSON parsing occurs.
- **Zero Intermediate Parsing:** `json` is never imported or invoked; `PluginManifest.model_validate_json(payload)` performs single-pass UTF-8 decoding, JSON parsing, and strict schema validation in `pydantic-core`.

---

## 2. Module Specifications & Public API

### 2.1 `src/artifact_loader/__init__.py`

Re-exports the public API surface with an explicit `__all__`:

```python
from artifact_loader.contracts import PluginManifest
from artifact_loader.loader import load_plugin_manifest

__all__ = [
    "PluginManifest",
    "load_plugin_manifest",
]
```

### 2.2 `src/artifact_loader/contracts.py`

Defines the immutable-friendly, strictly validated `PluginManifest` schema.

```python
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field


class PluginManifest(BaseModel):
    model_config = ConfigDict(
        strict=True,
        extra="forbid",
        allow_inf_nan=False,
    )

    plugin_id: Annotated[str, Field(min_length=1, max_length=64)]
    version_major: Annotated[int, Field(ge=0, le=100)]
    timeout_ms: Annotated[int, Field(ge=1, le=60_000)]
    entrypoints: Annotated[
        tuple[Annotated[str, Field(min_length=1, max_length=128)], ...],
        Field(min_length=1, max_length=16),
    ]
```

#### Schema Semantics
- `strict=True`: Disallows implicit type coercion in both Python and JSON validation modes (e.g., rejects `bool`, `float`, or numeric `str` for `int` fields, and non-strings for `str` fields). In `model_validate_json`, JSON arrays deserialize directly into `tuple[str, ...]`, while non-array values are rejected.
- `extra="forbid"`: Rejects any undeclared JSON object key with `pydantic.ValidationError`.
- `allow_inf_nan=False`: Rejects `NaN`, `Infinity`, and `-Infinity` tokens.
- Field constraints enforce exact inclusive bounds:
  - `plugin_id`: `1 <= len(plugin_id) <= 64`
  - `version_major`: `0 <= version_major <= 100`
  - `timeout_ms`: `1 <= timeout_ms <= 60_000`
  - `entrypoints`: `1 <= len(entrypoints) <= 16`, with each item `1 <= len(item) <= 128`

### 2.3 `src/artifact_loader/loader.py`

#### Module Constants

```python
from pathlib import Path
from typing import Final

from artifact_loader.contracts import PluginManifest

DEFAULT_MAX_BYTES: Final[int] = 65_536
MIN_MAX_BYTES: Final[int] = 1
MAX_MAX_BYTES: Final[int] = 1_048_576
```

#### Public Function Signature

```python
def load_plugin_manifest(
    root_dir: Path,
    relative_path: str,
    *,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> PluginManifest:
    ...
```

#### Private Helper Functions

To keep control flow clear, testable, and cohesive without unnecessary classes:

1. `_validate_max_bytes(max_bytes: int) -> None`
   - Validates type and inclusive range `[MIN_MAX_BYTES, MAX_MAX_BYTES]`.
2. `_resolve_confined_path(root_dir: Path, relative_path: str) -> Path`
   - Validates `root_dir` and `relative_path`, canonicalizes both paths via `Path.resolve()`, enforces containment within `resolved_root`, and verifies the target exists and is a regular file.
3. `_read_bounded_bytes(path: Path, max_bytes: int) -> bytes`
   - Opens `path` in binary mode (`"rb"`), reads at most `max_bytes + 1` bytes, and enforces `len(payload) <= max_bytes`.

---

## 3. Algorithms & Execution Pipeline

`load_plugin_manifest(root_dir, relative_path, *, max_bytes=65_536)` executes four deterministic stages in strict order:

```text
[1] _validate_max_bytes(max_bytes)
         │
         ▼
[2] _resolve_confined_path(root_dir, relative_path)
         │
         ▼
[3] _read_bounded_bytes(resolved_target, max_bytes)
         │
         ▼
[4] PluginManifest.model_validate_json(payload)
```

### Stage 1: `max_bytes` Validation
1. Check `isinstance(max_bytes, bool) or not isinstance(max_bytes, int)`: in Python, `bool` subclasses `int`, so `bool` must be explicitly rejected.
2. Check `max_bytes < MIN_MAX_BYTES or max_bytes > MAX_MAX_BYTES` (`1..1_048_576` inclusive).
3. On any failure, raise `ValueError` with a descriptive message before performing any filesystem I/O.

### Stage 2: Root Validation & Confined Path Resolution
1. **Validate `root_dir`:**
   - Require `isinstance(root_dir, Path)` (raise `ValueError` otherwise).
   - Resolve `root_dir` via `root_dir.resolve(strict=True)` inside a `try/except (OSError, RuntimeError)` block; convert failures into a descriptive `ValueError`.
   - Verify `resolved_root.is_dir()`; if not, raise `ValueError`.
2. **Validate `relative_path`:**
   - Require `isinstance(relative_path, str)` and `len(relative_path) > 0`; otherwise raise `ValueError`.
   - Reject embedded NUL bytes (`"\x00" in relative_path`) with `ValueError`.
   - Construct `rel = Path(relative_path)`. If `rel.is_absolute()`, raise `ValueError` immediately to block absolute path escapes.
3. **Canonicalize & Check Containment (before existence probing):**
   - Compute `candidate = resolved_root / rel`.
   - Canonicalize with `resolved_target = candidate.resolve(strict=False)` inside `try/except (OSError, RuntimeError)` (catching symlink loops or OS path errors and raising `ValueError`).
   - Verify `resolved_target.is_relative_to(resolved_root)`. If `False` (which catches `../` traversals, nested `sub/../../` escapes, and symlinks pointing outside `resolved_root`), raise `ValueError` immediately without opening or probing the outside target.
   - Note: Internal symlinks whose final canonical target resides within `resolved_root` pass `is_relative_to(resolved_root)` and are permitted.
4. **Existence & Regular File Verification:**
   - Check `if not resolved_target.exists(): raise FileNotFoundError(...)`.
   - Check `if not resolved_target.is_file(): raise ValueError(...)` (rejects directories, FIFOs, sockets, device nodes, and `resolved_root` itself).

### Stage 3: Bounded Stream Read
1. Open `resolved_target` with `resolved_target.open("rb")`.
2. Read `payload = fh.read(max_bytes + 1)`.
3. If `len(payload) > max_bytes`, raise `ValueError(f"Manifest size exceeds max_bytes limit ({max_bytes})")` immediately without invoking JSON parsing.
4. Return `payload` (`bytes` of length `<= max_bytes`).

*Rationale:* Reading `max_bytes + 1` bytes directly from the stream guarantees memory usage is strictly bounded to `O(max_bytes)` even if the file grows concurrently or reports an inaccurate `st_size`.

### Stage 4: Direct Single-Pass Validation
1. Return `PluginManifest.model_validate_json(payload)`.
2. Never import `json` or call `json.loads`.
3. Any invalid UTF-8, malformed JSON syntax, `NaN`/`Infinity`, extra key, type coercion attempt, or field bound violation raises `pydantic.ValidationError` (a subclass of `ValueError`), which propagates directly to the caller without being swallowed.

---

## 4. Error-Handling Contract

No exception is silently swallowed (`except Exception: pass` is prohibited). Every invalid input fails fast with a descriptive exception:

| Condition | Exception Raised | Notes |
|---|---|---|
| `max_bytes` is `bool`, non-`int`, `< 1`, or `> 1_048_576` | `ValueError` | Raised before any filesystem access |
| `root_dir` missing, non-`Path`, symlink loop, or not a directory | `ValueError` | Descriptive message referencing `root_dir` |
| `relative_path` empty, non-`str`, contains `\x00`, or is absolute | `ValueError` | Blocks NUL injection and absolute path escapes |
| Canonical target escapes `root_dir` (`../` or external symlink) | `ValueError` | Checked before file existence/open |
| Symlink cycle / unresolvable target path | `ValueError` | Wraps `RuntimeError`/`OSError` from `resolve()` |
| Confined target does not exist | `FileNotFoundError` | Subclass of `OSError`; only raised for confined paths |
| Confined target is a directory or non-regular file | `ValueError` | Includes `relative_path == "."` |
| File content length exceeds `max_bytes` | `ValueError` | Raised before `PluginManifest.model_validate_json` |
| Invalid UTF-8, invalid JSON, extra keys, coercion, `NaN`/`Infinity`, or out-of-range fields | `pydantic.ValidationError` | Subclass of `ValueError` propagated directly |

---

## 5. Verification Strategy (`tests/test_artifact_loader.py`)

Unit tests using `pytest` and `tmp_path` will verify all requirements and edge cases:

1. **Happy Path & Public Re-exports:**
   - Import `PluginManifest` and `load_plugin_manifest` from `artifact_loader`.
   - Load a valid nested manifest (`plugins/sample/manifest.json`) and assert exact field values and `tuple` type on `entrypoints`.
2. **Schema Boundary Values:**
   - Minimum boundaries: `len(plugin_id) == 1`, `version_major == 0`, `timeout_ms == 1`, `len(entrypoints) == 1` with item length `1`.
   - Maximum boundaries: `len(plugin_id) == 64`, `version_major == 100`, `timeout_ms == 60_000`, `len(entrypoints) == 16` with item length `128`.
3. **Strict Schema Rejections (`ValidationError`):**
   - Extra undeclared keys.
   - Coercion attempts: `bool` (`true`/`false`), `str` (`"5000"`), `float` (`1.0`) for `int` fields; non-string for `plugin_id` or `entrypoints` items.
   - `NaN`, `Infinity`, `-Infinity` in JSON payload.
   - Out-of-range values: `plugin_id` length 0 / 65, `version_major` -1 / 101, `timeout_ms` 0 / 60_001, `entrypoints` length 0 / 17, entrypoint item length 0 / 129.
   - Malformed JSON and invalid UTF-8 bytes.
4. **Path Containment & Filesystem Security:**
   - `../secret.json` and `sub/../../secret.json` traversal escapes -> `ValueError`.
   - Outside absolute path (e.g., `str(outside_file)`) -> `ValueError`.
   - Symlink inside `root_dir` pointing outside `root_dir` -> `ValueError`.
   - Internal symlink inside `root_dir` pointing to another regular file inside `root_dir` -> succeeds.
   - Empty `relative_path`, NUL byte (`"a\x00b.json"`), missing `root_dir`, file-as-`root_dir`, directory target (`"."` or subdir) -> `ValueError`.
   - Missing confined file -> `FileNotFoundError`.
5. **Bounded Read & Direct Validation:**
   - Invalid `max_bytes` (`0`, `-1`, `1_048_577`, `True`, `False`, `10.5`) -> `ValueError` before opening files.
   - Exact `max_bytes` payload succeeds; `max_bytes + 1` payload raises `ValueError` even if invalid JSON, and `PluginManifest.model_validate_json` is not called (verified via `monkeypatch`).
   - `json.loads` is patched to fail (`pytest.fail`) during valid loading, proving `load_plugin_manifest` validates directly via `PluginManifest.model_validate_json`.

---

## 6. Requirement Traceability Matrix

| Requirement | Design Component | Verification |
|---|---|---|
| REQ-001 | `PluginManifest.model_config` in `contracts.py` | Strict config & schema rejection tests |
| REQ-002 | `PluginManifest.plugin_id` | Boundary (1, 64) and out-of-range (0, 65) tests |
| REQ-003 | `PluginManifest.version_major` | Boundary (0, 100), coercion, and out-of-range (-1, 101) tests |
| REQ-004 | `PluginManifest.timeout_ms` | Boundary (1, 60_000), coercion, and out-of-range (0, 60_001) tests |
| REQ-005 | `PluginManifest.entrypoints` | Tuple type, length (1..16), and item length (1..128) tests |
| REQ-006 | `extra="forbid"` | Extra key rejection test |
| REQ-007 | `strict=True`, `allow_inf_nan=False` | Coercion and `NaN`/`Infinity` rejection tests |
| REQ-008 | `_validate_max_bytes` in `loader.py` | Bounds (`0`, `-1`, `1_048_577`, `bool`) tests |
| REQ-009 | `_resolve_confined_path` root checks | Missing `root_dir` and file-as-`root_dir` tests |
| REQ-010 | `_resolve_confined_path` relative checks | Empty, NUL byte, and absolute path tests |
| REQ-011 | `Path.resolve()` + `is_relative_to()` | `../`, nested traversal, external symlink, and internal symlink tests |
| REQ-012 | `exists()` + `is_file()` checks | Missing file (`FileNotFoundError`) and directory (`ValueError`) tests |
| REQ-013 | `_read_bounded_bytes` (`read(max_bytes + 1)`) | Exact limit, `max_bytes + 1` rejection prior to parse tests |
| REQ-014 | Direct `PluginManifest.model_validate_json(payload)` | `monkeypatch` guard on `json.loads` and spy on `model_validate_json` |
| REQ-015 | Propagated `ValueError` / `ValidationError` | Invalid JSON, invalid UTF-8, and schema error propagation tests |
