# design.md
# Design: artifact_loader

## 1. Architecture Overview

The `artifact_loader` package implements a two-layer architecture separating strict data contracts from secure filesystem I/O:

1. **Contracts Layer (`src/artifact_loader/contracts.py`)**: Defines the immutable-by-convention, strictly validated `PluginManifest` Pydantic v2 model targeting Python 3.14. It owns all schema, type-coercion, and value-range invariants.
2. **Loader Layer (`src/artifact_loader/loader.py`)**: Implements `load_plugin_manifest`, which enforces parameter bounds, filesystem path canonicalization and root containment, bounded binary reads, and direct delegation to `PluginManifest.model_validate_json`.
3. **Verification Layer (`tests/test_artifact_loader.py`)**: Provides `pytest` unit tests covering valid loading, schema/strict-mode rejections, path traversal, symlink escapes, and byte-limit enforcement.

### Target Package Layout

```
src/
  artifact_loader/
    __init__.py          # Optional package marker / re-exports
    contracts.py         # PluginManifest Pydantic v2 model
    loader.py            # load_plugin_manifest implementation
tests/
  test_artifact_loader.py
```

---

## 2. Module Specifications & Public Definitions

### 2.1 `src/artifact_loader/contracts.py`

Uses `pydantic.BaseModel`, `pydantic.ConfigDict`, `pydantic.Field`, and `typing.Annotated` to enforce all schema constraints declaratively at validation time.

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

#### Schema & Constraint Mapping
- **`extra="forbid"`**: Rejects any unexpected JSON keys with `ValidationError` (REQ-02).
- **`strict=True`**: Prevents implicit coercion (e.g., `bool` to `int`, `str` to `int`, `list` vs `tuple` in Python validation; in JSON mode `model_validate_json` parses JSON arrays directly into `tuple[EntrypointStr, ...]`) (REQ-02).
- **`allow_inf_nan=False`**: Rejects non-standard JSON tokens `NaN`, `Infinity`, and `-Infinity` (REQ-02).
- **`plugin_id`**: `str` with `1 <= len(plugin_id) <= 64` (REQ-03).
- **`version_major`**: `int` with `0 <= version_major <= 100` (REQ-04).
- **`timeout_ms`**: `int` with `1 <= timeout_ms <= 60_000` (REQ-05).
- **`entrypoints`**: `tuple[EntrypointStr, ...]` with `1 <= len(entrypoints) <= 16`, where each element is a `str` with `1 <= len(item) <= 128` (REQ-06).

---

### 2.2 `src/artifact_loader/loader.py`

```python
from pathlib import Path

from artifact_loader.contracts import PluginManifest

_MIN_MAX_BYTES: int = 1
_MAX_MAX_BYTES: int = 1_048_576
_DEFAULT_MAX_BYTES: int = 65_536


def load_plugin_manifest(
    root_dir: Path,
    relative_path: str,
    *,  # keyword-only
    max_bytes: int = _DEFAULT_MAX_BYTES,
) -> PluginManifest: ...
```

---

## 3. Algorithms & Execution Flow

`load_plugin_manifest(root_dir, relative_path, *, max_bytes=65_536)` executes a deterministic, fail-fast pipeline. No file is opened or parsed until all parameter and path-containment invariants pass.

### Step 1: Validate `max_bytes` (REQ-07)
1. Check `isinstance(max_bytes, bool) or not isinstance(max_bytes, int)` (note: `bool` is a subclass of `int` in Python, so `bool` must be explicitly rejected first).
2. Check `not (_MIN_MAX_BYTES <= max_bytes <= _MAX_MAX_BYTES)`.
3. If either fails, raise `ValueError(f"max_bytes must be an int in {_MIN_MAX_BYTES}..{_MAX_MAX_BYTES}, got {max_bytes!r}")`.

### Step 2: Validate `root_dir` (REQ-08)
1. Verify `isinstance(root_dir, Path)`; if not, raise `ValueError("root_dir must be a pathlib.Path")`.
2. Canonicalize `root_dir` via `resolved_root = root_dir.resolve(strict=True)` inside a `try ... except OSError as exc:` block, raising `ValueError(f"root_dir does not exist or cannot be resolved: {root_dir}") from exc`.
3. Verify `resolved_root.is_dir()`; if not, raise `ValueError(f"root_dir is not a directory: {root_dir}")`.

### Step 3: Validate `relative_path` Syntax (REQ-09)
1. Verify `isinstance(relative_path, str)` and `len(relative_path) > 0`; if empty or not a `str`, raise `ValueError("relative_path must be a non-empty string")`.
2. Reject null bytes (`"\x00" in relative_path`) with `ValueError`.
3. Construct `rel_path = Path(relative_path)`.
4. Reject absolute paths: if `rel_path.is_absolute()`, raise `ValueError(f"relative_path must be relative, got {relative_path!r}")`.

