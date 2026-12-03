# Design Document: `artifact_loader`

## 1. Architecture & Module Layout

The `artifact_loader` package targets Python 3.14 and Pydantic v2. It separates strict schema contracts from root-confined filesystem I/O so each module has a single, cohesive responsibility:

```
src/
  artifact_loader/
    __init__.py      # Public package exports
    contracts.py     # Strict Pydantic v2 PluginManifest data contract
    loader.py        # Root-confined, bounded-size manifest loader
tests/
  test_artifact_loader.py  # Pytest unit & security test suite
```

### Module Responsibilities

| Module | Responsibility | Dependencies |
| --- | --- | --- |
| `artifact_loader.contracts` | Defines `PluginManifest` and its strict field constraints. | `typing`, `pydantic` |
| `artifact_loader.loader` | Validates arguments, canonicalizes and confines paths inside `root_dir`, performs bounded binary reads, and invokes `PluginManifest.model_validate_json`. Never imports `json`. | `os`, `stat`, `pathlib`, `typing`, `artifact_loader.contracts` |
| `artifact_loader.__init__` | Re-exports `PluginManifest` and `load_plugin_manifest` via `__all__`. | `artifact_loader.contracts`, `artifact_loader.loader` |
| `tests/test_artifact_loader.py` | Verifies normal flows, boundary values, strict schema rejections, path containment, byte limits, and absence of `json.loads`. | `json`, `pathlib`, `pydantic`, `pytest`, `artifact_loader` |

---

## 2. Exact Public Definitions

### 2.1 `src/artifact_loader/contracts.py`

```python
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

EntrypointStr = Annotated[
    str,
    StringConstraints(min_length=1, max_length=128),
]


class PluginManifest(BaseModel):
    """Strict schema for plugin manifest JSON artifacts."""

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

#### Contract Design Notes

- `extra="forbid"` rejects any undeclared JSON key with `pydantic.ValidationError` (REQ-01, REQ-06).
- `strict=True` disables implicit coercions (`bool` -> `int`, `str` -> `int`, `float` -> `int`) while Pydantic v2 `model_validate_json` natively accepts JSON arrays for `tuple[EntrypointStr, ...]` (REQ-01, REQ-03, REQ-04, REQ-05).
- `allow_inf_nan=False` rejects `NaN`, `Infinity`, and `-Infinity` (REQ-01).
- `plugin_id`, `version_major`, `timeout_ms`, and `entrypoints` encode the exact inclusive bounds from REQ-02 through REQ-05.

### 2.2 `src/artifact_loader/loader.py`

```python
from pathlib import Path
from typing import Final

from artifact_loader.contracts import PluginManifest

MIN_MAX_BYTES: Final[int] = 1
MAX_MAX_BYTES: Final[int] = 1_048_576
DEFAULT_MAX_BYTES: Final[int] = 65_536


