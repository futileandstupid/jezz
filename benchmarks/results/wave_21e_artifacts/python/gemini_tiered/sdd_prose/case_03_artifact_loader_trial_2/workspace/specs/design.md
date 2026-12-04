# Design Document: `artifact_loader`

## 1. Architecture Overview

The `artifact_loader` package provides a two-module architecture targeting Python 3.14 and Pydantic v2:

1. **`artifact_loader.contracts`** (`src/artifact_loader/contracts.py`): Defines the immutable-by-contract, strictly validated `PluginManifest` Pydantic model.
2. **`artifact_loader.loader`** (`src/artifact_loader/loader.py`): Implements filesystem containment, path canonicalization, bounded binary I/O, and direct Pydantic JSON validation via `load_plugin_manifest`.
3. **`artifact_loader`** (`src/artifact_loader/__init__.py`): Re-exports the public API (`PluginManifest`, `load_plugin_manifest`).

### Data Flow

```text
load_plugin_manifest(root_dir, relative_path, *, max_bytes=65_536)
  │
  ├─► 1. Validate `max_bytes` (strict int, 1..1_048_576) — no FS access on failure
  ├─► 2. Validate & canonicalize `root_dir` (must exist and be a directory)
  ├─► 3. Validate `relative_path` (non-empty, non-whitespace, no NUL, relative, no `..`)
  ├─► 4. Resolve candidate path & verify containment inside canonical `root_dir`
  ├─► 5. Open canonical file in binary mode, verify regular file via `fstat`, bounded read (`max_bytes + 1`)
  └─► 6. Validate raw bytes via `PluginManifest.model_validate_json(raw_bytes)` (no `json.loads`)
```

---

## 2. Package Layout & Exact Public API Definitions

All module paths, class names, field names, and function signatures match `spec.md` verbatim:

```text
src/
  artifact_loader/
    __init__.py
    contracts.py
    loader.py
tests/
  test_artifact_loader.py
```

### 2.1 `src/artifact_loader/contracts.py`

```python
from typing import Annotated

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
    entrypoints: tuple[Annotated[str, Field(min_length=1, max_length=128)], ...] = Field(
        min_length=1,
        max_length=16,
    )
```

#### Contract Notes
- `extra="forbid"` rejects any unknown JSON keys with `pydantic.ValidationError` (REQ-006).
- `strict=True` prevents implicit coercions: `bool` (`true`/`false`), numeric strings (`"5000"`), and `float` (`1.0`) are rejected for `int` fields; non-strings are rejected for `str` fields (REQ-003, REQ-004, REQ-007).
- `allow_inf_nan=False` rejects `NaN`, `Infinity`, and `-Infinity` (REQ-007).
- In Pydantic v2 `model_validate_json`, JSON arrays deserialize natively into `tuple[str, ...]` under `strict=True`, while each element is validated against `min_length=1, max_length=128` and the tuple length is bounded to `1..16` (REQ-005).

### 2.2 `src/artifact_loader/loader.py`

```python
from pathlib import Path
from typing import Final

from artifact_loader.contracts import PluginManifest

MIN_MAX_BYTES: Final[int] = 1
DEFAULT_MAX_BYTES: Final[int] = 65_536
MAX_MAX_BYTES: Final[int] = 1_048_576


def load_plugin_manifest(
    root_dir: Path,
    relative_path: str,
    *,
    max_bytes: int = 65_536,
) -> PluginManifest: ...
```

Internal helper functions (private, cohesive, single-responsibility):
- `_validate_max_bytes(max_bytes: int) -> None`
- `_canonicalize_root_dir(root_dir: Path) -> Path`
- `_resolve_contained_path(canonical_root: Path, relative_path: str) -> Path`
- `_read_bounded_bytes(target_path: Path, max_bytes: int) -> bytes`

### 2.3 `src/artifact_loader/__init__.py`

```python
from artifact_loader.contracts import PluginManifest
from artifact_loader.loader import load_plugin_manifest

__all__ = ["PluginManifest", "load_plugin_manifest"]
```

---

## 3. Algorithms & Control Flow

### 3.1 `max_bytes` Validation (`_validate_max_bytes`)

Executed **first**, prior to any filesystem access (REQ-008):

1. Check `isinstance(max_bytes, bool) or not isinstance(max_bytes, int)` -> raise `ValueError("max_bytes must be an integer (not bool)")`.
2. Check `max_bytes < MIN_MAX_BYTES or max_bytes > MAX_MAX_BYTES` -> raise `ValueError(f"max_bytes must be between {MIN_MAX_BYTES} and {MAX_MAX_BYTES} inclusive")`.

