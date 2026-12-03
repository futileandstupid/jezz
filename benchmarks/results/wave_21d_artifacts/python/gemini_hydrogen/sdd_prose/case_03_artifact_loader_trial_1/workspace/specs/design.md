# design.md
# Design: `artifact_loader` Package

## 1. Architecture & Module Layout

The `artifact_loader` package separates strict schema modeling from filesystem confinement and bounded I/O into two cohesive modules, exposed through a minimal package root:

```text
src/artifact_loader/
├── __init__.py      # Public API exports (PluginManifest, load_plugin_manifest)
├── contracts.py     # Strict Pydantic v2 data contract (PluginManifest)
└── loader.py        # Path confinement, symlink containment, bounded read, and JSON validation
tests/
└── test_artifact_loader.py  # Unit tests for schema boundaries, security confinement, and I/O limits
```

### Responsibility Boundaries
- **`contracts.py`**: Pure data validation and immutability. Owns `PluginManifest` and all field constraints. Performs no filesystem I/O.
- **`loader.py`**: Untrusted path sanitization, canonical root confinement, bounded byte reading, and delegation to `PluginManifest.model_validate_json`. Never calls `json.loads`.
- **`__init__.py`**: Re-exports `PluginManifest` and `load_plugin_manifest` via `__all__`.

---

## 2. Exact Public Type & Function Definitions

### 2.1 `src/artifact_loader/__init__.py`
```python
from artifact_loader.contracts import PluginManifest
from artifact_loader.loader import load_plugin_manifest

__all__ = [
    "PluginManifest",
    "load_plugin_manifest",
]
```

### 2.2 `src/artifact_loader/contracts.py`
```python
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field


class PluginManifest(BaseModel):
    """Immutable, strictly-validated plugin manifest contract."""

    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        allow_inf_nan=False,
        frozen=True,
    )

    plugin_id: Annotated[str, Field(min_length=1, max_length=64)]
    version_major: Annotated[int, Field(ge=0, le=100)]
    timeout_ms: Annotated[int, Field(ge=1, le=60_000)]
    entrypoints: Annotated[
        tuple[Annotated[str, Field(min_length=1, max_length=128)], ...],
        Field(min_length=1, max_length=16),
    ]
```

#### Schema Design Notes
- `extra="forbid"` rejects any unexpected JSON key with `pydantic.ValidationError`.
- `strict=True` prevents implicit coercion (e.g., `bool` or `str` to `int`, `int` to `str`) while natively accepting JSON arrays for `tuple[str, ...]` when invoked via `PluginManifest.model_validate_json(...)`.
- `allow_inf_nan=False` rejects non-finite numeric literals (`NaN`, `Infinity`, `-Infinity`).
- `frozen=True` ensures loaded manifest instances are immutable.

### 2.3 `src/artifact_loader/loader.py`
```python
from pathlib import Path
from typing import Final

from artifact_loader.contracts import PluginManifest

_MIN_MAX_BYTES: Final[int] = 1
_MAX_MAX_BYTES: Final[int] = 1_048_576
_DEFAULT_MAX_BYTES: Final[int] = 65_536


def load_plugin_manifest(
    root_dir: Path,
    relative_path: str,
    *,
    max_bytes: int = _DEFAULT_MAX_BYTES,
) -> PluginManifest:
    """Load and strictly validate a PluginManifest JSON file confined within root_dir."""
```

Internal cohesive helpers in `loader.py`:
- `def _validate_max_bytes(max_bytes: int) -> int`: Validates `type(max_bytes) is int` (rejecting `bool`) and `_MIN_MAX_BYTES <= max_bytes <= _MAX_MAX_BYTES`.
- `def _resolve_confined_file(root_dir: Path, relative_path: str) -> Path`: Performs lexical path validation, canonicalizes `root_dir` and the target path, enforces containment, and verifies the target is a regular file.
- `def _read_bounded_bytes(file_path: Path, max_bytes: int) -> bytes`: Checks `st_size` and reads at most `max_bytes + 1` bytes, raising `ValueError` if exceeded.

---

## 3. Algorithms

### 3.1 `max_bytes` Validation
1. Check `isinstance(max_bytes, bool) or not isinstance(max_bytes, int)`. If true, raise `ValueError("max_bytes must be an int between 1 and 1048576")`.
2. Check `max_bytes < _MIN_MAX_BYTES or max_bytes > _MAX_MAX_BYTES`. If true, raise `ValueError(...)`.

### 3.2 Lexical & Canonical Path Confinement (`_resolve_confined_file`)
1. **Lexical checks on `relative_path` (before any filesystem access)**:
   - Require `isinstance(relative_path, str)` and `relative_path != ""`.
   - Reject null bytes (`"\x00" in relative_path`).
   - Construct `rel = Path(relative_path)`.
   - Reject absolute or drive-anchored paths (`rel.is_absolute()` or `relative_path.startswith(("/", "\\"))`).
   - Reject any `".."` segment in `rel.parts`.
   - Raise `ValueError` immediately if any lexical check fails.