def load_plugin_manifest(
    root_dir: Path,
    relative_path: str,
    *,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> PluginManifest: ...
```

### 2.3 `src/artifact_loader/__init__.py`

```python
from artifact_loader.contracts import PluginManifest
from artifact_loader.loader import load_plugin_manifest

__all__ = ["PluginManifest", "load_plugin_manifest"]
```

---

## 3. Loader Pipeline & Algorithms

`load_plugin_manifest` executes a strict 5-stage pipeline using focused private helpers so invalid inputs fail fast before any filesystem read or JSON parsing occurs:

```text
load_plugin_manifest(root_dir, relative_path, *, max_bytes=65_536)
  1. _validate_max_bytes(max_bytes)
  2. _validate_relative_path(relative_path)
  3. canonical_root = _resolve_root_dir(root_dir)
  4. target_path = _resolve_confined_path(canonical_root, relative_path)
  5. raw_bytes = _read_bounded_bytes(target_path, max_bytes)
  6. return PluginManifest.model_validate_json(raw_bytes)
```

### Stage 1: `_validate_max_bytes(max_bytes: int) -> None`

1. Check `isinstance(max_bytes, bool) or not isinstance(max_bytes, int)`. Because `bool` subclasses `int` in Python, `bool` must be explicitly rejected (REQ-08).
2. Check `MIN_MAX_BYTES <= max_bytes <= MAX_MAX_BYTES` (`1..1_048_576` inclusive).
3. On failure, raise `ValueError` with a descriptive message before touching the filesystem.

### Stage 2: `_validate_relative_path(relative_path: str) -> None`

1. Check `isinstance(relative_path, str)`.
2. Reject empty strings (`relative_path == ""`) and strings containing NUL bytes (`"\x00" in relative_path`) (REQ-10).
3. On failure, raise `ValueError`.

### Stage 3: `_resolve_root_dir(root_dir: Path) -> Path`

1. Verify `isinstance(root_dir, Path)` (raise `ValueError` otherwise).
2. Check `root_dir.exists()` and `root_dir.is_dir()` (REQ-09).
3. Canonicalize via `canonical_root = root_dir.resolve(strict=True)`, catching `OSError` and `RuntimeError` (e.g., symlink loops) and re-raising as a descriptive `ValueError`.
4. Re-verify `canonical_root.is_dir()` and return `canonical_root`.

### Stage 4: `_resolve_confined_path(canonical_root: Path, relative_path: str) -> Path`

1. Construct `candidate = canonical_root / Path(relative_path)`. (In `pathlib`, if `relative_path` is absolute, `candidate` becomes `Path(relative_path)`.)
2. Canonicalize via `resolved_target = candidate.resolve(strict=False)` (catching `OSError` / `RuntimeError` and raising `ValueError`). This resolves all `..` segments and follows symlinks at every path component.
3. Enforce containment using `resolved_target.is_relative_to(canonical_root)`: if `False`, raise `ValueError("Path escapes trusted root directory")` without checking or reading the outside target (REQ-10).
4. Verify `resolved_target != canonical_root`, `resolved_target.exists()`, and `resolved_target.is_file()` (REQ-11). If any check fails, raise a descriptive `ValueError`.
5. Return `resolved_target`.

### Stage 5: `_read_bounded_bytes(target_path: Path, max_bytes: int) -> bytes`

1. Open `target_path` in binary mode (`with target_path.open("rb") as fh:`), catching `OSError` and converting to a descriptive `ValueError`.
2. Inspect the opened descriptor via `st = os.fstat(fh.fileno())`:
   - Verify `stat.S_ISREG(st.st_mode)` to prevent reading directories, FIFOs, or device nodes (REQ-11).
   - If `st.st_size > max_bytes`, raise `ValueError` immediately before allocating a read buffer (REQ-12).
3. Read at most `max_bytes + 1` bytes: `payload = fh.read(max_bytes + 1)`.
4. If `len(payload) > max_bytes`, raise `ValueError(f"Manifest exceeds maximum allowed size of {max_bytes} bytes")` (REQ-12). This guards against files growing between `fstat` and `read`.
5. Return `payload`.

### Stage 6: Direct Pydantic JSON Validation

1. Call `return PluginManifest.model_validate_json(raw_bytes)` directly (REQ-13).
2. Do not import `json` or invoke `json.loads` anywhere in `artifact_loader`.
3. Allow `pydantic.ValidationError` (which subclasses `ValueError`) to propagate untouched on malformed JSON or schema violations (REQ-14).

---

## 4. Error-Handling Behavior Matrix

| Condition | Stage | Exception Type | File Read Performed? | `model_validate_json` Invoked? |
| --- | --- | --- | --- | --- |
| `max_bytes` is `bool`, non-`int`, `< 1`, or `> 1_048_576` | Stage 1 | `ValueError` | No | No |
| `relative_path` is non-`str`, `""`, or contains `"\x00"` | Stage 2 | `ValueError` | No | No |
| `root_dir` is not a `Path`, missing, or not a directory | Stage 3 | `ValueError` | No | No |
| `../` traversal, outside absolute path, or escaping symlink | Stage 4 | `ValueError` | No | No |
| Target inside `root_dir` does not exist or is a directory | Stage 4 | `ValueError` | No | No |
| Target file size exceeds `max_bytes` (`> max_bytes`) | Stage 5 | `ValueError` | At most `max_bytes + 1` bytes (or 0 if `fstat` exceeds) | No |
| Malformed JSON, extra keys, strict type mismatch, `NaN`/`Infinity`, or out-of-range fields | Stage 6 | `pydantic.ValidationError` (subclass of `ValueError`) | Yes (bounded) | Yes |

No exception is silently swallowed anywhere in the package.

---

## 5. Verification Strategy (`tests/test_artifact_loader.py`)

Unit tests in `tests/test_artifact_loader.py` will cover all 15 requirements and every acceptance scenario:

1. **Happy Path & Boundaries (REQ-02..REQ-05, REQ-07):**
   - Load a nested valid manifest inside `tmp_path` and verify exact field values and `tuple` type for `entrypoints`.
   - Validate exact lower and upper boundary values for `plugin_id` (`1`, `64`), `version_major` (`0`, `100`), `timeout_ms` (`1`, `60_000`), `entrypoints` count (`1`, `16`) and item length (`1`, `128`).
2. **Strict Schema Enforcement (REQ-01, REQ-06, REQ-14):**
   - Reject unknown extra keys.
   - Reject `bool` (`true`/`false`), `str` (`"1"`), and `float` (`1.5`) values for `version_major` and `timeout_ms`.
   - Reject `NaN`, `Infinity`, and `-Infinity` payloads.
   - Reject out-of-range values for `plugin_id`, `version_major`, `timeout_ms`, and `entrypoints` (empty list, 17 items, empty item `""`, 129-char item).
   - Reject malformed JSON syntax (`ValidationError` propagates).
3. **Root & Path Containment (REQ-09, REQ-10, REQ-11):**
   - Reject nonexistent `root_dir` and file-as-`root_dir`.
   - Reject empty `relative_path` and NUL-byte `relative_path`.
   - Reject `../outside.json` traversal.
   - Reject absolute path pointing outside `root_dir`.
   - Reject symlink inside `root_dir` targeting a valid manifest outside `root_dir`.
   - Reject nonexistent target inside `root_dir` and directory target inside `root_dir`.
4. **Bounded Read & Direct Pydantic Validation (REQ-08, REQ-12, REQ-13):**
   - Reject `max_bytes` values `0`, `-1`, `1_048_577`, and `True`.
   - Accept file of exact size `max_bytes` and reject file of size `max_bytes + 1`.
   - Spy on `PluginManifest.model_validate_json` with `monkeypatch` to assert it is NOT called when a file exceeds `max_bytes`.
   - Patch `json.loads` to raise `AssertionError` and spy on `PluginManifest.model_validate_json` to confirm direct Pydantic JSON validation without `json.loads`.
