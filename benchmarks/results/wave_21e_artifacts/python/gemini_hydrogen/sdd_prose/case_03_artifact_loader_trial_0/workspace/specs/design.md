# design.md
# Design: `artifact_loader` Plugin Manifest Loader

## 1. Architecture & Module Overview

The `artifact_loader` package separates schema contract definition from filesystem containment and bounded I/O:

- `src/artifact_loader/contracts.py`: Defines the `PluginManifest` Pydantic v2 model, encoding all field types, numeric/length bounds, and strict validation rules (`extra="forbid"`, `strict=True`, `allow_inf_nan=False`).
- `src/artifact_loader/loader.py`: Implements `load_plugin_manifest`, responsible for parameter validation, canonical path containment within `root_dir`, bounded binary reading (`max_bytes + 1`), and direct delegation to `PluginManifest.model_validate_json` without `json.loads`.
- `tests/test_artifact_loader.py`: `pytest` verification suite covering schema constraints, boundary values, path traversal, symlink escapes, bounded reads, and `json.loads` non-usage.

```text
load_plugin_manifest(root_dir, relative_path, *, max_bytes=65_536)
  ├─ 1. Validate max_bytes (int, not bool, 1..1_048_576)
  ├─ 2. Canonicalize root_dir & verify directory
  ├─ 3. Canonicalize (root_dir / relative_path) & verify is_relative_to(canonical_root)
  ├─ 4. Verify target is an existing regular file
  ├─ 5. Open "rb" & read at most (max_bytes + 1) bytes; reject if len > max_bytes
  └─ 6. Return PluginManifest.model_validate_json(raw_bytes)
```

---

## 2. Exact Public Definitions

### 2.1 `src/artifact_loader/contracts.py`

```python
from typing import Annotated
from pydantic import BaseModel, ConfigDict, Field


EntrypointStr = Annotated[str, Field(min_length=1, max_length=128)]


class PluginManifest(BaseModel):
    """Strict schema contract for plugin manifest JSON artifacts."""

    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    plugin_id: str = Field(min_length=1, max_length=64)
    version_major: int = Field(ge=0, le=100)
    timeout_ms: int = Field(ge=1, le=60_000)
    entrypoints: tuple[EntrypointStr, ...] = Field(min_length=1, max_length=16)
```

**Design Notes on `PluginManifest`:**
- `strict=True` prevents implicit coercion (e.g., `bool` to `int`, `str` to `int`, `int` to `str`).
- `extra="forbid"` rejects any unknown JSON keys.
- `allow_inf_nan=False` rejects `NaN`, `Infinity`, and `-Infinity`.
- `tuple[EntrypointStr, ...]` with `Field(min_length=1, max_length=16)` enforces 1 to 16 elements, where each element is a `str` of length 1 to 128 inclusive. When validated via `model_validate_json`, JSON arrays are deserialized directly into `tuple[str, ...]`.

### 2.2 `src/artifact_loader/loader.py`

```python
from pathlib import Path
from artifact_loader.contracts import PluginManifest

MIN_MAX_BYTES: int = 1
MAX_MAX_BYTES: int = 1_048_576
DEFAULT_MAX_BYTES: int = 65_536


def load_plugin_manifest(
    root_dir: Path,
    relative_path: str,
    *, max_bytes: int = DEFAULT_MAX_BYTES,
) -> PluginManifest:
    """Load and validate a PluginManifest confined within root_dir."""
    ...
```

*(Note: parameter signature preserves `max_bytes: int = 65_536` exactly as specified.)*

---

## 3. Algorithms & Control Flow

### 3.1 `max_bytes` Validation
1. Check `isinstance(max_bytes, bool) or not isinstance(max_bytes, int)`.
   - Python's `bool` is a subclass of `int`; explicitly rejecting `bool` ensures `True`/`False` are not accepted as `1`/`0`.
2. Check `max_bytes < MIN_MAX_BYTES or max_bytes > MAX_MAX_BYTES` (`1..1_048_576`).
3. On failure, raise `ValueError` with a descriptive message.

### 3.2 Path Canonicalization & Containment
1. Validate `relative_path` is a non-empty `str` (`if not isinstance(relative_path, str) or not relative_path: raise ValueError(...)`).
2. Canonicalize `root_dir`: `canonical_root = root_dir.resolve()`.
   - Verify `canonical_root.exists()` and `canonical_root.is_dir()`. If missing or not a directory, raise `ValueError` (or `FileNotFoundError` / `NotADirectoryError`).
