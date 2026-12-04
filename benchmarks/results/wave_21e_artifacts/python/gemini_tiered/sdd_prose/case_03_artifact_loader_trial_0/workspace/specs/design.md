# Design Document: `artifact_loader`

## 1. Architecture & Module Structure

The `artifact_loader` package separates strict schema definition from root-confined filesystem I/O:

```
src/
  artifact_loader/
    __init__.py          # Public package exports (PluginManifest, load_plugin_manifest)
    contracts.py         # Strict Pydantic v2 data model (PluginManifest)
    loader.py            # Root-confined path resolution, bounded read, direct JSON validation
tests/
  test_artifact_loader.py  # Unit & security boundary tests
```

### Module Responsibilities
- **`src/artifact_loader/contracts.py`**: Defines the strict `PluginManifest` Pydantic v2 schema and field constraints. Contains no filesystem or I/O logic.
- **`src/artifact_loader/loader.py`**: Defines `load_plugin_manifest` and focused internal helpers (`_validate_max_bytes`, `_resolve_confined_path`, `_read_bounded_bytes`). Enforces `max_bytes` bounds, canonical root confinement, bounded reads, and direct `PluginManifest.model_validate_json` parsing without importing or calling `json`.
- **`src/artifact_loader/__init__.py`**: Re-exports `PluginManifest` and `load_plugin_manifest` via `__all__`.

---

## 2. Exact Public Types & Function Signatures

### `src/artifact_loader/contracts.py`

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
- `strict=True`: Disables implicit type coercions (e.g., `bool` or `str` for `int` fields, or non-strings for `str` fields). In JSON mode (`model_validate_json`), Pydantic v2 accepts JSON arrays for `tuple[...]` fields while strictly validating element types and constraints.
- `extra="forbid"`: Rejects any undeclared JSON key with `pydantic.ValidationError`.
- `allow_inf_nan=False`: Rejects `NaN`, `Infinity`, and `-Infinity` numeric literals.

### `src/artifact_loader/loader.py`

```python
from pathlib import Path
from artifact_loader.contracts import PluginManifest

DEFAULT_MAX_BYTES: int = 65_536
MIN_MAX_BYTES: int = 1
MAX_MAX_BYTES: int = 1_048_576


def load_plugin_manifest(
    root_dir: Path,
    relative_path: str,
    *,
    max_bytes: int = 65_536,
) -> PluginManifest:
    ...
```

---

## 3. Core Algorithms & Control Flow

`load_plugin_manifest` executes a fail-fast pipeline so invalid arguments or path escapes never touch target files, and oversized files never reach JSON parsing:

```text
1. Validate max_bytes (type & range [1, 1_048_576])
2. Canonicalize & verify root_dir (must be an existing directory)
3. Validate relative_path (non-empty str, no NUL bytes, not absolute)
4. Join & canonicalize target path (resolve symlinks & '..')
5. Verify target containment within canonical root_dir via is_relative_to
6. Verify target exists (FileNotFoundError) and is a regular file (ValueError)
7. Read at most max_bytes + 1 bytes in binary mode; reject if len > max_bytes
8. Parse & validate directly via PluginManifest.model_validate_json(raw_bytes)
```

### Step 1: `_validate_max_bytes(max_bytes: int) -> int`
1. Reject `bool` explicitly (`isinstance(max_bytes, bool)`) since `bool` subclasses `int` in Python.
2. Reject any non-`int` value (`not isinstance(max_bytes, int)`).
3. Reject values outside `[1, 1_048_576]` (`max_bytes < MIN_MAX_BYTES or max_bytes > MAX_MAX_BYTES`).
4. Raise a descriptive `ValueError` on any violation prior to filesystem access.

### Steps 2-6: `_resolve_confined_path(root_dir: Path, relative_path: str) -> Path`
1. **Root validation**:
   - Verify `isinstance(root_dir, Path)`; raise `ValueError` otherwise.
   - Canonicalize `canonical_root = root_dir.resolve()`.
   - If `not canonical_root.exists()` or `not canonical_root.is_dir()`, raise `ValueError`.
2. **Relative path input validation**:
   - Verify `isinstance(relative_path, str)` and `relative_path != ""`; raise `ValueError` otherwise.
   - Reject null bytes (`"\x00" in relative_path`) with `ValueError`.
   - Construct `rel = Path(relative_path)` and reject absolute paths (`rel.is_absolute()`) with `ValueError`.
3. **Canonicalization & containment check (before existence check)**:
   - Compute `candidate = canonical_root / rel`.
   - Canonicalize via `resolved = candidate.resolve(strict=False)` to expand `..` segments and symlinks.
   - Verify `resolved.is_relative_to(canonical_root)`. If `False`, raise `ValueError` immediately without probing existence or reading the file.
   - Symlinks inside `root_dir` whose canonical target remains inside `canonical_root` pass `is_relative_to(canonical_root)` and are permitted.
