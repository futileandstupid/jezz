# Design Document: `artifact_loader` Plugin Manifest Loader

## 1. Overview & Architecture

The `artifact_loader` package provides a security-hardened, strictly typed loader for plugin manifest JSON artifacts targeting Python 3.14, `pydantic>=2.0`, and `pytest`.

### Package Layout

```text
src/
  artifact_loader/
    __init__.py
    contracts.py      # Strict Pydantic v2 data contract (PluginManifest)
    loader.py         # Path-contained, bounded-read manifest loader
tests/
  test_artifact_loader.py  # Unit & security boundary tests
```

### Architectural Principles

1. **Schema-First Validation (`contracts.py`)**: `PluginManifest` encapsulates all structural, type, and range invariants using Pydantic v2 `ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)` and field-level constraints. No custom `json.loads` pre-parsing is performed.
2. **Fail-Closed Path Containment (`loader.py`)**: All filesystem paths are canonicalized via `Path.resolve()` and verified with `Path.is_relative_to()` against the canonicalized `root_dir` before any file open occurs, blocking `../` traversals, outside absolute paths, and symlink escapes.
3. **Bounded I/O (`loader.py`)**: `load_plugin_manifest` validates `max_bytes` before touching the filesystem and reads at most `max_bytes + 1` bytes in binary mode (`"rb"`) to enforce the size ceiling prior to invoking `PluginManifest.model_validate_json`.

---

## 2. Exact Public Module, Type, and Function Definitions

### `src/artifact_loader/contracts.py`

```python
from typing import Annotated
from pydantic import BaseModel, ConfigDict, Field

EntrypointStr = Annotated[str, Field(min_length=1, max_length=128)]


class PluginManifest(BaseModel):
    """Strictly validated plugin manifest contract."""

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

#### Contract Details
- `model_config`:
  - `extra="forbid"`: Rejects any undeclared JSON keys with `pydantic.ValidationError` (REQ-01, REQ-02).
  - `strict=True`: Disables implicit type coercion (e.g., `bool` or `str` for `int`, non-`str` for `str`) (REQ-01, REQ-03).
  - `allow_inf_nan=False`: Rejects `NaN`, `Infinity`, and `-Infinity` literals in JSON (REQ-01, REQ-04).
- Field constraints:
  - `plugin_id`: `str` with `1 <= len(plugin_id) <= 64` (REQ-05).
  - `version_major`: `int` with `0 <= version_major <= 100` (REQ-06).
  - `timeout_ms`: `int` with `1 <= timeout_ms <= 60_000` (REQ-07).
  - `entrypoints`: `tuple[str, ...]` with `1 <= len(entrypoints) <= 16`, where each element is a `str` with `1 <= len(item) <= 128` (REQ-08).

### `src/artifact_loader/loader.py`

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
    """Load and strictly validate a plugin manifest JSON file within root_dir."""
```

---

## 3. Algorithms & Execution Flow

`load_plugin_manifest(root_dir, relative_path, *, max_bytes=65_536)` executes the following ordered steps:

1. **Validate `max_bytes` Parameter (REQ-09)**
   - Reject `bool` values explicitly (`isinstance(max_bytes, bool)`) because `bool` is a subclass of `int` in Python.
   - Verify `isinstance(max_bytes, int)` and `MIN_MAX_BYTES <= max_bytes <= MAX_MAX_BYTES` (`1..1_048_576`).
   - Raise `ValueError` immediately on violation before any filesystem access.

2. **Validate `relative_path` Input (REQ-11)**
   - Verify `isinstance(relative_path, str)` and `relative_path != ""` (and reject NUL bytes `"\x00" in relative_path`).
   - Raise `ValueError` if empty or invalid.

3. **Canonicalize & Validate `root_dir` (REQ-10)**
   - Verify `isinstance(root_dir, Path)`.
   - Resolve `resolved_root = root_dir.resolve()`.
   - Verify `resolved_root.exists()` and `resolved_root.is_dir()`; otherwise raise `ValueError`.

