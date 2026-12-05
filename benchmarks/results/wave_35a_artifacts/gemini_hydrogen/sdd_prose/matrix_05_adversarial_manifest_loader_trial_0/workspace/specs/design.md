# design.md
# Design: artifact_loader

## 1. Architecture & Module Layout

The `artifact_loader` package is structured into two focused runtime modules and one test suite, targeting Python 3.14 and Pydantic v2:

```
src/
  artifact_loader/
    __init__.py      # Optional public re-exports (PluginManifest, load_plugin_manifest)
    contracts.py     # Strict Pydantic schema models and field constraints
    loader.py        # Root-confined, bounded-size manifest loader
tests/
  test_artifact_loader.py  # pytest suite covering contracts, confinement, and bounds
```

### Responsibility Boundaries
- **`contracts.py`**: Owns schema definition and strict validation rules (`PluginManifest`). Contains no filesystem or I/O logic.
- **`loader.py`**: Owns input parameter validation, path canonicalization, root confinement, bounded binary reading, UTF-8 decoding, and delegation to `PluginManifest.model_validate_json`.
- **`tests/test_artifact_loader.py`**: Verifies all EARS requirements (REQ-1 through REQ-10) and acceptance scenarios.

---

## 2. Exact Public Definitions

### 2.1 `src/artifact_loader/contracts.py`

```python
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field


class PluginManifest(BaseModel):
    """Strictly validated plugin manifest contract."""

    model_config = ConfigDict(
        strict=True,
        extra="forbid",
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

#### Contract Design Notes
- **`strict=True` (REQ-1)**: Rejects implicit coercions such as `bool` (`True`/`False`) for `int` fields, `str` (`"1"`) for `int` fields, or `int` for `str` fields.
- **`extra="forbid"` (REQ-1)**: Rejects any unexpected JSON keys with `pydantic.ValidationError`.
- **`allow_inf_nan=False` (REQ-1)**: Rejects non-finite IEEE-754 tokens (`NaN`, `Infinity`, `-Infinity`).
- **`entrypoints` as `tuple[str, ...]` (REQ-5)**: In Pydantic v2, `model_validate_json` parses JSON arrays directly into `tuple[str, ...]` even under `strict=True`, while enforcing sequence length `1..16` and per-element string length `1..128`.

### 2.2 `src/artifact_loader/loader.py`

```python
from pathlib import Path

from artifact_loader.contracts import PluginManifest

MAX_ALLOWED_BYTES = 1_048_576


def load_plugin_manifest(
    root_dir: Path,
    relative_path: str,
    *,
    max_bytes: int = 65_536,
) -> PluginManifest:
    """Load and strictly validate a plugin manifest confined within root_dir."""
