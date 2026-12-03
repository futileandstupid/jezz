# Design Document: `artifact_loader`

## 1. Architecture & Module Layout

`artifact_loader` is a minimal, strictly typed Python 3.14 package with clear separation between schema contracts and filesystem I/O containment:

```
src/artifact_loader/
├── __init__.py      # Public package surface: PluginManifest, load_plugin_manifest
├── contracts.py     # Strict Pydantic v2 data model (PluginManifest)
└── loader.py        # Path-contained, byte-bounded manifest loader (load_plugin_manifest)
tests/
└── test_artifact_loader.py  # pytest unit & security verification suite
```

### Architectural Boundaries & Cohesion (Article VI)
- **`contracts.py`** has zero filesystem or `json` stdlib dependencies. It owns exclusively the declarative Pydantic v2 schema and field-level invariants.
- **`loader.py`** depends only on `pathlib.Path` and `artifact_loader.contracts.PluginManifest`. It owns parameter validation, canonical path containment, bounded binary I/O, and delegation to `PluginManifest.model_validate_json`.
- **`__init__.py`** re-exports only the public API via `__all__`.

---

## 2. Exact Public Definitions

### 2.1 `src/artifact_loader/__init__.py`

```python
from artifact_loader.contracts import PluginManifest
from artifact_loader.loader import load_plugin_manifest

__all__ = ["PluginManifest", "load_plugin_manifest"]
```

### 2.2 `src/artifact_loader/contracts.py`

```python
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

Entrypoint = Annotated[str, Field(min_length=1, max_length=128)]


class PluginManifest(BaseModel):
    """Strictly validated plugin manifest contract."""

    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        allow_inf_nan=False,
        frozen=True,
    )

    plugin_id: str = Field(min_length=1, max_length=64)
    version_major: int = Field(ge=0, le=100)
    timeout_ms: int = Field(ge=1, le=60_000)
    entrypoints: tuple[Entrypoint, ...] = Field(min_length=1, max_length=16)
```

#### Contract Behavior Notes
- `extra="forbid"` rejects any unrecognized JSON keys (`REQ-001`).
- `strict=True` disables implicit coercion: booleans (`true`/`false`), numeric strings (`"1"`), and floats (`1.0`) are rejected for `int` fields; non-string values are rejected for `str` fields (`REQ-001`, `REQ-002`, `REQ-003`, `REQ-004`).
- `allow_inf_nan=False` rejects `NaN`, `Infinity`, and `-Infinity` (`REQ-001`, `REQ-003`, `REQ-004`).
- `frozen=True` makes instances immutable after validation.
- In Pydantic v2, `PluginManifest.model_validate_json(...)` natively deserializes JSON arrays into `tuple[Entrypoint, ...]` even under `strict=True`, while enforcing `min_length=1`, `max_length=16` on the tuple and `min_length=1`, `max_length=128` on each `str` element (`REQ-005`).

### 2.3 `src/artifact_loader/loader.py`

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

Internal helper functions (private to `loader.py`, single responsibility each):
- `_validate_max_bytes(max_bytes: int) -> None`
- `_resolve_root_dir(root_dir: Path) -> Path`
- `_resolve_contained_file(canonical_root: Path, relative_path: str) -> Path`
- `_read_bounded_bytes(file_path: Path, max_bytes: int) -> bytes`

---

## 3. Algorithms & Execution Flow

`load_plugin_manifest` executes a strict 5-stage pipeline. Failure at any stage immediately raises `ValueError` (or `pydantic.ValidationError`, a subclass of `ValueError`) without executing subsequent stages.

### Stage 1: Validate `max_bytes` (`REQ-006`)
1. Reject `bool` explicitly because `isinstance(True, int)` is `True` in Python:
   ```python
   if isinstance(max_bytes, bool) or not isinstance(max_bytes, int):
       raise ValueError(f"max_bytes must be an int, got {type(max_bytes).__name__}")
   ```
2. Enforce inclusive bounds `[1, 1_048_576]`:
   ```python
   if not (MIN_MAX_BYTES <= max_bytes <= MAX_MAX_BYTES):
       raise ValueError(
           f"max_bytes must be between {MIN_MAX_BYTES} and {MAX_MAX_BYTES}, got {max_bytes}"
       )
   ```

### Stage 2: Canonicalize & Validate `root_dir` (`REQ-007`)
1. Verify `isinstance(root_dir, Path)` (raise `ValueError` otherwise).
2. Canonicalize via `canonical_root = root_dir.resolve()` (catching `OSError` and raising `ValueError` with `from exc`).
3. Verify `canonical_root.exists() and canonical_root.is_dir()`; if not, raise `ValueError(f"root_dir does not exist or is not a directory: {root_dir}")`.

### Stage 3: Validate `relative_path` & Enforce Containment (`REQ-008`, `REQ-009`)
1. Validate `relative_path` is a non-empty `str` with no NUL bytes:
   - `if not isinstance(relative_path, str) or not relative_path:` -> raise `ValueError("relative_path must be a non-empty string")`
   - `if "\x00" in relative_path:` -> raise `ValueError("relative_path must not contain NUL bytes")`
2. Construct and canonicalize the target path:
   - `candidate = (canonical_root / relative_path).resolve()`
   - Wrap `.resolve()` in `try ... except OSError as exc: raise ValueError(...) from exc` to handle symlink loops (`ELOOP`) or invalid OS paths cleanly.
   - Note on `Path.__truediv__`: if `relative_path` is an outside absolute path (e.g. `"/etc/passwd"`), `canonical_root / relative_path` evaluates to `Path("/etc/passwd")`, which is then caught by the containment check below.