### Step 4: Canonicalize Target & Enforce Containment (REQ-09, REQ-10, REQ-11)
1. Join `candidate = resolved_root / rel_path`.
2. Resolve symlinks and `..` segments via `resolved_target = candidate.resolve(strict=True)`. Catch `OSError` (e.g., `FileNotFoundError`, symlink loops `RuntimeError`/`OSError`) and raise `ValueError(f"Target manifest path cannot be resolved: {relative_path!r}") from exc`.
3. Verify containment using `Path.is_relative_to`:
   ```python
   if not resolved_target.is_relative_to(resolved_root) or resolved_target == resolved_root:
       raise ValueError(f"Target path escapes root_dir: {relative_path!r}")
   ```
   Using `is_relative_to()` avoids string-prefix pitfalls (e.g., `<HOST_PATH>` matching `<HOST_PATH>`). Checking `resolved_target != resolved_root` ensures the root directory itself is not accepted.
4. Verify regular file status: `if not resolved_target.is_file(): raise ValueError(f"Target path is not a regular file: {relative_path!r}")`.

### Step 5: Bounded Binary Read (REQ-12)
1. Open `resolved_target` in binary mode (`with resolved_target.open("rb") as fh:`).
2. Read at most `max_bytes + 1` bytes: `payload = fh.read(max_bytes + 1)`.
3. If `len(payload) > max_bytes`, raise `ValueError(f"Manifest exceeds max_bytes limit of {max_bytes} bytes")` immediately without invoking JSON parsing.

### Step 6: Direct Schema Validation (REQ-13, REQ-14)
1. Return `PluginManifest.model_validate_json(payload)` directly.
2. Do not call `json.loads` anywhere in the pipeline. Pydantic v2's `model_validate_json` accepts `bytes` directly, decoding UTF-8 and validating the JSON AST in a single pass.
3. Let `pydantic.ValidationError` (which inherits from `ValueError`) propagate directly to the caller.

---

## 4. Error-Handling Matrix

| Failure Condition | Detection Stage | Exception Raised | Notes |
|---|---|---|---|
| `max_bytes` is `bool`, non-`int`, `< 1`, or `> 1_048_576` | Step 1 | `ValueError` | Checked before any filesystem access |
| `root_dir` missing, unresolvable, or not a directory | Step 2 | `ValueError` | Wraps `OSError` via `raise ... from exc` |
| `relative_path` empty, contains `\x00`, or is absolute | Step 3 | `ValueError` | Checked before joining or resolving |
| `../` traversal or symlink escaping `resolved_root` | Step 4 | `ValueError` | Enforced via `resolve(strict=True)` + `is_relative_to` |
| Target missing, broken symlink, or directory/special file | Step 4 | `ValueError` | Checked via `resolve(strict=True)` + `is_file()` |
| File size `> max_bytes` | Step 5 | `ValueError` | Detected by reading `max_bytes + 1` bytes; parser not called |
| Invalid UTF-8, invalid JSON, extra keys, coercion, `NaN`/`Inf`, or field bounds | Step 6 | `pydantic.ValidationError` | Subclass of `ValueError`; propagates unwrapped |

---

## 5. Testing Strategy (`tests/test_artifact_loader.py`)

Unit tests using `pytest` and `tmp_path` will cover:
1. **Happy Path**: Loading a valid manifest from a nested subdirectory returns a `PluginManifest` with exact field values and `entrypoints` as a `tuple[str, ...]`.
2. **Strict Schema Enforcement**:
   - Extra/unknown keys rejected (`ValidationError`).
   - `bool` (`true`/`false`) and `str` (`"1"`) values for `int` fields rejected without coercion.
   - `NaN` and `Infinity` numeric literals rejected.
   - Boundary checks on `plugin_id` (length `0`, `1`, `64`, `65`), `version_major` (`-1`, `0`, `100`, `101`), `timeout_ms` (`0`, `1`, `60_000`, `60_001`), and `entrypoints` (`[]`, `1` item, `16` items, `17` items, `[""]`, 128-char item, 129-char item).
3. **Path Containment**:
   - `../` and `sub/../../` traversals rejected with `ValueError`.
   - Absolute paths (e.g., `/etc/passwd` and even an absolute path inside `root_dir`) rejected with `ValueError`.
   - Symlink inside `root_dir` pointing outside `root_dir` rejected with `ValueError`.
   - Symlink inside `root_dir` pointing to a valid file inside `root_dir` succeeds.
   - Empty `relative_path`, non-existent `root_dir`, file as `root_dir`, missing target file, and directory target rejected with `ValueError`.
4. **Bounded Read & Parameter Validation**:
   - File of exact size `max_bytes` succeeds; file of size `max_bytes + 1` raises `ValueError` before `model_validate_json` is called (verifiable with `monkeypatch` spy on `PluginManifest.model_validate_json`).
   - Invalid `max_bytes` (`0`, `-5`, `1_048_577`, `True`, `False`, `1.5`) raises `ValueError`.
