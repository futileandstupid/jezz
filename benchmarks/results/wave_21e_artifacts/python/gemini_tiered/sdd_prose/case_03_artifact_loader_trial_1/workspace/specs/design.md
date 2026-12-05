# Design Document: `artifact_loader`

## 1. Architecture Overview

`artifact_loader` is a minimal, strictly typed Python 3.14 package built on Pydantic v2 that loads JSON plugin manifest artifacts from a confined root directory. The architecture separates schema definition from filesystem I/O and security enforcement across two cohesive modules, re-exported through the package root:

```text
src/artifact_loader/
├── __init__.py     # Public facade re-exporting PluginManifest and load_plugin_manifest
├── contracts.py    # Strict Pydantic v2 data contract (PluginManifest)
└── loader.py       # Path confinement, bounded binary I/O, and direct JSON validation
tests/
└── test_artifact_loader.py  # Unit & security regression suite
```

### Processing Pipeline

```text
load_plugin_manifest(root_dir, relative_path, *, max_bytes=65_536)
  │
  ├─► 1. Validate max_bytes (strict int, not bool, 1 <= max_bytes <= 1_048_576)
  ├─► 2. Validate & canonicalize root_dir (must exist and be a directory)
  ├─► 3. Validate relative_path & resolve target (reject empty, NUL, escapes, symlink loops)
  ├─► 4. Verify regular file (exists and is_file after canonicalization)
  ├─► 5. Bounded binary read: fh.read(max_bytes + 1) -> reject if len > max_bytes
  └─► 6. Direct validation: PluginManifest.model_validate_json(raw_bytes) [no json.loads]
```

---

## 2. Module Definitions & Exact Public API

### 2.1 `src/artifact_loader/__init__.py`

Re-exports the public API and declares `__all__` explicitly.

```python
from artifact_loader.contracts import PluginManifest
from artifact_loader.loader import load_plugin_manifest

__all__ = ["PluginManifest", "load_plugin_manifest"]
```

### 2.2 `src/artifact_loader/contracts.py`

Defines the single cohesive schema model `PluginManifest`. No I/O or stateless helper methods belong in this module.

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

#### Contract Semantics
- **`strict=True`**: Disables implicit type coercion. Booleans (`true`/`false`) are rejected for `int` fields; numeric strings (`"10"`) are rejected for `int` fields; non-strings are rejected for `str` fields. In `model_validate_json`, Pydantic v2's Rust core (`pydantic-core`) accepts a JSON array for `tuple[str, ...]` while still enforcing strict element types and length constraints.
- **`extra="forbid"`**: Any key not in `{plugin_id, version_major, timeout_ms, entrypoints}` triggers `pydantic.ValidationError`.
- **`allow_inf_nan=False`**: Rejects non-standard JSON tokens (`NaN`, `Infinity`, `-Infinity`) and corresponding float values.
- **Field Bounds**:
  - `plugin_id`: `str`, length `1..64` inclusive.
  - `version_major`: strict `int`, value `0..100` inclusive.
  - `timeout_ms`: strict `int`, value `1..60_000` inclusive.
  - `entrypoints`: `tuple[str, ...]`, length `1..16` inclusive, each element `str` of length `1..128` inclusive.

### 2.3 `src/artifact_loader/loader.py`

Defines bounded, root-confined manifest loading.

```python
from pathlib import Path

from artifact_loader.contracts import PluginManifest

MIN_MAX_BYTES: int = 1
MAX_MAX_BYTES: int = 1_048_576
DEFAULT_MAX_BYTES: int = 65_536


def load_plugin_manifest(
    root_dir: Path,
    relative_path: str,
    *,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> PluginManifest:
    ...
```

Internal helper functions (private to `loader.py` to keep `load_plugin_manifest` readable and modular):
- `_validate_max_bytes(max_bytes: int) -> None`
- `_resolve_confined_file(root_dir: Path, relative_path: str) -> Path`
- `_read_bounded_bytes(target_path: Path, max_bytes: int) -> bytes`

