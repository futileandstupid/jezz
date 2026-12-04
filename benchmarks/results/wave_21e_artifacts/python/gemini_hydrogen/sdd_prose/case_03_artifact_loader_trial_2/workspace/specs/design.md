# design.md
# Design: `artifact_loader`

## 1. Architecture Overview

`artifact_loader` is a focused Python 3.14 package structured into two runtime modules and one test suite:

- `src/artifact_loader/contracts.py`: Defines the strict Pydantic v2 data contract `PluginManifest`.
- `src/artifact_loader/loader.py`: Implements `load_plugin_manifest`, enforcing input bounds, path canonicalization and root-directory containment, bounded binary file reads, and direct JSON validation.
- `tests/test_artifact_loader.py`: `pytest` unit test suite covering normal loading, schema strictness, path/symlink escape rejection, `max_bytes` enforcement, and direct validation without `json.loads`.

### Data Flow

```text
(root_dir, relative_path, max_bytes)
  │
  ├─► Validate max_bytes (int, not bool, 1..1_048_576)
  ├─► Validate relative_path (non-empty str, non-absolute)
  ├─► Canonicalize root_dir & target via Path.resolve()
  ├─► Enforce target.is_relative_to(canonical_root) and target != canonical_root
  ├─► Open regular file & read at most (max_bytes + 1) bytes
  ├─► Reject if len(raw_bytes) > max_bytes
  └─► PluginManifest.model_validate_json(raw_bytes) ──► PluginManifest
```

---

## 2. Module Specifications & Exact Public Definitions

### 2.1 `src/artifact_loader/contracts.py`

```python
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

EntrypointStr = Annotated[str, Field(min_length=1, max_length=128)]


class PluginManifest(BaseModel):
    """Strict schema for a plugin manifest artifact."""

    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        allow_inf_nan=False,
    )

    plugin_id: str = Field(min_length=1, max_length=64)
    version_major: int = Field(ge=0, le=100)
    timeout_ms: int = Field(ge=1, le=60_000)
    entrypoints: tuple[EntrypointStr, ...] = Field(min_length=1, max_length=16)
```

#### Contract Behavior
- `extra="forbid"` (REQ-1): Any unexpected key in Python kwargs or JSON raises `pydantic.ValidationError`.
- `strict=True` (REQ-2): Rejects `bool` (`True`/`False`) and `str` (`"1"`) coercion for `int` fields, rejects non-`str` values for `str` fields, and requires `tuple` (from Python) or JSON array (from JSON) for `entrypoints`.
- `allow_inf_nan=False` (REQ-3): Rejects `NaN`, `Infinity`, and `-Infinity` in JSON/numeric inputs.
- Field bounds (REQ-4..REQ-7):
  - `plugin_id`: `str`, length `1..64`.
  - `version_major`: `int` (non-`bool`), `0..100`.
  - `timeout_ms`: `int` (non-`bool`), `1..60_000`.
  - `entrypoints`: `tuple[str, ...]`, length `1..16`, each element a `str` of length `1..128`.

---

### 2.2 `src/artifact_loader/loader.py`

```python
import stat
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
    """Load and strictly validate a PluginManifest from a confined root directory."""
```

#### Internal Helpers (Single-Purpose)

1. `_validate_max_bytes(max_bytes: int) -> None`
   - Checks `isinstance(max_bytes, bool) or not isinstance(max_bytes, int)` -> raises `ValueError`.
   - Checks `not (MIN_MAX_BYTES <= max_bytes <= MAX_MAX_BYTES)` -> raises `ValueError`.
2. `_resolve_confined_file(root_dir: Path, relative_path: str) -> Path`
   - Validates `relative_path`: must be a non-empty `str` and not `Path(relative_path).is_absolute()`, else raises `ValueError`.
   - Canonicalizes `canonical_root = root_dir.resolve()` and verifies `canonical_root.is_dir()`, else raises `ValueError`.
   - Computes `canonical_target = (canonical_root / relative_path).resolve()`.
   - Verifies containment: `canonical_target.is_relative_to(canonical_root)` and `canonical_target != canonical_root`; otherwise raises `ValueError` (blocks `../` traversal, outside absolute paths, and symlinks escaping `root_dir`).
   - Verifies `canonical_target.exists()` and `canonical_target.is_file()`, else raises `ValueError`.
   - Returns `canonical_target`.
