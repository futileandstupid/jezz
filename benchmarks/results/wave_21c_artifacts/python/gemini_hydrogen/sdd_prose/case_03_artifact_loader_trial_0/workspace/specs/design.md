# design.md
# Architecture & Design: `artifact_loader`

## 1. Module Architecture

Target runtime: **Python 3.14**.

The `artifact_loader` package separates schema definition from filesystem I/O and containment enforcement:

```
src/
└── artifact_loader/
    ├── __init__.py       # Re-exports public symbols (PluginManifest, load_plugin_manifest)
    ├── contracts.py      # Strict Pydantic v2 data contract (PluginManifest)
    └── loader.py         # Path containment, bounded binary read, and direct JSON validation
tests/
└── test_artifact_loader.py  # pytest unit test suite covering REQ-01 through REQ-08
```

### Responsibility Boundaries
- **`contracts.py`**: Defines `PluginManifest` and all structural, type-strictness, and numeric/string range constraints. Contains no filesystem or I/O logic.
- **`loader.py`**: Validates `max_bytes` and `root_dir`, canonicalizes and confines `relative_path` inside `root_dir`, reads at most `max_bytes + 1` bytes to enforce the size ceiling without TOCTOU races, and delegates directly to `PluginManifest.model_validate_json`.
- **`__init__.py`**: Exposes `PluginManifest` and `load_plugin_manifest` as the package's public API.

---

## 2. Exact Public Definitions

### `src/artifact_loader/contracts.py`

```python
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field


class PluginManifest(BaseModel):
    """Validated plugin manifest contract."""

    model_config = ConfigDict(
        extra="forbid",
        strict=True,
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

**Constraint Guarantees (REQ-01, REQ-02):**
- `extra="forbid"`: Rejects any unexpected JSON keys.
- `strict=True`: Rejects `bool` (`true`/`false`), `str`, and `float` coercion for `int` fields (`version_major`, `timeout_ms`), and rejects non-string values for `str` fields.
- `allow_inf_nan=False`: Rejects `NaN`, `Infinity`, and `-Infinity` tokens.
- `tuple[...]` with `model_validate_json`: Pydantic v2 parses JSON arrays directly into immutable Python `tuple[str, ...]` under `strict=True`, enforcing `1..16` elements and `1..128` characters per element.

### `src/artifact_loader/loader.py`

```python
from pathlib import Path

from artifact_loader.contracts import PluginManifest

DEFAULT_MAX_BYTES: int = 65_536
MIN_MAX_BYTES: int = 1
MAX_ALLOWED_BYTES: int = 1_048_576


