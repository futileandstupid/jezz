# Design Document: `artifact_loader`

## 1. Architecture Overview

`artifact_loader` is a small, cohesive Python 3.14 package responsible for securely loading and strictly validating plugin manifest JSON files from a confined root directory.

### 1.1 Package Layout

```
src/artifact_loader/
├── __init__.py      # Public package exports (__all__)
├── contracts.py     # Strict Pydantic v2 data contract (PluginManifest)
└── loader.py        # Path jailing, bounded binary read, direct JSON validation
tests/
└── test_artifact_loader.py  # Pytest suite covering happy paths, boundaries, and security cases
```

### 1.2 Design Principles & Governance Alignment

- **Specification Primacy (Article I)**: Exact package paths, `PluginManifest` model name/fields/constraints, and `load_plugin_manifest` signature are preserved verbatim.
- **Type Safety (Article II)**: Full Python 3.14 type annotations (`Path`, `Annotated`, `tuple[str, ...]`) and Pydantic v2 `BaseModel` with `strict=True`.
- **Security & Input Containment (Article IV)**: Multi-layered path confinement (syntactic checks + canonical `Path.resolve(strict=True)` + `is_relative_to`), regular-file enforcement via `fstat`, bounded memory reads (`max_bytes + 1`), and direct strict deserialization via `PluginManifest.model_validate_json` with zero `json.loads` usage.
- **Fault Handling (Article V)**: Every invalid parameter, filesystem failure, containment breach, size violation, or schema error raises a descriptive `ValueError` (including Pydantic's `ValidationError`, which subclasses `ValueError`). No broad exception swallowing.
- **Cohesion (Article VI)**: Data schema lives in `contracts.py`; filesystem containment and bounded I/O live in `loader.py` as focused, single-purpose helper functions.

### 1.3 Data Flow

```text
Caller (root_dir, relative_path, max_bytes)
  │
  ├─► 1. _validate_max_bytes(max_bytes)          [No filesystem access]
  ├─► 2. _resolve_root_dir(root_dir)             [Canonicalize & verify dir]
  ├─► 3. _resolve_confined_path(root, rel_path)  [Syntax + '..' + symlink jail]
  ├─► 4. _read_bounded_bytes(target, max_bytes)  [fstat regular file + read(max_bytes + 1)]
  └─► 5. PluginManifest.model_validate_json(raw) [Direct strict Pydantic v2 parse]
        │
        ▼
  PluginManifest (validated, immutable-tuple entrypoints)
```

---

## 2. Module Specifications & Public API

### 2.1 `src/artifact_loader/__init__.py`

Re-exports the public API surface cleanly:

```python
from artifact_loader.contracts import PluginManifest
from artifact_loader.loader import load_plugin_manifest

__all__ = ["PluginManifest", "load_plugin_manifest"]
```

### 2.2 `src/artifact_loader/contracts.py`

Defines the strict manifest schema using Pydantic v2.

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

| Field | Type | Constraints | Rejected Inputs |
| --- | --- | --- | --- |
| `plugin_id` | `str` | `1 <= len <= 64` | `""`, len >= 65, `int`, `bool`, `None` |
| `version_major` | `int` | `0 <= val <= 100` | `< 0`, `> 100`, `bool` (`true`/`false`), `str` (`"1"`), `float` (`1.0`), `NaN`, `Infinity` |
| `timeout_ms` | `int` | `1 <= val <= 60_000` | `<= 0`, `> 60_000`, `bool`, `str`, `float`, `NaN`, `Infinity` |
| `entrypoints` | `tuple[str, ...]` | `1 <= len <= 16`; each item `str` with `1 <= len <= 128` | `[]`, len >= 17, item `""`, item len >= 129, non-string item |
| *(extra keys)* | N/A | `extra="forbid"` | Any key outside the 4 declared fields |

*Note on JSON array deserialization*: Under Pydantic v2 `model_validate_json`, JSON arrays deserialize into `tuple[str, ...]` even with `strict=True`, while still strictly enforcing element types and rejecting non-array values.

### 2.3 `src/artifact_loader/loader.py`

#### Constants

```python
DEFAULT_MAX_BYTES: int = 65_536
MIN_MAX_BYTES: int = 1
MAX_ALLOWED_BYTES: int = 1_048_576
```

#### Public Function Signature

```python
from pathlib import Path

from artifact_loader.contracts import PluginManifest


def load_plugin_manifest(
    root_dir: Path,
    relative_path: str,
    *,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> PluginManifest:
    ...
```

#### Internal Helper Signatures

- `_validate_max_bytes(max_bytes: int) -> int`
- `_resolve_root_dir(root_dir: Path) -> Path`
- `_resolve_confined_path(resolved_root: Path, relative_path: str) -> Path`
- `_read_bounded_bytes(target_path: Path, max_bytes: int) -> bytes`

No `json` module import is permitted anywhere in `src/artifact_loader/`.

---

## 3. Algorithms & Step-by-Step Control Flow

### 3.1 Step 1 — Validate `max_bytes` (`_validate_max_bytes`)

Executed **before** any filesystem operation (REQ-07):

1. Check `isinstance(max_bytes, bool) or not isinstance(max_bytes, int)` -> raise `ValueError("max_bytes must be an integer between 1 and 1_048_576")`.
   - Explicit `bool` check is required because `bool` is a subclass of `int` in Python.
2. Check `max_bytes < MIN_MAX_BYTES or max_bytes > MAX_ALLOWED_BYTES` -> raise `ValueError(f"max_bytes must be between {MIN_MAX_BYTES} and {MAX_ALLOWED_BYTES}, got {max_bytes}")`.
3. Return `max_bytes`.

### 3.2 Step 2 — Canonicalize & Verify `root_dir` (`_resolve_root_dir`)

Enforces REQ-08:

1. Verify `isinstance(root_dir, Path)` -> else raise `ValueError("root_dir must be a Path instance")`.
2. Call `resolved_root = root_dir.resolve(strict=True)` inside `try ... except OSError as exc:` -> raise `ValueError(f"root_dir does not exist or cannot be resolved: {root_dir}") from exc`.
3. Verify `resolved_root.is_dir()` -> else raise `ValueError(f"root_dir is not a directory: {root_dir}")`.
4. Return `resolved_root`.

### 3.3 Step 3 — Validate & Jail `relative_path` (`_resolve_confined_path`)

Enforces REQ-09, REQ-10, REQ-11, REQ-12:

1. **Type & empty/null checks**:
   - If `not isinstance(relative_path, str)` or `not relative_path`: raise `ValueError("relative_path must be a non-empty string")`.
   - If `"\x00" in relative_path`: raise `ValueError("relative_path must not contain null bytes")`.
2. **Syntactic path checks**:
   - Construct `rel = Path(relative_path)`.
   - If `rel.is_absolute()`: raise `ValueError(f"relative_path must be relative, got absolute path: {relative_path!r}")`.
   - If `".." in rel.parts`: raise `ValueError(f"relative_path must not contain '..' traversal segments: {relative_path!r}")`.
     - Checking `rel.parts` explicitly rejects traversal segments such as `"../secret.json"`, `"sub/../../secret.json"`, and even self-canceling `"sub/../manifest.json"` (per REQ-10).
3. **Canonicalization & symlink jail**:
   - Form `candidate = resolved_root / rel`.
   - Resolve strictly: `resolved_target = candidate.resolve(strict=True)` inside `try ... except OSError as exc:` -> raise `ValueError(f"target manifest path does not exist or cannot be resolved: {relative_path!r}") from exc`.
   - Containment check: `if not resolved_target.is_relative_to(resolved_root): raise ValueError(f"target path escapes root_dir: {relative_path!r}")`.
     - Because both `resolved_root` and `resolved_target` have all symlinks expanded via `resolve(strict=True)`, any symlink component (directory or file) pointing outside `resolved_root` fails `is_relative_to(resolved_root)`.
     - Symlinks whose canonical target remains inside `resolved_root` pass `is_relative_to(resolved_root)`.
4. **Target file check**:
   - `if not resolved_target.is_file(): raise ValueError(f"target path is not a regular file: {relative_path!r}")`.
5. Return `resolved_target`.

### 3.4 Step 4 — Bounded Binary Read (`_read_bounded_bytes`)

Enforces REQ-12 and REQ-13 with TOCTOU-resilient memory bounding:

1. Open the canonicalized path in binary mode inside `try ... except OSError as exc:` -> raise `ValueError(...) from exc`:
   ```python
   with target_path.open("rb") as handle:
       st = os.fstat(handle.fileno())
       if not stat.S_ISREG(st.st_mode):
           raise ValueError(f"target path is not a regular file: {target_path}")
       if st.st_size > max_bytes:
           raise ValueError(
               f"manifest size {st.st_size} exceeds max_bytes limit of {max_bytes}"
           )
       raw_bytes = handle.read(max_bytes + 1)
   ```
2. Post-read bound check:
   ```python
   if len(raw_bytes) > max_bytes:
       raise ValueError(
           f"manifest payload exceeds max_bytes limit of {max_bytes}"
       )
   return raw_bytes
   ```
3. **Why both `fstat` and `read(max_bytes + 1)`**:
   - `fstat` fails fast before allocating buffers for obviously oversized files and verifies `S_ISREG` on the actual open file descriptor (preventing directory/FIFO reads).
   - `read(max_bytes + 1)` guarantees an upper memory bound even if the file grows concurrently after `fstat` or reports a misleading `st_size`.

### 3.5 Step 5 — Direct Strict JSON Validation

Enforces REQ-14 and REQ-15:

```python
return PluginManifest.model_validate_json(raw_bytes)
```

- Passes `bytes` directly to Pydantic v2's Rust-backed JSON parser (`pydantic_core`), avoiding `json.loads` and intermediate untyped Python dicts.
- Malformed UTF-8, invalid JSON syntax, `NaN`/`Infinity`, extra keys, type mismatches, and range violations all raise `pydantic.ValidationError` (a subclass of `ValueError`), which propagates directly to the caller.

---

## 4. Error Handling Contract

All failure modes raise `ValueError` (or its subclass `pydantic.ValidationError`):

| Failure Condition | Requirement | Exception Type | Stage |
| --- | --- | --- | --- |
| `max_bytes` is `bool`, non-`int`, `< 1`, or `> 1_048_576` | REQ-07 | `ValueError` | Pre-FS parameter validation |
| `root_dir` missing, broken, or not a directory | REQ-08 | `ValueError` | Root canonicalization |
| `relative_path` empty, contains `\x00`, or is absolute | REQ-09 | `ValueError` | Path syntax validation |
| `relative_path` contains `..` segment | REQ-10 | `ValueError` | Path syntax validation |
| Canonical target escapes `resolved_root` (e.g., symlink escape) | REQ-10, REQ-11 | `ValueError` | Containment check |
| Target missing, broken symlink, or not a regular file (e.g., directory) | REQ-12 | `ValueError` | Resolution / `fstat` check |
| File size `> max_bytes` (via `fstat` or `read(max_bytes + 1)`) | REQ-13 | `ValueError` | Bounded read (pre-parse) |
| Invalid JSON syntax, invalid UTF-8, `NaN`/`Infinity` | REQ-01, REQ-15 | `ValidationError` (`ValueError`) | `model_validate_json` |
| Extra keys, missing fields, type coercion attempts, out-of-range values | REQ-01..REQ-06 | `ValidationError` (`ValueError`) | `model_validate_json` |

---

## 5. Requirements Traceability Matrix

| Requirement | Implementation Location | Mechanism |
| --- | --- | --- |
| REQ-01 | `contracts.py:PluginManifest` | `ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)` |
| REQ-02 | `contracts.py:PluginManifest.plugin_id` | `Annotated[str, Field(min_length=1, max_length=64)]` |
| REQ-03 | `contracts.py:PluginManifest.version_major` | `Annotated[int, Field(ge=0, le=100)]` + `strict=True` + `allow_inf_nan=False` |
| REQ-04 | `contracts.py:PluginManifest.timeout_ms` | `Annotated[int, Field(ge=1, le=60_000)]` + `strict=True` + `allow_inf_nan=False` |
| REQ-05 | `contracts.py:PluginManifest.entrypoints` | `Annotated[tuple[Annotated[str, Field(min_length=1, max_length=128)], ...], Field(min_length=1, max_length=16)]` |
| REQ-06 | `contracts.py:PluginManifest` | `extra="forbid"` |
| REQ-07 | `loader.py:_validate_max_bytes` | Reject `bool`, non-`int`, `< 1`, `> 1_048_576` before FS access |
| REQ-08 | `loader.py:_resolve_root_dir` | `resolve(strict=True)` + `is_dir()` |
| REQ-09 | `loader.py:_resolve_confined_path` | Reject empty, `"\x00"`, `Path.is_absolute()` |
| REQ-10 | `loader.py:_resolve_confined_path` | Reject `".." in rel.parts` + `resolved_target.is_relative_to(resolved_root)` |
| REQ-11 | `loader.py:_resolve_confined_path` | `resolve(strict=True)` expands all symlink components + `is_relative_to` |
| REQ-12 | `loader.py:_resolve_confined_path`, `_read_bounded_bytes` | `resolve(strict=True)` + `is_file()` + `stat.S_ISREG(st.st_mode)` |
| REQ-13 | `loader.py:_read_bounded_bytes` | `fstat` size check + `handle.read(max_bytes + 1)` check prior to parse |
| REQ-14 | `loader.py:load_plugin_manifest` | Direct `PluginManifest.model_validate_json(raw_bytes)`; no `json.loads` |
| REQ-15 | `loader.py:load_plugin_manifest` | Unwrapped propagation of `ValidationError` / `ValueError` |

---

## 6. Verification & Test Plan (`tests/test_artifact_loader.py`)

The `pytest` suite will use `tmp_path` fixtures to test every requirement and acceptance scenario:

1. **Happy Path & Valid Boundaries**:
   - Nested relative path (`plugins/alpha/manifest.json`) returns `PluginManifest` with `entrypoints` as a `tuple[str, ...]`.
   - Exact lower and upper boundary values: `len(plugin_id) in {1, 64}`, `version_major in {0, 100}`, `timeout_ms in {1, 60_000}`, `len(entrypoints) in {1, 16}`, `len(entrypoint) in {1, 128}`.
   - Payload size equal to `max_bytes` succeeds.
   - In-root symlink (`root/alias.json -> real/manifest.json`) succeeds.
2. **Strict Schema Rejections**:
   - Extra metadata key (`"author": "team-x"`) raises `ValidationError`.
   - Coercion attempts (`"version_major": true`, `"timeout_ms": "5000"`, `"version_major": 1.0`, `"plugin_id": 123`, `"entrypoints": [123]`) raise `ValidationError`.
   - `NaN`, `Infinity`, `-Infinity` in JSON raise `ValidationError`.
   - Out-of-bounds values (`plugin_id` len 0/65, `version_major` -1/101, `timeout_ms` 0/60_001, `entrypoints` len 0/17, entrypoint item len 0/129) raise `ValidationError`.
   - Malformed JSON and invalid UTF-8 raise `ValidationError`.
3. **Path Containment & Filesystem Rejections**:
   - Relative traversal (`../secret.json`, `sub/../../secret.json`, `sub/../manifest.json`) raises `ValueError`.
   - Absolute paths (both outside and inside `root_dir`) raise `ValueError`.
   - Empty `relative_path` and null byte (`manifest.json\x00`) raise `ValueError`.
   - Symlink file escaping `root_dir` and symlink directory escaping `root_dir` raise `ValueError`.
   - Non-existent `root_dir`, file passed as `root_dir`, missing target file, and directory passed as target path raise `ValueError`.
4. **Byte Ceiling & Parameter Validation**:
   - File larger than `max_bytes` (e.g., 200 bytes with `max_bytes=100`, even if invalid JSON) raises `ValueError` (not `ValidationError`, proving rejection happens pre-parse).
   - Invalid `max_bytes` (`0`, `-1`, `1_048_577`, `True`, `False`) raises `ValueError` even if `root_dir` does not exist (proving validation occurs before FS access).
5. **Governance / Static Guarantee**:
   - AST or source inspection test confirming `src/artifact_loader/loader.py` does not call `json.loads` and invokes `model_validate_json`.