4. **Target file verification**:
   - If `not resolved.exists()`, raise `FileNotFoundError`.
   - If `not resolved.is_file()` (e.g., directory, FIFO, socket, or `canonical_root` itself via `.`), raise `ValueError`.

### Step 7: `_read_bounded_bytes(path: Path, max_bytes: int) -> bytes`
1. Open `path` in binary mode (`path.open("rb")`).
2. Read `raw = handle.read(max_bytes + 1)` to enforce the ceiling independently of `stat()` size races.
3. If `len(raw) > max_bytes`, raise a descriptive `ValueError` without invoking JSON parsing.
4. Return `raw`.

### Step 8: Direct Schema Validation
- Return `PluginManifest.model_validate_json(raw)` directly on the bounded `bytes` buffer.
- Do not import or call `json.loads` anywhere in `src/artifact_loader/loader.py`.
- Propagate `pydantic.ValidationError` (a `ValueError` subclass) directly without swallowing exceptions.

---

## 4. Error-Handling Behavior

| Condition | Exception Raised | Notes |
| --- | --- | --- |
| `max_bytes` is `bool`, non-`int`, `< 1`, or `> 1_048_576` | `ValueError` | Checked before any filesystem access |
| `root_dir` is not a `Path`, missing, or not a directory | `ValueError` | Checked before resolving `relative_path` |
| `relative_path` is not `str`, empty, contains NUL, or is absolute | `ValueError` | Blocks outside absolute paths and malformed inputs |
| Canonical target escapes `root_dir` (`../` or escaping symlink) | `ValueError` | Checked before `exists()` and before file open |
| Canonical target inside `root_dir` does not exist | `FileNotFoundError` | Raised only after containment succeeds |
| Canonical target inside `root_dir` is a directory or non-regular file | `ValueError` | Prevents reading directories or special files |
| Target file byte length `> max_bytes` | `ValueError` | Checked after bounded `read(max_bytes + 1)`, before parsing |
| Malformed JSON, invalid UTF-8, `NaN`/`Infinity`, extra keys, coercion, or boundary violation | `pydantic.ValidationError` | Propagated directly from `model_validate_json` |

---

## 5. Security & Constitutional Compliance

- **Article I (Specification Primacy)**: Exact package paths, `PluginManifest` fields/constraints, and `load_plugin_manifest(root_dir: Path, relative_path: str, *, max_bytes: int = 65_536) -> PluginManifest` signature are preserved verbatim.
- **Article II (Type Safety)**: Targets Python 3.14 with explicit type annotations and Pydantic v2 `BaseModel`.
- **Article IV (Security & Input Containment)**: Canonicalizes `root_dir` and target paths via `Path.resolve()`, enforces `is_relative_to(canonical_root)` prior to existence/read checks, blocks `../`, absolute paths, NUL bytes, and escaping symlinks, and rejects extra JSON keys via `extra="forbid"`.
- **Article V (Fault Handling & Bounded Execution)**: Reads at most `max_bytes + 1` bytes, validates `max_bytes` in `[1, 1_048_576]`, and raises descriptive errors without swallowing exceptions.
- **Article VI (Cohesion)**: Separates schema contracts (`contracts.py`) from secure loading (`loader.py`) using focused helper functions.

---

## 6. Verification & Test Strategy (`tests/test_artifact_loader.py`)

Unit tests executable with `pytest` will cover:
1. **Happy Path**: Loading `plugins/sample/manifest.json` and asserting all fields including `entrypoints` as a `tuple[str, ...]`.
2. **Strict Schema Enforcement**: Extra keys, `bool`/`str` coercion for `int` fields, non-string `str` fields, `NaN`/`Infinity`/`-Infinity`, and malformed JSON.
3. **Field Boundaries**: Inclusive valid boundaries (`plugin_id` len 1 and 64; `version_major` 0 and 100; `timeout_ms` 1 and 60_000; `entrypoints` 1 and 16 items of len 1 and 128) and out-of-bounds rejections (0/65, -1/101, 0/60_001, 0/17 items, item len 0/129).
4. **Path Confinement & Symlinks**: `../` traversal, outside absolute path, empty/NUL path, invalid `root_dir`, missing file (`FileNotFoundError`), directory target (`ValueError`), escaping symlink (`ValueError`), and internal symlink (`current.json -> v1/manifest.json`) succeeding.
5. **`max_bytes` & Bounded Read**: Invalid `max_bytes` (`0`, `-1`, `1_048_577`, `True`, `False`, `'128'`), exact `max_bytes` succeeding, and `max_bytes + 1` raising `ValueError` without calling `PluginManifest.model_validate_json`.
6. **No `json.loads`**: Verifying `src/artifact_loader/loader.py` neither imports nor calls `json.loads` and delegates directly to `PluginManifest.model_validate_json`.