def load_plugin_manifest(
    root_dir: Path,
    relative_path: str,
    *,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> PluginManifest:
    ...
```

### `src/artifact_loader/__init__.py`

```python
from artifact_loader.contracts import PluginManifest
from artifact_loader.loader import load_plugin_manifest

__all__ = ["PluginManifest", "load_plugin_manifest"]
```

---

## 3. Algorithms & Execution Pipeline

`load_plugin_manifest` executes a strict, fail-fast pipeline so invalid parameters or escaping paths are rejected before any file content is read or parsed:

1. **Validate `max_bytes` (REQ-06)**
   - Check `type(max_bytes) is int` (or `isinstance(max_bytes, int) and not isinstance(max_bytes, bool)`), since `bool` is a subclass of `int` in Python.
   - Check `MIN_MAX_BYTES <= max_bytes <= MAX_ALLOWED_BYTES` (`1..1_048_576`).
   - On failure, raise `ValueError`.

2. **Validate & Canonicalize `root_dir` (REQ-03)**
   - Verify `isinstance(root_dir, Path)`; otherwise raise `ValueError`.
   - Resolve `canonical_root = root_dir.resolve(strict=True)` inside a `try ... except OSError` block, raising `ValueError` if `root_dir` does not exist or cannot be resolved.
   - Verify `canonical_root.is_dir()`; if not, raise `ValueError`.

3. **Validate `relative_path` & Enforce Containment (REQ-04)**
   - Verify `isinstance(relative_path, str)` and `relative_path != ""` (also reject null bytes `"\x00" in relative_path`).
   - Construct `rel = Path(relative_path)` and reject if `rel.is_absolute()`.
   - Compute `candidate = canonical_root / rel` and resolve with `canonical_target = candidate.resolve(strict=True)` inside `try ... except (OSError, RuntimeError)` (catching missing targets, broken symlinks, and symlink loops).
   - Verify `canonical_target.is_relative_to(canonical_root)` and `canonical_target != canonical_root`. Any path resolving outside `canonical_root` (via `../` or symlinks) raises `ValueError`.

4. **Verify Regular File (REQ-05)**
   - Verify `canonical_target.is_file()` (after `.resolve(strict=True)`, symlinks have been dereferenced, so this ensures the resolved target is a regular file rather than a directory, device, or FIFO). If false, raise `ValueError`.

5. **Bounded Binary Read (REQ-07)**
   - Open `canonical_target` in binary mode (`with canonical_target.open("rb") as fh:`).
   - Read `raw_bytes = fh.read(max_bytes + 1)`.
   - If `len(raw_bytes) > max_bytes`, raise `ValueError` immediately before parsing. Reading `max_bytes + 1` bytes directly bounds memory allocation and avoids `stat()`/`read()` TOCTOU races.

6. **Direct JSON Validation (REQ-08)**
   - Return `PluginManifest.model_validate_json(raw_bytes)`.
   - `json.loads` is never called.
   - Invalid UTF-8, malformed JSON, and schema violations raise `pydantic.ValidationError` (a subclass of `ValueError`).

---

## 4. Error Handling & Invariants

| Requirement | Failure Condition | Exception Raised | Notes |
| :--- | :--- | :--- | :--- |
| REQ-01 | Extra keys, `bool`/`str`/`float` coercion to `int`, `Inf`/`NaN` | `pydantic.ValidationError` (`ValueError`) | Enforced by `ConfigDict` |
| REQ-02 | Out-of-bounds `plugin_id`, `version_major`, `timeout_ms`, `entrypoints` | `pydantic.ValidationError` (`ValueError`) | Enforced by `Field` constraints |
| REQ-03 | `root_dir` missing, inaccessible, or not a directory | `ValueError` | Wrapped from `OSError` / `is_dir()` check |
| REQ-04 | Empty `relative_path`, absolute path, `../` or symlink escape, symlink loop | `ValueError` | Enforced via `is_absolute()`, `resolve(strict=True)`, `is_relative_to()` |
| REQ-05 | Resolved target is a directory or non-regular file | `ValueError` | Enforced via `is_file()` |
| REQ-06 | `max_bytes` is `bool`/non-`int` or outside `1..1_048_576` | `ValueError` | Checked before any filesystem access |
| REQ-07 | File payload exceeds `max_bytes` bytes | `ValueError` | Checked via `len(fh.read(max_bytes + 1)) > max_bytes` |
| REQ-08 | Invalid UTF-8 or malformed JSON syntax | `pydantic.ValidationError` (`ValueError`) | Raised directly by `model_validate_json` |

---

## 5. Verification Plan (`tests/test_artifact_loader.py`)

Unit tests using `pytest` and `tmp_path`:
1. **Happy Path**: Valid manifest inside `root_dir` (and nested subdirectory) returns `PluginManifest` with `entrypoints` as a `tuple[str, ...]`.
2. **Strict Schema (REQ-01)**: Reject unknown keys, `bool` (`true`/`false`) for `version_major`/`timeout_ms`, stringified ints (`"1000"`), floats (`1.0`), and `NaN`/`Infinity`.
3. **Field Bounds (REQ-02)**: Boundary and out-of-range tests for `plugin_id` (`0`, `1`, `64`, `65`), `version_major` (`-1`, `0`, `100`, `101`), `timeout_ms` (`0`, `1`, `60_000`, `60_001`), and `entrypoints` (`0`, `1`, `16`, `17` items; item lengths `0`, `1`, `128`, `129`).
4. **Root & Regular File Checks (REQ-03, REQ-05)**: Missing `root_dir`, `root_dir` as a regular file, missing target file, target path pointing to a directory.
5. **Path Containment (REQ-04)**: Empty `relative_path`, absolute path outside `root_dir`, `../` traversal escaping `root_dir`, symlink inside `root_dir` pointing outside `root_dir` (rejected), and symlink inside `root_dir` pointing to a valid file inside `root_dir` (accepted).
6. **Bounded Read & `max_bytes` (REQ-06, REQ-07)**: `max_bytes` as `bool`, `0`, `-1`, `1_048_577`; payload of exact `max_bytes` succeeds; payload of `max_bytes + 1` raises `ValueError` before JSON parsing (verified even with invalid JSON content).
7. **Malformed JSON & Invalid UTF-8 (REQ-08)**: Truncated JSON and invalid UTF-8 byte sequences raise `ValidationError` (`ValueError`).