---

## 3. Core Algorithms

### 3.1 `max_bytes` Validation (`_validate_max_bytes`)

Executed first, before touching the filesystem (REQ-09):
1. Reject booleans and non-integers: `if isinstance(max_bytes, bool) or not isinstance(max_bytes, int): raise ValueError(...)`. (Explicit `bool` check is required because `bool` subclasses `int` in Python.)
2. Enforce inclusive bounds: `if max_bytes < MIN_MAX_BYTES or max_bytes > MAX_MAX_BYTES: raise ValueError(...)`.

### 3.2 Root & Target Path Confinement (`_resolve_confined_file`)

Enforces REQ-10, REQ-11, REQ-12, and REQ-13:
1. **Validate `root_dir`:**
   - Verify `isinstance(root_dir, Path)`. If not, raise `ValueError("root_dir must be a pathlib.Path")`.
   - Canonicalize via `canonical_root = root_dir.resolve(strict=True)`. Catch `(OSError, RuntimeError)` and re-raise as `ValueError` with exception chaining (`from exc`).
   - Verify `canonical_root.is_dir()`. If not, raise `ValueError(f"root_dir is not an existing directory: {root_dir}")`.
2. **Validate `relative_path` syntax:**
   - Verify `isinstance(relative_path, str)`, `relative_path != ""`, and `"\x00" not in relative_path`. Otherwise raise a descriptive `ValueError`.
3. **Join & Canonicalize:**
   - Construct `candidate = canonical_root / Path(relative_path)`.
     - If `relative_path` is an absolute path, `pathlib`'s `/` operator yields `Path(relative_path)`. Containment is then uniformly enforced by step 4: any absolute path outside `canonical_root` fails `is_relative_to(canonical_root)`.
   - Resolve symlinks and `..` segments via `resolved_target = candidate.resolve(strict=False)` inside `try ... except (OSError, RuntimeError) as exc: raise ValueError(...) from exc` (catches symlink loops such as `ELOOP` / `RuntimeError`).
4. **Containment Check (before existence check):**
   - Verify `resolved_target.is_relative_to(canonical_root)`. If `False`, raise `ValueError(f"Target path escapes root_dir: {relative_path!r}")`.
   - Performing containment before existence ensures paths escaping `root_dir` (including `../nonexistent.json` or outside absolute paths) are rejected uniformly without leaking outside filesystem existence.
   - Symlinks inside `root_dir` pointing to files outside `canonical_root` resolve to the outside target and fail `is_relative_to(canonical_root)`. Symlinks inside `root_dir` pointing to regular files strictly inside `canonical_root` resolve within `canonical_root` and are permitted.
5. **Regular File Check:**
   - Verify `resolved_target.exists() and resolved_target.is_file()`. Since `resolved_target` is already canonicalized, `is_file()` confirms the resolved target is a regular file (rejecting missing files, directories including `canonical_root` itself, FIFOs, sockets, and device nodes). Otherwise raise a descriptive `ValueError`.

### 3.3 Bounded Pre-Parse Binary Read (`_read_bounded_bytes`)

Enforces REQ-14:
1. Open `target_path` in binary mode (`with target_path.open("rb") as fh:`). Wrap `OSError` in `ValueError` (`from exc`).
2. Read at most `max_bytes + 1` bytes: `raw_bytes = fh.read(max_bytes + 1)`.
   - Reading `max_bytes + 1` bytes avoids loading arbitrarily large files into memory and avoids TOCTOU / `st_size` inaccuracies.
3. Check length: `if len(raw_bytes) > max_bytes: raise ValueError(f"Manifest size exceeds max_bytes limit of {max_bytes}")`.
4. Return `raw_bytes`.

### 3.4 Direct Pydantic JSON Validation

