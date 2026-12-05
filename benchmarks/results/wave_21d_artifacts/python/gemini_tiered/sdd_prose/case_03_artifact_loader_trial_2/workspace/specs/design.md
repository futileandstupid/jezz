# Design Document: `artifact_loader`

## 1. Architecture Overview

`artifact_loader` is a Python 3.14 package with strict separation of concerns between data contracts and confined filesystem I/O.

### Package Layout

```text
src/artifact_loader/
├── __init__.py       # Public package exports
├── contracts.py      # Strict Pydantic v2 manifest schema
└── loader.py         # Root-confined, bounded-memory manifest loader
tests/
└── test_artifact_loader.py  # Unit test suite (pytest)
```

### Module Responsibilities & Dependency Direction

- **`artifact_loader.contracts`**: Zero filesystem or I/O dependencies. Defines `PluginManifest` and constrained field types using `pydantic`.
- **`artifact_loader.loader`**: Depends on `artifact_loader.contracts` and Python stdlib (`pathlib`). Enforces argument bounds, canonical path containment within `root_dir`, bounded stream reads, and direct JSON validation via `PluginManifest.model_validate_json`.
- **`artifact_loader.__init__`**: Re-exports the public API (`PluginManifest`, `load_plugin_manifest`) via `__all__`.

```text
__init__.py ──► contracts.py (PluginManifest)
     │
     └────────► loader.py (load_plugin_manifest) ──► contracts.py
```

---

## 2. Public API & Type Definitions

### 2.1 `src/artifact_loader/contracts.py`

```python
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

type EntrypointStr = Annotated[
    str,
    StringConstraints(min_length=1, max_length=128),
]


class PluginManifest(BaseModel):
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

#### Schema Semantics

| Field | Type | Constraints | Strict Behavior |
| :--- | :--- | :--- | :--- |
| `plugin_id` | `str` | `1 <= len <= 64` | Rejects non-`str` values (`int`, `bool`, `None`, etc.) |
| `version_major` | `int` | `0 <= value <= 100` | Rejects `bool`, `str`, `float`, `NaN`, `Infinity`, `-Infinity` |
| `timeout_ms` | `int` | `1 <= value <= 60_000` | Rejects `bool`, `str`, `float`, `NaN`, `Infinity`, `-Infinity` |
| `entrypoints` | `tuple[EntrypointStr, ...]` | `1 <= len <= 16`; each item `str` with `1 <= len <= 128` | JSON array validates to `tuple[str, ...]`; rejects non-`str` items and out-of-bounds lengths |

- **`extra="forbid"`**: Any unrecognized top-level JSON key triggers `pydantic.ValidationError`.
- **`strict=True`**: Disables implicit type coercions (`true` -> `1`, `"10"` -> `10`, `1.0` -> `1`).
- **`allow_inf_nan=False`**: Rejects non-standard JSON tokens (`NaN`, `Infinity`, `-Infinity`).
- **Direct JSON parsing**: `PluginManifest.model_validate_json(raw_bytes)` executes validation directly in `pydantic-core` without invoking Python's `json.loads`.

### 2.2 `src/artifact_loader/loader.py`

```python
from pathlib import Path

from artifact_loader.contracts import PluginManifest

MIN_MAX_BYTES: int = 1
DEFAULT_MAX_BYTES: int = 65_536
MAX_MAX_BYTES: int = 1_048_576


