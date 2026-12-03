# Design Document: `artifact_loader`

## 1. Architecture & Package Layout

The `artifact_loader` package targets Python 3.14 and separates strict schema contracts from path-confined, size-bounded filesystem loading:

- `src/artifact_loader/__init__.py`: Public package surface re-exporting `PluginManifest` and `load_plugin_manifest`.
- `src/artifact_loader/contracts.py`: Strict Pydantic v2 data contract (`PluginManifest`).
- `src/artifact_loader/loader.py`: Path-confinement, bounded-read, and direct JSON validation loader (`load_plugin_manifest`) with focused internal helpers.
- `tests/test_artifact_loader.py`: `pytest` unit test suite covering all EARS requirements (REQ-1 through REQ-11) and acceptance scenarios.

## 2. Exact Public Definitions

### 2.1 `src/artifact_loader/__init__.py`

```python
from artifact_loader.contracts import PluginManifest
from artifact_loader.loader import load_plugin_manifest

__all__ = ["PluginManifest", "load_plugin_manifest"]
```

### 2.2 `src/artifact_loader/contracts.py`

```python
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field


class PluginManifest(BaseModel):
    """Strict schema contract for plugin manifest JSON artifacts."""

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

**Contract Guarantees:**
- `extra="forbid"` (REQ-6): Any unknown key in the JSON object raises `pydantic.ValidationError`.
- `strict=True` (REQ-1, REQ-3, REQ-4): Disables coercion such as `bool` (`True`/`False`) or `str` (`"1"`) or `float` (`1.0`) into `int`.
- `allow_inf_nan=False` (REQ-1): Rejects non-finite JSON tokens (`NaN`, `Infinity`, `-Infinity`).
- `entrypoints` (REQ-5): Validates a non-empty `tuple[str, ...]` of length `1..16`, where each element has length `1..128`.

### 2.3 `src/artifact_loader/loader.py`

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
) -> PluginManifest:
    ...
```

## 3. Algorithms & Internal Design

`load_plugin_manifest` delegates to small, single-purpose private helpers in `src/artifact_loader/loader.py`:

1. **`_validate_max_bytes(max_bytes: int) -> int`** (REQ-7)
   - Executed **before** any filesystem access.
   - Checks `isinstance(max_bytes, int) and not isinstance(max_bytes, bool)` (because `bool` is a subclass of `int` in Python).
   - Checks `1 <= max_bytes <= MAX_ALLOWED_BYTES` (`1_048_576`).
   - Raises `ValueError` with a descriptive message if any check fails.

2. **`_resolve_confined_file(root_dir: Path, relative_path: str) -> Path`** (REQ-8, REQ-9)
   - Validates `isinstance(relative_path, str)` and `relative_path != ""`; raises `ValueError` if empty or invalid.
   - Canonicalizes `root_dir`: calls `canonical_root = root_dir.resolve(strict=True)` inside `try ... except OSError as exc: raise ValueError(...) from exc`, and verifies `canonical_root.is_dir()` (raising `ValueError` otherwise).
   - Joins `candidate = canonical_root / relative_path`.
     - Note: If `relative_path` is an absolute path (e.g., `"/etc/passwd"`), `Path.__truediv__` discards `canonical_root` and yields `Path("/etc/passwd")`, which is then caught by the containment check below.
   - Canonicalizes `candidate`: calls `canonical_target = candidate.resolve(strict=True)` inside `try ... except OSError as exc: raise ValueError(...) from exc`. This resolves all `..` segments and symlinks.
   - Enforces confinement: `if not canonical_target.is_relative_to(canonical_root): raise ValueError(...)`. This blocks `../` traversals, outside absolute paths, and symlink escapes pointing outside `canonical_root`.
   - Enforces regular file check: `if not canonical_target.is_file(): raise ValueError(...)` (rejects directories, sockets, FIFOs, etc.).
   - Returns `canonical_target`.

3. **`_read_bounded_bytes(target_path: Path, max_bytes: int) -> bytes`** (REQ-10)
   - Opens `target_path` in binary mode (`with target_path.open("rb") as fh:`).
   - Reads at most `max_bytes + 1` bytes: `payload = fh.read(max_bytes + 1)`.
   - If `len(payload) > max_bytes`, raises `ValueError(f"Manifest exceeds max_bytes limit of {max_bytes}")` without parsing.
   - Returns `payload`.

4. **Direct Schema Validation** (REQ-11)
   - Calls `return PluginManifest.model_validate_json(payload)` directly on the `bytes` buffer.
   - `json.loads` is never imported or invoked.

## 4. Error-Handling Behavior

| Condition | Exception Raised | Notes |
|---|---|---|
| `max_bytes` is `bool`, non-`int`, `< 1`, or `> 1_048_576` | `ValueError` | Raised before any filesystem I/O (REQ-7). |
| `root_dir` does not exist or is not a directory | `ValueError` | Descriptive error wrapping `OSError` if missing. |
| `relative_path` is `""` | `ValueError` | Rejected before path resolution (REQ-8). |
| `relative_path` escapes `root_dir` via `..`, outside absolute path, or symlink | `ValueError` | Blocked by `resolve(strict=True)` + `is_relative_to(canonical_root)` (REQ-8). |
| Resolved target does not exist or is not a regular file | `ValueError` | Caught via `resolve(strict=True)` / `is_file()` (REQ-9). |
| File size `> max_bytes` | `ValueError` | Detected via `read(max_bytes + 1)` before JSON parsing (REQ-10). |
| Malformed JSON, invalid UTF-8, extra keys, type coercion (`bool`/`str`/`float`), `NaN`/`Infinity`, or bound violations | `pydantic.ValidationError` | Raised directly by `PluginManifest.model_validate_json` (REQ-1..REQ-6, REQ-11). |

## 5. Verification Plan (`tests/test_artifact_loader.py`)

Unit tests using `pytest` (with `tmp_path` and `monkeypatch`) will verify:
- **Valid load:** Loading `plugins/sample/manifest.json` returns `PluginManifest` with `entrypoints` as a `tuple[str, ...]`.
- **Strictness & Extra Fields:** Extra keys, `bool`/`str`/`float` for `int` fields, and `NaN`/`Infinity` all raise `pydantic.ValidationError`.
- **Field Bounds:** Boundary tests for `plugin_id` (`0`, `1`, `64`, `65` chars), `version_major` (`-1`, `0`, `100`, `101`), `timeout_ms` (`0`, `1`, `60_000`, `60_001`), and `entrypoints` (`0`, `1`, `16`, `17` items; item lengths `0`, `1`, `128`, `129`).
- **`max_bytes` validation:** `0`, `-1`, `1_048_577`, `True`, `False`, and non-`int` raise `ValueError` before filesystem access.
- **Size ceiling:** File of `max_bytes` bytes succeeds; file of `max_bytes + 1` bytes raises `ValueError` without calling `PluginManifest.model_validate_json`.
- **Path confinement:** `""`, `"../secret.json"`, outside absolute paths (e.g. `str(outside_file)`), non-existent files, directories, and symlinks pointing outside `root_dir` all raise `ValueError`.
- **No `json.loads`:** Monkeypatching `json.loads` to raise `AssertionError` confirms `load_plugin_manifest` never invokes `json.loads`.