### 3.2 Root Directory Canonicalization (`_canonicalize_root_dir`)

Enforces REQ-009:

1. Verify `isinstance(root_dir, Path)`; otherwise raise `ValueError("root_dir must be a pathlib.Path")`.
2. Canonicalize with `canonical_root = root_dir.resolve(strict=True)` inside a `try ... except OSError as exc:` block, raising `ValueError(f"root_dir does not exist or cannot be resolved: {root_dir}") from exc`.
3. Verify `canonical_root.is_dir()`; if false, raise `ValueError(f"root_dir is not a directory: {root_dir}")`.
4. Return `canonical_root`.

### 3.3 Relative Path Validation & Containment (`_resolve_contained_path`)

Enforces REQ-010, REQ-011, REQ-012, REQ-013:

1. Verify `isinstance(relative_path, str)`; otherwise raise `ValueError("relative_path must be a str")`.
2. Reject empty or whitespace-only strings: `if not relative_path or not relative_path.strip(): raise ValueError(...)`.
3. Reject NUL bytes: `if "\x00" in relative_path: raise ValueError(...)`.
4. Parse `rel = Path(relative_path)`.
5. Reject absolute paths or paths with root/drive anchors: `if rel.is_absolute() or rel.drive or rel.root: raise ValueError(...)`.
6. Reject parent-directory traversal segments: `if ".." in rel.parts: raise ValueError(...)`.
7. Construct `candidate = canonical_root / rel`.
8. Canonicalize with `resolved = candidate.resolve(strict=False)` (catching `OSError` / `RuntimeError` such as symlink loops and raising `ValueError`).
   - Using `strict=False` ensures that a **broken symlink pointing outside `canonical_root`** is still canonicalized to its out-of-root target and caught by the containment check below, guaranteeing `ValueError` (REQ-012, REQ-013).
9. Check containment: `if not resolved.is_relative_to(canonical_root): raise ValueError(...)`.
10. Reject targeting the root directory itself: `if resolved == canonical_root: raise ValueError(...)`.
11. Check target existence and type:
    - If `not resolved.exists()`: raise `ValueError(f"Manifest file does not exist: {relative_path}")`.
    - If `not resolved.is_file()`: raise `ValueError(f"Manifest path is not a regular file: {relative_path}")`.
12. Return `resolved`.

Note on internal symlinks: Because `resolved = candidate.resolve(strict=False)` follows symlinks and then checks `resolved.is_relative_to(canonical_root)`, a symlink inside `root_dir` whose canonical target is a regular file strictly inside `canonical_root` is **permitted**, while any file symlink or intermediate directory symlink pointing outside `canonical_root` is **rejected** with `ValueError`.

### 3.4 Bounded Binary Read (`_read_bounded_bytes`)

Enforces REQ-014 without unbounded memory allocation:

1. Open `target_path` in binary mode (`with target_path.open("rb") as fh:`).
2. Inspect the open file descriptor with `st = os.fstat(fh.fileno())`:
   - Verify `stat.S_ISREG(st.st_mode)`; if not a regular file (e.g., FIFO, device, directory), raise `ValueError("Manifest target is not a regular file")`.
   - Fast-fail check: `if st.st_size > max_bytes: raise ValueError(f"Manifest exceeds max_bytes limit of {max_bytes}")`.
3. Perform a bounded read of `raw_bytes = fh.read(max_bytes + 1)`.
   - This guards against files that grow between `fstat` and `read` (TOCTOU) and guarantees at most `max_bytes + 1` bytes are ever allocated in memory.
4. Check `if len(raw_bytes) > max_bytes: raise ValueError(f"Manifest exceeds max_bytes limit of {max_bytes}")`.
5. Return `raw_bytes`.

### 3.5 Direct Pydantic JSON Validation

Enforces REQ-015 and REQ-016:

1. In `load_plugin_manifest`, after `_read_bounded_bytes` returns `raw_bytes`, immediately execute:
   ```python
   return PluginManifest.model_validate_json(raw_bytes)
   ```
2. The `json` standard-library module is **never imported** and `json.loads` is **never called**.
3. `pydantic.ValidationError` is **not caught**; it propagates directly to the caller with full structured error details.

---

## 4. Error Handling Contract

