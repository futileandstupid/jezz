# design.md
# Design: artifact_loader

## 1. Module Architecture & Package Layout

The `artifact_loader` package is organized into two focused runtime modules and a dedicated `pytest` suite, targeting Python 3.14:

- `src/artifact_loader/__init__.py`: Package marker re-exporting `PluginManifest` and `load_plugin_manifest`.
- `src/artifact_loader/contracts.py`: Defines the strict Pydantic v2 data contract `PluginManifest`.
- `src/artifact_loader/loader.py`: Implements `load_plugin_manifest` with parameter validation, canonical path/symlink containment, bounded binary reads, and direct JSON validation.
- `tests/test_artifact_loader.py`: Unit tests covering valid loading, schema strictness, path/symlink containment, and byte-limit enforcement.

```text
load_plugin_manifest(root_dir, relative_path, *, max_bytes=65_536)
  ├─► 1. Validate max_bytes (int, not bool, 1..1_048_576) & relative_path (non-empty, non-absolute)
  ├─► 2. Canonicalize root_dir (exists, is_dir) & target path (resolve, is_relative_to, is_file)
  ├─► 3. Bounded read: open("rb").read(max_bytes + 1) -> reject if len(data) > max_bytes
  └─► 4. PluginManifest.model_validate_json(data) -> PluginManifest (or ValidationError)
```

## 2. Public Types, Models, and Function Signatures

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

**Design Notes:**
- `ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)` ensures:
  - Unknown keys raise `pydantic.ValidationError` (`extra="forbid"`).
  - Booleans (`True`/`False`) and numeric strings (`"5000"`) are rejected for `int` fields (`strict=True`).
  - Non-finite JSON numeric literals (`NaN`, `Infinity`, `-Infinity`) are rejected (`allow_inf_nan=False`).
- `PluginManifest.model_validate_json(data)` parses JSON arrays directly into `tuple[EntrypointStr, ...]` under `strict=True` without an intermediate `json.loads` call.

### `src/artifact_loader/loader.py`

```python
from pathlib import Path
from artifact_loader.contracts import PluginManifest

MIN_MANIFEST_BYTES: int = 1
MAX_MANIFEST_BYTES: int = 1_048_576
DEFAULT_MAX_BYTES: int = 65_536

def load_plugin_manifest(
    root_dir: Path,
    relative_path: str,
    *,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> PluginManifest:
    """Load and strictly validate a plugin manifest JSON file confined to root_dir."""
```

## 3. Algorithms & Control Flow

`load_plugin_manifest` executes the following sequential validation and I/O pipeline:

1. **Pre-I/O Parameter Validation** (REQ-3.1, REQ-2.2):
   - Reject `max_bytes` if `isinstance(max_bytes, bool)` or `not isinstance(max_bytes, int)` or `not (MIN_MANIFEST_BYTES <= max_bytes <= MAX_MANIFEST_BYTES)` by raising `ValueError`.
   - Reject `relative_path` if `not isinstance(relative_path, str)` or `not relative_path` by raising `ValueError`.
   - Reject `relative_path` if `Path(relative_path).is_absolute()` by raising `ValueError` (prevents `pathlib.Path.__truediv__` from discarding `root_dir`).

2. **Root Directory Canonicalization** (REQ-2.1, REQ-2.3):
   - Reject `root_dir` if `not isinstance(root_dir, Path)`.
   - Resolve `root_dir` via `resolved_root = root_dir.resolve()` (wrapping `OSError` / `RuntimeError` into `ValueError`).
   - Verify `resolved_root.exists()` and `resolved_root.is_dir()`; otherwise raise `ValueError`.

3. **Target Path & Symlink Containment** (REQ-2.1, REQ-2.2, REQ-2.3):
   - Construct `candidate = resolved_root / relative_path`.
   - Canonicalize `resolved_target = candidate.resolve()` (catching `OSError` / `RuntimeError`, including symlink loops, and raising `ValueError`).
   - Verify `resolved_target.is_relative_to(resolved_root)` and `resolved_target != resolved_root`; otherwise raise `ValueError` before opening the file. This blocks both `../` traversal and symlinks inside `root_dir` pointing outside `root_dir`.
   - Verify `resolved_target.exists()` and `resolved_target.is_file()`; otherwise raise `ValueError`.

4. **Bounded Read** (REQ-3.2):
   - Open `resolved_target` in binary read mode (`"rb"`).
   - Read at most `max_bytes + 1` bytes: `raw_bytes = f.read(max_bytes + 1)`.
   - If `len(raw_bytes) > max_bytes`, raise `ValueError` immediately before invoking Pydantic.

5. **Direct JSON Validation** (REQ-3.3, REQ-1.1, REQ-1.2):
   - Return `PluginManifest.model_validate_json(raw_bytes)` directly without calling `json.loads`.

## 4. Error-Handling Behavior

| Condition | Exception Raised | Stage |
|---|---|---|
| `max_bytes` is `bool`, non-`int`, `< 1`, or `> 1_048_576` | `ValueError` | Pre-I/O |
| `relative_path` is empty, non-`str`, or absolute | `ValueError` | Pre-I/O |
| `root_dir` missing or not a directory | `ValueError` | Canonicalization |
| `../` escape, symlink escape, or symlink loop | `ValueError` | Containment |
| Target missing or not a regular file | `ValueError` | Containment |
| Target size `> max_bytes` | `ValueError` | Bounded Read |
| Invalid JSON, extra keys, type coercion, `NaN`/`Inf`, or out-of-range fields | `pydantic.ValidationError` | Schema Validation |

No exceptions are silently swallowed (`except Exception: pass` is never used). All `OSError`/`RuntimeError` failures during path resolution or file opening are either raised as `ValueError` with descriptive context or propagated cleanly.

## 5. Verification Strategy (`tests/test_artifact_loader.py`)

Unit tests using `pytest` and `tmp_path`:
- **Normal flow**: Valid `plugins/demo/manifest.json` returns `PluginManifest` with exact field values and `tuple` `entrypoints`.
- **Schema strictness**: Extra fields, `bool`/`str` coercion for `version_major`/`timeout_ms`, `NaN`/`Infinity`, and boundary violations on `plugin_id` (`0`, `65`), `version_major` (`-1`, `101`), `timeout_ms` (`0`, `60_001`), and `entrypoints` (`[]`, `17` items, `""`, `129`-char item) all raise `ValidationError`.
- **Path & symlink containment**: Empty `relative_path`, `../secret.json`, outside absolute paths (`/etc/passwd`), missing `root_dir`, file `root_dir`, directory target, and symlinks pointing outside `root_dir` all raise `ValueError`.
- **Bounded read & `max_bytes`**: `max_bytes=0`, `max_bytes=1_048_577`, `max_bytes=True`, and files of size `max_bytes + 1` raise `ValueError` before `PluginManifest.model_validate_json` is called (verified via `monkeypatch`).
- **No `json.loads`**: Verified that `load_plugin_manifest` calls `PluginManifest.model_validate_json` directly without `json.loads`.