4. **Path Containment & Symlink Resolution (REQ-11, REQ-12)**
   - Join and resolve: `resolved_target = (resolved_root / relative_path).resolve()`.
     - Note: If `relative_path` is an absolute path, Python's `Path.__truediv__` returns `Path(relative_path)`, which `resolve()` canonicalizes. Checking containment immediately catches any outside absolute path.
   - Verify `resolved_target.is_relative_to(resolved_root)`.
     - If `False`, raise `ValueError` (blocks `../` escapes, outside absolute paths, and symlinks pointing outside `root_dir`).
   - Verify `resolved_target != resolved_root` (cannot load the root directory itself).

5. **Regular File Verification (REQ-13)**
   - Verify `resolved_target.exists()` and `resolved_target.is_file()`.
     - `Path.is_file()` returns `False` for missing paths, directories, FIFOs, sockets, and device nodes.
   - If `False`, raise `ValueError`.

6. **Bounded Stream Read (REQ-14)**
   - Open `resolved_target` with `resolved_target.open("rb")`.
   - Read `raw_bytes = handle.read(max_bytes + 1)`.
   - If `len(raw_bytes) > max_bytes`, raise `ValueError` without invoking JSON parsing.

7. **Direct Pydantic JSON Validation (REQ-15)**
   - Return `PluginManifest.model_validate_json(raw_bytes)`.
   - `pydantic-core` parses UTF-8 JSON bytes directly in Rust and enforces all `PluginManifest` constraints without calling `json.loads`.

---

## 4. Error-Handling Behavior

| Failure Condition | Raised Exception | Stage |
|---|---|---|
| `max_bytes` is `bool`, non-`int`, `< 1`, or `> 1_048_576` | `ValueError` | Parameter validation |
| `relative_path` is empty, non-`str`, or contains `\x00` | `ValueError` | Parameter validation |
| `root_dir` is missing or not a directory | `ValueError` | Root validation |
| `relative_path` escapes `root_dir` via `..`, absolute path, or symlink | `ValueError` | Path containment |
| Resolved target is missing or not a regular file | `ValueError` | File type check |
| File size exceeds `max_bytes` (`len(raw_bytes) > max_bytes`) | `ValueError` | Bounded read |
| Invalid UTF-8, malformed JSON, extra keys, type coercion, `NaN`/`Infinity`, or out-of-bounds field | `pydantic.ValidationError` | Schema validation |

All `ValueError` exceptions include descriptive, context-specific messages without leaking sensitive host filesystem contents, and no exceptions are silently swallowed.

---

## 5. Verification Strategy (`tests/test_artifact_loader.py`)

Unit tests using `pytest` (`tmp_path`, `monkeypatch`) will verify:
- **Happy Path**: Valid manifest in nested subdirectory returns `PluginManifest` with `entrypoints` as a `tuple[str, ...]`.
- **Strict Schema**:
  - Extra keys rejected (`ValidationError`).
  - `bool` (`true`/`false`) and numeric `str` (`"2"`) rejected for `int` fields (`ValidationError`).
  - `NaN`, `Infinity`, `-Infinity` rejected (`ValidationError`).
  - Boundary tests for `plugin_id` (len 0, 1, 64, 65), `version_major` (-1, 0, 100, 101), `timeout_ms` (0, 1, 60_000, 60_001), `entrypoints` (0 items, 1 item, 16 items, 17 items, item len 0, item len 128, item len 129).
- **Path Containment**:
  - Empty `relative_path` raises `ValueError`.
  - `../outside.json` and `sub/../../outside.json` raise `ValueError`.
  - Outside absolute path raises `ValueError`.
  - Symlink inside `root_dir` pointing outside `root_dir` raises `ValueError`.
  - Symlink inside `root_dir` pointing to a valid file inside `root_dir` succeeds.
  - Missing `root_dir`, file-as-`root_dir`, missing target file, and directory target raise `ValueError`.
- **Bounded Read & Direct Validation**:
  - `max_bytes` = `0`, `-1`, `True`, `1_048_577` raise `ValueError`.
  - File of exact size `max_bytes` succeeds; file of size `max_bytes + 1` raises `ValueError`.
  - Spying/patching `json.loads` confirms it is never called during `load_plugin_manifest`.