| Condition | Exception Type | Stage |
| --- | --- | --- |
| `max_bytes` is `bool`, non-`int`, `< 1`, or `> 1_048_576` | `ValueError` | Pre-FS parameter check |
| `root_dir` missing, unresolvable, or not a directory | `ValueError` | Root canonicalization |
| `relative_path` empty, whitespace-only, contains `\x00`, absolute, or contains `..` | `ValueError` | Relative path validation |
| `relative_path` or symlink (including broken symlink / symlink loop) escapes `root_dir` | `ValueError` | Containment check |
| Resolved target inside `root_dir` does not exist or is not a regular file | `ValueError` | Target verification |
| File size or bytes read exceed `max_bytes` | `ValueError` | Bounded read (prior to parsing) |
| Malformed JSON, extra keys, type coercion (`bool`/`str`/`float`), `NaN`/`Infinity`, or out-of-range fields | `pydantic.ValidationError` | `PluginManifest.model_validate_json` |

No `except Exception: pass` or silent fallbacks are permitted anywhere in the codebase.

---

## 5. Governance & Requirements Traceability

| Requirement / Article | Design Mechanism |
| --- | --- |
| Article I (Specification Primacy) | Exact package paths, class/field names, and function signatures preserved. |
| Article II (Type Safety, Python 3.14) | Explicit type annotations on all public/private functions; `pydantic.BaseModel` with `Annotated` + `Field`. |
| Article IV (Security & Input Containment) | Canonical `Path.resolve` + `is_relative_to`, explicit `..`/absolute/NUL checks, `extra="forbid"`. |
| Article V (Fault Handling & Bounded Execution) | Descriptive `ValueError` on invalid inputs; bounded `read(max_bytes + 1)`; no swallowed exceptions; symlink loop `RuntimeError` caught and raised as `ValueError`. |
| Article VI (Cohesion) | `contracts.py` owns data schema; `loader.py` owns secure I/O and validation orchestration via small focused helpers. |
| REQ-001..007 | `PluginManifest` config (`extra="forbid"`, `strict=True`, `allow_inf_nan=False`) and `Field` constraints. |
| REQ-008..013 | `_validate_max_bytes`, `_canonicalize_root_dir`, `_resolve_contained_path`. |
| REQ-014..016 | `_read_bounded_bytes` + direct `PluginManifest.model_validate_json(raw_bytes)`. |
| REQ-017 / Article VII | Comprehensive `pytest` suite in `tests/test_artifact_loader.py`. |

---

## 6. Verification & Test Plan (`tests/test_artifact_loader.py`)

Unit tests using `pytest` and `tmp_path` will cover:

1. **Happy Path & Boundaries**:
   - Valid manifest load from nested relative path inside `root_dir`.
   - Exact minimum and maximum boundary values for `plugin_id` (len 1, 64), `version_major` (0, 100), `timeout_ms` (1, 60_000), `entrypoints` (count 1, 16; item len 1, 128).
   - Exact `max_bytes` boundary (`len(payload) == max_bytes` succeeds).
   - Internal symlink resolving strictly inside `root_dir` succeeds.
2. **Strict Schema Rejections (`pydantic.ValidationError`)**:
   - Unexpected/extra fields.
   - Boolean (`true`/`false`), numeric string (`"5000"`), and float (`1.0`) for `int` fields.
   - Non-finite literals (`NaN`, `Infinity`, `-Infinity`).
   - Out-of-range values: empty `plugin_id`, len 65 `plugin_id`, `version_major` `-1` and `101`, `timeout_ms` `0` and `60_001`, empty `entrypoints`, 17 `entrypoints`, empty entrypoint string `""`, len 129 entrypoint string.
   - Malformed JSON syntax.
3. **Filesystem Containment & Path Escapes (`ValueError`)**:
   - `../secret.json` and nested `subdir/../../secret.json`.
   - Absolute paths (both outside `root_dir` and inside `root_dir`).
   - Empty, whitespace-only, and NUL-byte `relative_path`.
   - Missing `root_dir` and file-as-`root_dir`.
   - Escaping file symlink, escaping intermediate directory symlink, and escaping broken symlink.
   - Missing file inside `root_dir` and directory target inside `root_dir`.
4. **Bounded Read Ceiling & Direct `model_validate_json` Enforcement**:
   - Invalid `max_bytes` (`0`, `-1`, `1_048_577`, `True`, `False`, `10.5`) raise `ValueError` before touching the filesystem.
   - Payload of `max_bytes + 1` bytes (e.g., 129 with `max_bytes=128`, and 65_537 with default) raises `ValueError` **before** `PluginManifest.model_validate_json` is called (verified via `monkeypatch`).
   - Patching `json.loads` to raise `AssertionError` confirms `load_plugin_manifest` never invokes `json.loads` and validates directly via `PluginManifest.model_validate_json`.