3. Enforce canonical containment:
   - `if not candidate.is_relative_to(canonical_root):` -> raise `ValueError(f"Path escapes root_dir: {relative_path!r}")`
   - This single canonical check blocks `../` traversals, outside absolute paths, and symlinks whose targets resolve outside `canonical_root`, while permitting symlinks inside `root_dir` whose targets remain within `canonical_root`.
4. Enforce regular file existence (`REQ-009`):
   - `if not candidate.exists():` -> raise `ValueError(f"Manifest file does not exist: {relative_path!r}")`
   - `if not candidate.is_file():` -> raise `ValueError(f"Manifest path is not a regular file: {relative_path!r}")`
   - Because `candidate` is already canonicalized via `resolve()`, `candidate.is_file()` checks `S_ISREG` on the target, rejecting directories, FIFOs, sockets, and device nodes.

### Stage 4: Pre-Parse Bounded Read (`REQ-010`)
1. Open `candidate` in binary mode (`with candidate.open("rb") as handle:`) and read at most `max_bytes + 1` bytes:
   ```python
   payload = handle.read(max_bytes + 1)
   ```
2. Check size before any parsing:
   ```python
   if len(payload) > max_bytes:
       raise ValueError(
           f"Manifest file exceeds max_bytes limit of {max_bytes} bytes: {relative_path!r}"
       )
   ```
3. Catch `OSError` during open/read and re-raise as `ValueError(...) from exc` so callers always receive a descriptive `ValueError` without swallowing errors (`REQ-012`).
4. **Why `read(max_bytes + 1)` instead of `stat().st_size` alone:** Reading `max_bytes + 1` bytes directly bounds memory allocation to `O(max_bytes)` and prevents TOCTOU races where a file grows between `stat()` and `read()`.

### Stage 5: Direct Pydantic JSON Validation (`REQ-011`)
1. Pass raw `bytes` directly to Pydantic's Rust-backed JSON parser and strict validator:
   ```python
   return PluginManifest.model_validate_json(payload)
   ```
2. `json.loads` is never imported or called anywhere in `artifact_loader`.
3. Any JSON syntax error, invalid UTF-8, forbidden extra key, type coercion attempt, non-finite number, or field bound violation raises `pydantic.ValidationError` (which inherits from `ValueError`).

---

## 4. Error-Handling & Security Matrix

| Failure Condition | Requirement | Exception Raised | Notes |
|---|---|---|---|
| `max_bytes` is `bool`, non-`int`, `< 1`, or `> 1_048_576` | REQ-006 | `ValueError` | Checked before any filesystem access |
| `root_dir` missing, not a directory, or not a `Path` | REQ-007 | `ValueError` | Canonicalized via `resolve()` |
| `relative_path` empty, non-`str`, or contains `\x00` | REQ-008 | `ValueError` | Rejected before path joining |
| `../` traversal, outside absolute path, escaping symlink | REQ-008 | `ValueError` | Blocked by `candidate.is_relative_to(canonical_root)` |
| Symlink loop (`ELOOP`) or unreadable path (`OSError`) | REQ-008, REQ-012 | `ValueError` | Chained via `from exc` |
| Target missing or is a directory / non-regular file | REQ-009 | `ValueError` | Checked via `exists()` and `is_file()` |
| Payload length `> max_bytes` | REQ-010 | `ValueError` | Raised before `model_validate_json` is called |
| Extra JSON keys, invalid JSON, `NaN`/`Infinity` | REQ-001, REQ-011 | `pydantic.ValidationError` (`ValueError`) | Enforced by `ConfigDict` |
| `bool`/`str`/`float` for `int` fields | REQ-001, REQ-003, REQ-004 | `pydantic.ValidationError` (`ValueError`) | Enforced by `strict=True` |
| Out-of-range `plugin_id`, `version_major`, `timeout_ms`, `entrypoints` | REQ-002..REQ-005 | `pydantic.ValidationError` (`ValueError`) | Enforced by `Field` constraints |

---

## 5. Verification Strategy (`tests/test_artifact_loader.py`)

All tests use `pytest` and `tmp_path` with zero external network or global filesystem side effects:

1. **Contract Unit Tests (`contracts.py`):**
   - Valid nominal manifest and exact lower/upper boundary values (`plugin_id` length 1 & 64, `version_major` 0 & 100, `timeout_ms` 1 & 60_000, `entrypoints` count 1 & 16, entrypoint length 1 & 128).
   - Rejection of extra keys (`extra="forbid"`), immutability (`frozen=True`), boolean/string/float coercion for `int` fields, non-finite numbers (`NaN`, `Infinity`, `-Infinity`), malformed JSON, and every out-of-range field boundary.
2. **Loader Functional & Containment Tests (`loader.py`):**
   - Nominal nested load (`plugins/alpha/manifest.json`).
   - `../` parent-directory traversal rejection.
   - Outside absolute path rejection.
   - Escaping symlink rejection (`root_dir / "link.json"` -> outside file).
   - Internal symlink acceptance (`root_dir / "current.json"` -> `root_dir / "v1" / "manifest.json"`).
   - Invalid `root_dir` (missing or regular file), empty `relative_path`, NUL byte in `relative_path`, missing target file, and directory target.
3. **Bounded Read & Direct Validation Tests (`loader.py`):**
   - Exact `max_bytes` payload succeeds; `max_bytes + 1` raises `ValueError` and monkeypatching `PluginManifest.model_validate_json` confirms it is never invoked.
   - Invalid `max_bytes` values (`0`, `-10`, `1_048_577`, `True`, `False`) raise `ValueError`.
   - Monkeypatching `json.loads` to raise `AssertionError` verifies `load_plugin_manifest` succeeds without calling `json.loads`.