3. Construct candidate path: `candidate_path = canonical_root / relative_path`.
   - Note: If `relative_path` is an absolute path, `Path.__truediv__` returns `Path(relative_path)` directly.
4. Resolve symlinks and `..` segments: `resolved_target = candidate_path.resolve()`.
5. **Containment Check (before any file stat/open):**
   - Verify `resolved_target.is_relative_to(canonical_root)`.
   - If `False`, immediately raise `ValueError` indicating path escape outside `root_dir`.
   - Performing this check prior to `exists()`/`is_file()`/`open()` prevents leaking information about files outside `root_dir`.
6. Verify `resolved_target.is_file()` (and `resolved_target.exists()`).
   - If the target does not exist, raise `FileNotFoundError` (an `OSError` subclass).
   - If the target exists but is not a regular file (e.g., a directory), raise `ValueError`.

### 3.3 Pre-Parse Bounded Read
1. Open `resolved_target` in binary read mode: `with resolved_target.open("rb") as handle:`.
2. Read at most `max_bytes + 1` bytes: `raw_bytes = handle.read(max_bytes + 1)`.
3. Check `if len(raw_bytes) > max_bytes:` and raise `ValueError` describing the exceeded byte ceiling.
   - Reading `max_bytes + 1` bytes directly avoids TOCTOU discrepancies between `stat().st_size` and actual bytes read, and guarantees memory usage is bounded to `max_bytes + 1` before any JSON parsing occurs.

### 3.4 Direct Schema Validation
1. Call `return PluginManifest.model_validate_json(raw_bytes)` directly.
2. `loader.py` must **not** import `json` or invoke `json.loads`. Pydantic v2's `model_validate_json` decodes UTF-8, parses JSON, and enforces all strict schema rules in a single pass.

---

## 4. Error-Handling Behavior

No exceptions are silently swallowed; all invalid states raise descriptive errors:

| Condition | Exception Type | Stage |
| --- | --- | --- |
| `max_bytes` is `bool`, non-`int`, `< 1`, or `> 1_048_576` | `ValueError` | Parameter validation |
| `relative_path` is empty or non-`str` | `ValueError` | Parameter validation |
| `root_dir` does not exist or is not a directory | `ValueError` / `OSError` | Root validation |
| `relative_path` escapes `root_dir` (`../`, outside abs path, symlink escape) | `ValueError` | Path containment |
| Target path does not exist | `FileNotFoundError` (`OSError`) | Target validation |
| Target path is not a regular file (e.g., directory) | `ValueError` | Target validation |
| File size exceeds `max_bytes` (`len(raw_bytes) > max_bytes`) | `ValueError` | Pre-parse bounded read |
| Invalid UTF-8, malformed JSON, extra keys, coercion, `inf`/`nan`, or bound violation | `pydantic.ValidationError` (`ValueError` subclass) | `model_validate_json` |

---

## 5. Verification Plan (`tests/test_artifact_loader.py`)

- **Valid Load:** Load a valid manifest under `root_dir` and assert exact `PluginManifest` field values and `tuple` type for `entrypoints`.
- **Schema Strictness:** Verify `ValidationError` on extra fields, `bool`/`int`/`str` coercion attempts, and `NaN`/`Infinity`/`-Infinity`.
- **Boundary Conditions:** Test exact min/max passing boundaries and just-outside failing boundaries for `plugin_id` (`0, 1, 64, 65`), `version_major` (`-1, 0, 100, 101`), `timeout_ms` (`0, 1, 60_000, 60_001`), `entrypoints` count (`0, 1, 16, 17`), and entrypoint item length (`0, 1, 128, 129`).
- **Path Containment:** Test `../` traversal, nested `sub/../../` traversal, outside absolute paths, and symlinks inside `root_dir` pointing to files outside `root_dir`.
- **`max_bytes` & Bounded Read:** Test invalid `max_bytes` (`0`, `-1`, `1_048_577`, `True`), exact-limit success (`len == max_bytes`), and `max_bytes + 1` failure verifying via `monkeypatch` that `PluginManifest.model_validate_json` is never called.
- **No `json.loads`:** Assert `json.loads` is not called during `load_plugin_manifest` (e.g., via `monkeypatch` on `json.loads` and/or AST inspection of `loader.py`).
- **Fault Handling:** Test missing `root_dir`, file-as-`root_dir`, missing target file, directory-as-target, invalid UTF-8 bytes, and malformed JSON.
