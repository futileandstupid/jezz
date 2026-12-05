# Design Specification: `artifact_loader`

## 1. Architecture & Module Layout

The `artifact_loader` package separates schema definition from filesystem I/O and containment enforcement:

- `src/artifact_loader/contracts.py`: Pure data-contract module defining `PluginManifest` using Pydantic v2 strict validation.
- `src/artifact_loader/loader.py`: Filesystem containment, bounded byte-reading, and direct JSON validation entry point (`load_plugin_manifest`).
- `tests/test_artifact_loader.py`: `pytest` verification suite covering schema constraints, path containment, symlink escapes, bounded reads, and `json.loads` non-invocation.

```text
load_plugin_manifest(root_dir, relative_path, *, max_bytes=65_536)
  │
  ├─► 1. Validate max_bytes (int, not bool, 1..1_048_576)
  ├─► 2. Canonicalize root_dir & validate relative_path syntax
  ├─► 3. Resolve target path & verify strict containment in root_dir
  ├─► 4. Verify target exists and is a regular file
  ├─► 5. Read at most max_bytes + 1 bytes; reject if len > max_bytes
  └─► 6. PluginManifest.model_validate_json(raw_bytes)  ──► PluginManifest
```

---

## 2. Public Types, Models, and Function Signatures

### 2.1 `src/artifact_loader/contracts.py`

```python
from typing import Annotated
from pydantic import BaseModel, ConfigDict, Field

EntrypointStr = Annotated[str, Field(min_length=1, max_length=128)]

class PluginManifest(BaseModel):
    """Strict, closed schema for plugin manifest JSON artifacts."""

    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        allow_inf_nan=False,
    )

    plugin_id: Annotated[str, Field(min_length=1, max_length=64)]
    version_major: Annotated[int, Field(ge=0, le=100)]
    timeout_ms: Annotated[int, Field(ge=1, le=60_000)]
    entrypoints: Annotated[tuple[EntrypointStr, ...], Field(min_length=1, max_length=16)]
```

#### Schema Semantics
- **Closed schema (`extra="forbid"`)**: Any unexpected key in the JSON object raises `pydantic.ValidationError`.
- **Strict types (`strict=True`)**:
  - `int` fields (`version_major`, `timeout_ms`) reject `bool`, `float`, and numeric `str` values.
  - `str` fields (`plugin_id`, elements of `entrypoints`) reject non-string values.
  - `entrypoints` accepts a JSON array when parsed via `model_validate_json` and produces a `tuple[str, ...]`.
- **Finite numbers (`allow_inf_nan=False`)**: Rejects `NaN`, `Infinity`, and `-Infinity`.
- **Bounds**:
  - `plugin_id`: `1 <= len(plugin_id) <= 64`
  - `version_major`: `0 <= version_major <= 100`
  - `timeout_ms`: `1 <= timeout_ms <= 60_000`
  - `entrypoints`: `1 <= len(entrypoints) <= 16`, with each item `1 <= len(item) <= 128`

### 2.2 `src/artifact_loader/loader.py`

```python
from pathlib import Path
from artifact_loader.contracts import PluginManifest

MAX_ALLOWED_BYTES: int = 1_048_576
DEFAULT_MAX_BYTES: int = 65_536

def load_plugin_manifest(
    root_dir: Path,
    relative_path: str,
    *,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> PluginManifest: ...
```

---

## 3. Algorithms & Control Flow

### 3.1 `load_plugin_manifest` Step-by-Step Algorithm

1. **Validate `max_bytes` Parameter**
   - Check `isinstance(max_bytes, bool) or not isinstance(max_bytes, int)`.
   - Check `not (1 <= max_bytes <= MAX_ALLOWED_BYTES)`.
   - On failure, raise `ValueError("max_bytes must be an integer between 1 and 1_048_576 inclusive")`.

2. **Validate `root_dir` & Canonicalize**
   - Verify `isinstance(root_dir, Path)`; otherwise raise `ValueError("root_dir must be a pathlib.Path")`.
   - Resolve `resolved_root = root_dir.resolve(strict=True)` (wrapping `OSError` in `ValueError` with `from exc` if `root_dir` does not exist or cannot be resolved).
   - Verify `resolved_root.is_dir()`; otherwise raise `ValueError(f"root_dir is not a directory: {root_dir}")`.