```

---

## 3. Algorithms & Control Flow

### 3.1 `load_plugin_manifest` Execution Pipeline

`load_plugin_manifest` executes five sequential validation and I/O stages with early returns/raises on any violation:

1. **Validate `max_bytes` (REQ-6)**
   - Verify `isinstance(max_bytes, int) and not isinstance(max_bytes, bool)` and `1 <= max_bytes <= 1_048_576`.
   - Raise `ValueError("max_bytes must be an integer between 1 and 1_048_576")` before any filesystem access.

2. **Validate Path Inputs (REQ-7)**
   - Verify `isinstance(relative_path, str)` and `relative_path != ""` and `"\x00" not in relative_path`.
   - Construct `rel = Path(relative_path)` and check `if rel.is_absolute(): raise ValueError(...)`.
   - Verify `isinstance(root_dir, Path)` (or reject invalid root types with `ValueError`).

3. **Canonicalize Root & Enforce Path Confinement (REQ-7, REQ-8)**
   - Resolve `root_dir`: `canonical_root = root_dir.resolve(strict=True)` inside a `try ... except OSError as exc:` block that raises `ValueError("root_dir does not exist or is inaccessible") from exc`.
   - Verify `if not canonical_root.is_dir(): raise ValueError("root_dir must be a directory")`.
   - Resolve target path: `target = (canonical_root / rel).resolve(strict=True)` inside `try ... except OSError as exc:` raising `ValueError("Manifest path does not exist or is inaccessible") from exc`.
   - Check containment: `if not target.is_relative_to(canonical_root): raise ValueError("Manifest path escapes root_dir")`. Because `.resolve(strict=True)` collapses all `..` segments and resolves all symlinks, `is_relative_to(canonical_root)` blocks both traversal segments and symlink escapes.
   - Verify regular file: `if not target.is_file(): raise ValueError("Manifest path is not a regular file")`.

4. **Bounded Binary Read (REQ-9)**
   - Open `target` with `target.open("rb")`.
   - Read at most `max_bytes + 1` bytes: `raw_bytes = fh.read(max_bytes + 1)`.
   - Check `if len(raw_bytes) > max_bytes: raise ValueError(f"Manifest exceeds max_bytes limit of {max_bytes}")`.
   - This guarantees bounded memory usage and prevents `PluginManifest.model_validate_json` from ever being called on oversized payloads.

5. **UTF-8 Decode & Direct Pydantic JSON Validation (REQ-10)**
   - Decode `raw_bytes`: `try: raw_text = raw_bytes.decode("utf-8") except UnicodeDecodeError as exc: raise ValueError("Manifest is not valid UTF-8") from exc`.
   - Return `PluginManifest.model_validate_json(raw_text)` directly without calling `json.loads`.

---

## 4. Error-Handling Behavior

No exceptions are silently swallowed (`except Exception: pass` is prohibited). All errors raise descriptive exceptions:

| Condition | Requirement | Exception Raised |
|---|---|---|
| `max_bytes` is `bool`, non-`int`, `< 1`, or `> 1_048_576` | REQ-6 | `ValueError` |
| `relative_path` is empty, contains NUL, or is absolute | REQ-7 | `ValueError` |
| `root_dir` missing, inaccessible, or not a directory | REQ-7 / REQ-8 | `ValueError` |
| Resolved path escapes `canonical_root` (via `..` or symlink) | REQ-7 | `ValueError` |
| Target path does not exist or is not a regular file | REQ-8 | `ValueError` |
| File byte size exceeds `max_bytes` | REQ-9 | `ValueError` |
| File contents are not valid UTF-8 | REQ-10 | `ValueError` |
| Malformed JSON, extra keys, type mismatch, `NaN`/`Inf`, or out-of-bounds field | REQ-1..REQ-5, REQ-10 | `pydantic.ValidationError` (subclass of `ValueError`) |

---

## 5. Verification Plan (`tests/test_artifact_loader.py`)

Unit tests using `pytest` and `tmp_path`:
1. **Valid manifest loading**: Confirms `PluginManifest` fields and `isinstance(manifest.entrypoints, tuple)`.
2. **Strict schema enforcement**:
   - Extra key (`"author": "alice"`) raises `ValidationError`.
   - Bool/string coercion (`version_major=true`, `version_major="1"`, `timeout_ms=false`, `timeout_ms="5000"`) raises `ValidationError`.
   - Non-finite floats/tokens (`NaN`, `Infinity`) rejected.
   - Boundary violations: `plugin_id` empty / 65 chars; `version_major` `-1` / `101`; `timeout_ms` `0` / `60_001`; `entrypoints` empty / 17 items / empty item / 129-char item.
   - Boundary passes: `plugin_id` 1 & 64 chars; `version_major` `0` & `100`; `timeout_ms` `1` & `60_000`; `entrypoints` 1 & 16 items with 1 & 128 chars.
3. **Path confinement**:
   - Relative traversal (`"../outside.json"`, `"sub/../../outside.json"`) raises `ValueError`.
   - Absolute path (`"<HOST_PATH>"` or `str(tmp_path / "x.json")`) raises `ValueError`.
   - Empty `relative_path` (`""`) raises `ValueError`.
   - Symlink inside `root_dir` targeting a file outside `root_dir` raises `ValueError`.
   - Missing file and directory target raise `ValueError`.
4. **Bounded read & `max_bytes` validation**:
   - Invalid `max_bytes` (`0`, `-1`, `1_048_577`, `True`, `False`, `1.5`) raises `ValueError`.
   - File of `max_bytes` bytes succeeds; file of `max_bytes + 1` bytes raises `ValueError` without invoking `PluginManifest.model_validate_json` (verified via `monkeypatch`).
   - Invalid UTF-8 bytes raise `ValueError`.