3. `_read_bounded_bytes(file_path: Path, max_bytes: int) -> bytes`
   - Opens `file_path` in binary mode (`"rb"`).
   - Calls `os.fstat(f.fileno())` and verifies `stat.S_ISREG(st.st_mode)`, raising `ValueError` if not a regular file.
   - Reads `payload = f.read(max_bytes + 1)`.
   - If `len(payload) > max_bytes`, raises `ValueError` before any JSON parsing.
   - Returns `payload`.

---

## 3. Algorithms & Security Invariants

### 3.1 Path Canonicalization & Containment (REQ-9, REQ-10, REQ-11)

1. Reject empty `relative_path` (`""`) and absolute `relative_path` (e.g., `"/etc/passwd"`) up front before any path joining, preventing `Path("/root") / "/etc/passwd"` from silently discarding `root_dir`.
2. Canonicalize both `root_dir` and `(canonical_root / relative_path)` using `Path.resolve()`, which resolves all `.` and `..` segments as well as symbolic links.
3. Verify `canonical_target.is_relative_to(canonical_root)` and `canonical_target != canonical_root`. Any symlink inside `root_dir` pointing outside `root_dir` (even to a non-existent path) resolves to a path outside `canonical_root` and is rejected with `ValueError`.

### 3.2 Bounded Read & Direct JSON Validation (REQ-8, REQ-12, REQ-13, REQ-14)

1. Validate `max_bytes` before touching the filesystem (`1 <= max_bytes <= 1_048_576`, `int` and not `bool`).
2. Read `max_bytes + 1` bytes from the opened file handle. If `len(payload) > max_bytes`, raise `ValueError` immediately. This caps memory allocation at `max_bytes + 1` bytes regardless of file size or concurrent modifications.
3. Pass `payload` (`bytes`) directly to `PluginManifest.model_validate_json(payload)`. `json.loads` is never imported or called.

---

## 4. Error Handling Matrix

| Condition | Exception Raised | Notes |
|---|---|---|
| `max_bytes` is `bool`, non-`int`, `< 1`, or `> 1_048_576` | `ValueError` | Raised before filesystem access |
| `relative_path` is empty or absolute | `ValueError` | Raised before path joining |
| `root_dir` missing or not a directory | `ValueError` | Descriptive message |
| `../` traversal or symlink escape outside `root_dir` | `ValueError` | Detected via `resolve()` + `is_relative_to()` |
| Target missing or not a regular file | `ValueError` | Checked via `is_file()` and `S_ISREG` |
| File size exceeds `max_bytes` | `ValueError` | Detected via `read(max_bytes + 1)` |
| Malformed JSON, non-UTF-8, extra keys, type/bound violation, `NaN`/`Infinity` | `pydantic.ValidationError` | Propagated unmodified (`ValidationError` subclasses `ValueError`) |

---

## 5. Verification Strategy (`tests/test_artifact_loader.py`)

Unit tests using `pytest` (`tmp_path`, `pytest.raises`, `monkeypatch`):
1. **Valid manifest loading**: Nested valid JSON manifest returns expected `PluginManifest` with `tuple` `entrypoints`.
2. **Extra keys rejection**: Unexpected fields rejected with `ValidationError`.
3. **Strict type enforcement**: `bool` (`true`) and `str` (`"5000"`) rejected for `int` fields; non-`str` rejected for `plugin_id` / `entrypoints` elements.
4. **`inf` / `nan` rejection**: `NaN`, `Infinity`, `-Infinity` rejected with `ValidationError`.
5. **Field bounds**: Boundary tests for `plugin_id` (0, 65 chars), `version_major` (-1, 101), `timeout_ms` (0, 60001), `entrypoints` (empty, 17 items, item of 0 or 129 chars).
6. **Path traversal**: `"../secret.json"`, `"sub/../../secret.json"` raise `ValueError`.
7. **Outside absolute path**: `"/etc/passwd"` (and `str(tmp_path / "other.json")`) raises `ValueError`.
8. **Symlink escape**: Symlink inside `root_dir` targeting a file outside `root_dir` raises `ValueError`.
9. **Missing / directory target**: Non-existent file or directory target raises `ValueError`.
10. **`max_bytes` validation & ceiling**: `max_bytes` of `0`, `-1`, `True`, `1_048_577`, and a `129`-byte file with `max_bytes=128` all raise `ValueError`.
11. **No `json.loads` usage**: Spy/monkeypatch `json.loads` to raise `AssertionError` and verify `load_plugin_manifest` succeeds.