Enforces REQ-15 and REQ-16:
1. Call `return PluginManifest.model_validate_json(raw_bytes)` directly.
2. `loader.py` MUST NOT import `json` or call `json.loads`.
3. Do NOT wrap `model_validate_json` in a `try/except` block; `pydantic.ValidationError` propagates directly for invalid UTF-8, malformed JSON, `NaN`/`Infinity`, extra keys, type coercion attempts, and out-of-range fields.

---

## 4. Error-Handling Contract

| Failure Condition | Requirement | Exception Raised | Notes |
| --- | --- | --- | --- |
| `max_bytes` is `bool`, non-`int`, `< 1`, or `> 1_048_576` | REQ-09 | `ValueError` | Raised before any filesystem access |
| `root_dir` missing, non-`Path`, or not a directory | REQ-10 | `ValueError` | Chained from `OSError` if `resolve` fails |
| `relative_path` empty, non-`str`, or contains `\x00` | REQ-11 | `ValueError` | Rejected before path resolution |
| `../` traversal, outside absolute path, or escaping symlink | REQ-11, REQ-12 | `ValueError` | Enforced via `resolve()` + `is_relative_to()` |
| Symlink loop (`ELOOP` / `RuntimeError`) | REQ-11, REQ-12 | `ValueError` | Caught on `resolve()` and chained |
| Target missing or not a regular file (e.g., directory) | REQ-13 | `ValueError` | Enforced via `exists()` and `is_file()` |
| File size `> max_bytes` | REQ-14 | `ValueError` | Checked via `read(max_bytes + 1)` before parsing |
| Invalid UTF-8 or malformed JSON | REQ-16 | `pydantic.ValidationError` | Propagated unmodified from `model_validate_json` |
| Extra keys, type coercion (`bool`/`str` -> `int`), `NaN`/`Infinity`, or bound violations | REQ-01..REQ-08 | `pydantic.ValidationError` | Propagated unmodified from `model_validate_json` |

---

## 5. Security & Reliability Design Notes

- **No `json.loads` usage**: Eliminates intermediate Python `dict` allocations and ensures `allow_inf_nan=False` and strict JSON-level type validation execute in a single Rust-backed pass via `pydantic-core`.
- **Memory bounding**: `fh.read(max_bytes + 1)` guarantees at most `1_048_577` bytes are ever allocated per call, even against multi-gigabyte files or invalid JSON payloads.
- **No silent error swallowing**: Every validation or I/O error raises either a descriptive `ValueError` or `pydantic.ValidationError`.
- **Python 3.14 typing**: Uses built-in generics (`tuple[...]`), `typing.Annotated`, and explicit parameter/return annotations on all functions.

---

## 6. Verification Plan (`tests/test_artifact_loader.py`)

Unit tests using `pytest` and `tmp_path` will cover:
1. **Valid loads**: Nested relative paths (`plugins/sample.json`), exact boundary values (`plugin_id` lengths 1 & 64, `version_major` 0 & 100, `timeout_ms` 1 & 60_000, `entrypoints` counts 1 & 16 with item lengths 1 & 128), and valid in-root symlinks.
2. **Schema strictness**: Extra keys, `bool` for `int`, numeric `str` for `int`, non-`str` for `str`, `NaN`/`Infinity`/`-Infinity`, and each field just outside lower/upper bounds.
3. **Path confinement**: `../` traversal escaping `root_dir`, absolute path outside `root_dir`, symlink escaping `root_dir`, empty `relative_path`, NUL byte in `relative_path`, missing `root_dir`, file passed as `root_dir`, missing target file, and directory target.
4. **Bounded read & parameter validation**: `max_bytes` values `0`, `-1`, `1_048_577`, `True`, `False`; file at exact `max_bytes` succeeds; file at `max_bytes + 1` (even with invalid JSON) raises `ValueError` without calling `model_validate_json`.
5. **Direct validation & error propagation**: Monkeypatching `json.loads` to raise `AssertionError` confirms `load_plugin_manifest` never calls `json.loads`; invalid UTF-8 bytes and malformed JSON raise `pydantic.ValidationError`.