def load_plugin_manifest(
    root_dir: Path,
    relative_path: str,
    *,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> PluginManifest:
    ...
```

### 2.3 `src/artifact_loader/__init__.py`

```python
from artifact_loader.contracts import PluginManifest
from artifact_loader.loader import load_plugin_manifest

__all__ = ["PluginManifest", "load_plugin_manifest"]
```

---

## 3. Algorithms & Control Flow

`load_plugin_manifest` executes a strict, fail-fast pipeline decomposed into cohesive internal helpers in `loader.py`:

1. **`_validate_max_bytes(max_bytes: int) -> None`** (REQ-09)
   - Executed **before** any filesystem access.
   - Rejects `bool` explicitly (`isinstance(max_bytes, bool)`) because `bool` is a subclass of `int` in Python.
   - Rejects any non-`int` value (`not isinstance(max_bytes, int)`).
   - Enforces exact integer bounds: `MIN_MAX_BYTES <= max_bytes <= MAX_MAX_BYTES` (`1..1_048_576`).
   - Raises `ValueError` with a descriptive message on violation.

2. **`_resolve_root_dir(root_dir: Path) -> Path`** (REQ-10)
   - Verifies `isinstance(root_dir, Path)` (raises `ValueError` otherwise).
   - Calls `root_dir.resolve(strict=True)`; catches `OSError` (including `FileNotFoundError` and symlink loops) and raises `ValueError`.
   - Verifies `resolved_root.is_dir()`; if not, raises `ValueError`.

3. **`_resolve_confined_target(resolved_root: Path, relative_path: str) -> Path`** (REQ-11, REQ-12, REQ-13, REQ-14)
   - Validates `relative_path` syntax before touching the filesystem:
     - Must be a non-empty `str` (`isinstance(relative_path, str)` and `relative_path != ""`).
     - Must not contain null bytes (`"\x00" in relative_path`).
     - `rel = Path(relative_path)` must not be absolute (`rel.is_absolute()`).
     - Any failure raises `ValueError`.
   - Computes `candidate = resolved_root / rel` and canonicalizes with `resolved_target = candidate.resolve(strict=False)`.
     - Using `strict=False` ensures symlink hops and `..` segments are canonicalized even if the final target does not exist, preventing an outside-root existence oracle (an escaping path always raises `ValueError`, never `FileNotFoundError`).
     - Catches `OSError` / `RuntimeError` (e.g., symlink loop) and raises `ValueError`.
   - Enforces confinement using `resolved_target.is_relative_to(resolved_root)`:
     - Unlike string prefix checks (`str(target).startswith(str(root))`), `Path.is_relative_to` operates on path components and is immune to sibling-prefix spoofing (e.g., `/trusted/root` vs `/trusted/root_escape`).
     - If `not resolved_target.is_relative_to(resolved_root)`: raises `ValueError` immediately without opening the file.
     - Symlinks whose canonical target resolves strictly inside `resolved_root` satisfy `is_relative_to(resolved_root)` and are permitted.
   - Verifies target existence and file type:
     - If `not resolved_target.exists()`: raises `FileNotFoundError`.
     - If `not resolved_target.is_file()`: raises `ValueError` (blocks directories, sockets, FIFOs, device nodes, and `relative_path == "."`).

4. **`_read_bounded_bytes(target_path: Path, max_bytes: int) -> bytes`** (REQ-15)
   - Opens `target_path` in binary mode (`target_path.open("rb")`).
   - Reads at most `max_bytes + 1` bytes in a single bounded read: `raw = fh.read(max_bytes + 1)`.
   - If `len(raw) > max_bytes`: raises `ValueError` **before** returning to JSON validation.
   - Guarantees O(`max_bytes`) memory ceiling regardless of actual file size and avoids TOCTOU inaccuracies from `stat().st_size`.

5. **Direct Schema Validation** (REQ-16, REQ-17)
   - Returns `PluginManifest.model_validate_json(raw)`.
   - `json` module is never imported or called anywhere in `artifact_loader`.

---

## 4. Error-Handling Matrix

All errors are raised explicitly with descriptive messages; no exceptions are silently swallowed.

| Condition | Exception Type | Requirement |
| :--- | :--- | :--- |
| `max_bytes` is `bool`, non-`int`, `< 1`, or `> 1_048_576` | `ValueError` | REQ-09 |
| `root_dir` is not a `Path`, does not exist, or is not a directory | `ValueError` | REQ-10 |
| `relative_path` is empty, non-`str`, contains `\x00`, or is absolute | `ValueError` | REQ-11 |
| `relative_path` escapes `root_dir` via `..` or symlink hop | `ValueError` | REQ-12 |
| Symlink loop encountered during path resolution | `ValueError` | REQ-12 |
| Confined target path does not exist | `FileNotFoundError` | REQ-13 |
| Confined target path exists but is not a regular file (e.g., directory) | `ValueError` | REQ-14 |
| File content exceeds `max_bytes` (`len(raw) > max_bytes`) | `ValueError` | REQ-15 |
| Malformed JSON, UTF-8 decoding error in JSON, extra keys, type coercion, `inf`/`nan`, or out-of-bounds fields | `pydantic.ValidationError` | REQ-02..REQ-08, REQ-17 |

---

## 5. Verification Strategy (`tests/test_artifact_loader.py`)

Unit tests using `pytest` and `tmp_path` will cover every requirement and acceptance scenario:

1. **Nominal & Boundary Schema Tests (`PluginManifest`)**
   - Valid payload parsing via `model_validate_json` and `load_plugin_manifest`.
   - Exact minimum bounds (`len(plugin_id)==1`, `version_major==0`, `timeout_ms==1`, `1` entrypoint of length `1`).
   - Exact maximum bounds (`len(plugin_id)==64`, `version_major==100`, `timeout_ms==60_000`, `16` entrypoints each of length `128`).
2. **Schema Rejection Tests (`pydantic.ValidationError`)**
   - Extra top-level keys (`extra="forbid"`).
   - Strict mode rejections: `bool` (`true`/`false`), `str` (`"1"`), `float` (`1.0`) for integer fields; non-`str` for `plugin_id` and `entrypoints` elements.
   - Non-finite tokens: `NaN`, `Infinity`, `-Infinity`.
   - Out-of-bounds values for every field (`plugin_id` 0 / 65, `version_major` -1 / 101, `timeout_ms` 0 / 60_001, `entrypoints` 0 / 17, entrypoint item length 0 / 129).
   - Malformed JSON syntax.
3. **Parameter & Containment Tests (`ValueError` / `FileNotFoundError`)**
   - Invalid `max_bytes`: `0`, `-1`, `1_048_577`, `True`, `False`, `1.5`, `"64"`.
   - Non-existent `root_dir` and file-as-`root_dir`.
   - Empty `relative_path`, null byte `"a\x00b.json"`, and absolute paths (both outside and inside `root_dir`).
   - Parent traversals (`../secret.json`, `subdir/../../secret.json`) and sibling prefix collision (`../root_evil/manifest.json`).
   - Symlink pointing outside `root_dir` (rejected with `ValueError`) vs symlink resolving inside `root_dir` (allowed).
   - Missing file inside `root_dir` (`FileNotFoundError`) and directory path inside `root_dir` (`ValueError`).
4. **Bounded Read & Direct Validation Tests**
   - File of exact size `max_bytes` succeeds.
   - File of size `max_bytes + 1` (including invalid JSON) raises `ValueError` before `model_validate_json` is called (verified via spy/monkeypatch on `PluginManifest.model_validate_json`).
   - Monkeypatching `json.loads` to raise `AssertionError` verifies `load_plugin_manifest` never calls `json.loads`.