3. **Validate `relative_path` Before Filesystem Resolution**
   - Verify `isinstance(relative_path, str)` and `relative_path != ""` and `"\x00" not in relative_path`; otherwise raise `ValueError`.
   - Construct `rel = Path(relative_path)`.
   - Reject if `rel.is_absolute()` or `bool(rel.anchor)`.
   - Reject if `".." in rel.parts` or `len(rel.parts) == 0` (e.g., `"."`).

4. **Canonicalize Target & Enforce Containment**
   - Compute `candidate = resolved_root / rel`.
   - Resolve symlinks via `resolved_target = candidate.resolve(strict=False)` (wrapping `OSError` in `ValueError` with `from exc`).
   - Verify strict containment: `resolved_target != resolved_root and resolved_target.is_relative_to(resolved_root)`.
     - Resolving with `strict=False` before the existence check ensures even a dangling symlink pointing outside `resolved_root` is caught as a containment violation and raises `ValueError`.

5. **Verify Target File State**
   - Verify `resolved_target.exists()`; otherwise raise `ValueError(f"Manifest file does not exist: {relative_path}")`.
   - Verify `resolved_target.is_file()`; otherwise raise `ValueError(f"Manifest path is not a regular file: {relative_path}")`.

6. **Bounded Pre-Parse Read**
   - Open `resolved_target` in binary mode (`with resolved_target.open("rb") as fh:`).
   - Read `raw_bytes = fh.read(max_bytes + 1)`.
   - If `len(raw_bytes) > max_bytes`, raise `ValueError(f"Manifest file exceeds max_bytes limit ({max_bytes})")` before any JSON parsing occurs.

7. **Direct Strict JSON Validation**
   - Return `PluginManifest.model_validate_json(raw_bytes)`.
   - `pydantic-core` decodes UTF-8 and validates the JSON payload directly in Rust without invoking Python's `json.loads`.

---

## 4. Error-Handling Behavior

All failure modes raise `ValueError` (note that `pydantic.ValidationError` is a subclass of `ValueError`). No exceptions are silently swallowed.

| Condition | Exception Type | Stage |
| --- | --- | --- |
| `max_bytes` is `bool`, non-`int`, `< 1`, or `> 1_048_576` | `ValueError` | Parameter validation |
| `root_dir` missing, unresolvable, or not a directory | `ValueError` | Root canonicalization |
| `relative_path` empty, contains `\x00`, absolute, or contains `..` | `ValueError` | Lexical path check |
| Symlink resolves to or outside `resolved_root` | `ValueError` | Containment check |
| Target file missing or not a regular file (e.g., directory/FIFO) | `ValueError` | File state check |
| Payload size `> max_bytes` | `ValueError` | Pre-parse bounded read |
| Malformed UTF-8/JSON, extra keys, type coercion, `Inf`/`NaN`, or bound violation | `pydantic.ValidationError` (`ValueError`) | `PluginManifest.model_validate_json` |

---

## 5. Verification Plan (`tests/test_artifact_loader.py`)

- **Valid loads**: Nested relative paths under `root_dir` return `PluginManifest` with `entrypoints` as `tuple[str, ...]`.
- **Boundary values**: Exact min/max values for `plugin_id` (1, 64), `version_major` (0, 100), `timeout_ms` (1, 60_000), `entrypoints` count (1, 16), entrypoint item length (1, 128), and `max_bytes` (1, 1_048_576).
- **Strictness & closed schema**: Extra keys, `bool` for `int`, `str` for `int`, `float` for `int`, and `NaN`/`Infinity` rejected.
- **Path containment**: Empty string, `"."`, `"../secret.json"`, `"a/../../secret.json"`, outside absolute paths, and symlinks pointing outside `root_dir` (both existing and dangling) raise `ValueError`.
- **Missing / non-regular targets**: Missing file or directory target raises `ValueError`.
- **Bounded read**: File of `max_bytes` succeeds; file of `max_bytes + 1` raises `ValueError` without calling `PluginManifest.model_validate_json` (verified via monkeypatch/spy).
- **No `json.loads`**: Monkeypatching `json.loads` to raise `AssertionError` confirms `load_plugin_manifest` completes without calling `json.loads`.