2. **Root canonicalization**:
   - Validate `isinstance(root_dir, Path)`.
   - Canonicalize `resolved_root = root_dir.resolve(strict=True)` inside a `try/except OSError` block; on failure raise `ValueError("Invalid root_dir") from exc`.
   - Verify `resolved_root.is_dir()`; otherwise raise `ValueError("root_dir must be a directory")`.
3. **Target canonicalization & symlink containment**:
   - Join `candidate = resolved_root / rel`.
   - Canonicalize `resolved_target = candidate.resolve(strict=True)` inside `try/except (OSError, RuntimeError)` (catching missing paths and symlink loops); on failure raise `ValueError(...) from exc`.
   - Enforce strict containment: check `resolved_target.is_relative_to(resolved_root)` and `resolved_target != resolved_root`. If either fails (e.g., a symlink pointing outside `root_dir`, or `relative_path` resolving to `root_dir` itself such as `"."`), raise `ValueError("Path escapes root_dir")`.
   - Verify `resolved_target.is_file()`; otherwise raise `ValueError("Target path is not a regular file")`.

### 3.3 Bounded File Read & Direct Validation
1. Inspect `resolved_target.stat().st_size`; if `st_size > max_bytes`, raise `ValueError` immediately without opening or reading the file.
2. Open `resolved_target` with `open("rb")` and read `payload = f.read(max_bytes + 1)` to guard against concurrent file growth between `stat()` and `read()`.
3. If `len(payload) > max_bytes`, raise `ValueError(f"Manifest exceeds max_bytes limit of {max_bytes}")` before any JSON parsing.
4. Return `PluginManifest.model_validate_json(payload)` directly (never calling `json.loads`).

---

## 4. Error-Handling Behavior

| Condition | Exception Raised | Notes |
|---|---|---|
| `max_bytes` is `bool`, non-`int`, `< 1`, or `> 1_048_576` | `ValueError` | Checked first, before any path or I/O operations. |
| `relative_path` is empty, has `\x00`, is absolute, or contains `..` | `ValueError` | Rejected lexically before touching the filesystem. |
| `root_dir` does not exist or is not a directory | `ValueError` | Wrapped from `OSError` with `from exc` (never silently swallowed). |
| Target path does not exist, is a symlink loop, or is not a regular file | `ValueError` | Wrapped from `OSError`/`RuntimeError` with `from exc`. |
| Resolved target (including symlink target) is outside `resolved_root` | `ValueError` | Enforced via `resolve(strict=True)` + `is_relative_to`. |
| File size `> max_bytes` (via `stat()` or `read(max_bytes + 1)`) | `ValueError` | Raised prior to `PluginManifest.model_validate_json`. |
| Malformed JSON, extra keys, type coercion (`bool`/`str` as `int`), non-finite float, or bound violation | `pydantic.ValidationError` | Raised directly by `PluginManifest.model_validate_json` (note: `ValidationError` is also a `ValueError` subclass in Pydantic v2). |

---

## 5. Verification Plan (`tests/test_artifact_loader.py`)

Unit tests using `pytest` and `tmp_path`:
1. **Normal flow**: Valid manifest at nested path returns `PluginManifest` with `entrypoints` as `tuple[str, ...]`. Spy/monkeypatch `json.loads` to assert it is never called.
2. **Schema strictness**:
   - Extra key rejected with `ValidationError`.
   - `bool` (`True`/`False`) and `str` (`"1"`/`"500"`) rejected for `version_major` and `timeout_ms`.
   - Non-finite floats (`NaN`, `Infinity`) rejected.
   - Boundary checks: `plugin_id` lengths `0` and `65` rejected (`1` and `64` accepted); `version_major` `-1` and `101` rejected (`0` and `100` accepted); `timeout_ms` `0` and `60_001` rejected (`1` and `60_000` accepted); `entrypoints` with `0` items, `17` items, item length `0`, and item length `129` rejected (`1` and `16` items, item lengths `1` and `128` accepted).
3. **Path confinement & symlinks**:
   - Reject `""`, `"a\x00b.json"`, `"."`, `"../secret.json"`, `"sub/../../secret.json"`, and absolute paths like `"/etc/passwd"` with `ValueError`.
   - Reject symlink inside `root_dir` pointing to a file outside `root_dir` with `ValueError`.
   - Reject missing file and directory target with `ValueError`.
4. **Bounded read & `max_bytes` validation**:
   - File of `max_bytes + 1` bytes raises `ValueError` before `PluginManifest.model_validate_json` is invoked (verified via spy/monkeypatch).
   - File of exactly `max_bytes` bytes succeeds.
   - Invalid `max_bytes` (`0`, `-1`, `1_048_577`, `True`, `False`) raises `ValueError` immediately.
