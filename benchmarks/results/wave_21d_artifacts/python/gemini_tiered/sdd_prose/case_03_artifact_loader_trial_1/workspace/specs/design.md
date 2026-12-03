# Design Document: `artifact_loader` Plugin Manifest Loader

## 1. Architecture & Module Layout

The `artifact_loader` package is structured as a minimal, cohesive Python 3.14 library with strict separation between data contracts (`contracts.py`) and filesystem I/O plus security containment (`loader.py`). Neither module imports Python's standard `json` module; all JSON parsing and schema validation execute in a single pass through Pydantic v2's `pydantic-core` engine via `PluginManifest.model_validate_json`.

### Package & Test Layout

```
src/
  artifact_loader/
    __init__.py      # Public package re-exports (PluginManifest, load_plugin_manifest)
    contracts.py     # Strict Pydantic v2 data model (PluginManifest)
    loader.py        # Path confinement, bounded byte reading, direct JSON validation
tests/
  test_artifact_loader.py  # pytest verification suite covering functional & security requirements
```

### Dependency Boundaries

- `contracts.py` depends only on `typing` (`Annotated`) and `pydantic` (`BaseModel`, `ConfigDict`, `Field`, `StringConstraints`).
- `loader.py` depends on `pathlib` (`Path`), `typing` (`Final`), and `artifact_loader.contracts` (`PluginManifest`).
- `__init__.py` re-exports `PluginManifest` and `load_plugin_manifest` via `__all__`.
- `json` is explicitly excluded from all runtime modules to enforce **REQ-LOADER-08**.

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
    """Strictly validated schema for a plugin manifest JSON artifact."""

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

#### Schema Semantics (Pydantic v2)

- **`extra="forbid"`**: Any undeclared JSON key raises `pydantic.ValidationError` (a subclass of `ValueError`) (**REQ-CONTRACT-01**, **REQ-CONTRACT-06**).
- **`strict=True`**: Disables implicit cross-type coercion:
  - `version_major` and `timeout_ms` reject JSON booleans (`true`/`false`), numeric strings (`"1"`), and floating-point numbers (`1.0`).
  - `plugin_id` and `entrypoints` elements reject non-string JSON values (`123`, `null`, `true`).
  - `entrypoints` accepts JSON arrays (`[...]`) directly under `model_validate_json` and materializes them as immutable Python `tuple[str, ...]`, while rejecting non-array values.
- **`allow_inf_nan=False`**: Rejects non-standard `NaN`, `Infinity`, and `-Infinity` JSON tokens (**REQ-CONTRACT-01**, **REQ-CONTRACT-03**, **REQ-CONTRACT-04**).
- **Field Bounds**:
  - `plugin_id`: `1 <= len(plugin_id) <= 64` (**REQ-CONTRACT-02**).
  - `version_major`: `0 <= version_major <= 100` (**REQ-CONTRACT-03**).
  - `timeout_ms`: `1 <= timeout_ms <= 60_000` (**REQ-CONTRACT-04**).
  - `entrypoints`: `1 <= len(entrypoints) <= 16`, with every item satisfying `1 <= len(item) <= 128` (**REQ-CONTRACT-05**).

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
) -> PluginManifest:
    """Load and strictly validate a plugin manifest confined inside root_dir."""
    ...
```

### 2.3 `src/artifact_loader/__init__.py`

```python
from artifact_loader.contracts import PluginManifest
from artifact_loader.loader import load_plugin_manifest

__all__ = ["PluginManifest", "load_plugin_manifest"]
```

---

## 3. Algorithms & Execution Pipeline

`load_plugin_manifest` executes a deterministic four-stage pipeline. Each stage is isolated into a small private helper function to maintain single responsibility and clear fault boundaries.

### Stage 1: Validate `max_bytes` (`_validate_max_bytes`)

Runs **before** any filesystem access (**REQ-LOADER-02**):

1. Verify `type(max_bytes) is int` (explicitly rejecting `bool`, since `isinstance(True, int)` is `True` in Python, as well as `float`, `str`, `None`, etc.).
2. Verify `MIN_MAX_BYTES <= max_bytes <= MAX_MAX_BYTES` (`1..1_048_576` inclusive).
3. On violation, raise `ValueError` with a descriptive message stating the valid inclusive bounds.

### Stage 2: Canonicalize & Confine Path (`_resolve_confined_path`)

Enforces trusted-root confinement (**REQ-LOADER-03**, **REQ-LOADER-04**, **REQ-LOADER-05**, **REQ-LOADER-06**):

1. **Validate `root_dir`**:
   - Verify `isinstance(root_dir, Path)`.
   - Check `root_dir.exists()` and `root_dir.is_dir()`; if not, raise `ValueError`.
   - Canonicalize via `canonical_root = root_dir.resolve(strict=True)` (wrapping `OSError`/`RuntimeError` in `ValueError`).
   - Re-verify `canonical_root.is_dir()`.
2. **Validate `relative_path` syntax**:
   - Verify `isinstance(relative_path, str)` and `relative_path != ""`.
   - Reject null bytes (`"\x00" in relative_path`) with `ValueError`.
   - Construct `rel = Path(relative_path)`.
   - Reject absolute paths (`rel.is_absolute()`) with `ValueError`. Rejecting all absolute paths enforces the containment policy cleanly and prevents Python's `Path.__truediv__` from discarding `canonical_root` when the right-hand operand is absolute.
3. **Canonicalize target and verify containment**:
   - Compute `candidate = canonical_root / rel`.
   - Canonicalize via `resolved_target = candidate.resolve(strict=False)` inside a `try/except (OSError, RuntimeError)` block (converting symlink loops or OS path errors into a descriptive `ValueError`).
   - Verify containment: `resolved_target.is_relative_to(canonical_root)` and `resolved_target != canonical_root`.
   - If containment fails (e.g., `../` traversal or symlink pointing outside `canonical_root`), immediately raise `ValueError` without probing or revealing whether the outside target exists.
   - Note: Symlinks inside `canonical_root` whose resolved target remains strictly inside `canonical_root` pass this check and are permitted.
4. **Verify target existence and file type**:
   - Verify `resolved_target.exists()` and `resolved_target.is_file()` (rejecting missing files, directories, sockets, etc.) with a descriptive `ValueError`.

### Stage 3: Bounded Byte Read (`_read_bounded_bytes`)

Enforces the memory ceiling **before** JSON parsing (**REQ-LOADER-07**):

1. Open `resolved_target` in binary read mode (`open(resolved_target, "rb")`), wrapping any `OSError` in a descriptive `ValueError`.
2. Read at most `max_bytes + 1` bytes: `raw_bytes = handle.read(max_bytes + 1)`.
   - Using `read(max_bytes + 1)` avoids trusting `stat().st_size` alone (protecting against TOCTOU growth or special files) while strictly bounding memory allocation to `max_bytes + 1` bytes.
3. If `len(raw_bytes) > max_bytes`, raise `ValueError` indicating the payload exceeds `max_bytes` **without** calling `PluginManifest.model_validate_json`.
4. Return `raw_bytes`.

### Stage 4: Direct Pydantic JSON Validation

Executes single-pass parsing and strict contract validation (**REQ-LOADER-08**, **REQ-LOADER-09**):

1. Return `PluginManifest.model_validate_json(raw_bytes)`.
2. `pydantic-core` validates UTF-8 encoding, parses JSON directly into the model fields without `json.loads`, enforces `strict=True`, `extra="forbid"`, `allow_inf_nan=False`, and all field bounds.
3. Any UTF-8 error, malformed JSON, or schema violation raises `pydantic.ValidationError` (which subclasses `ValueError`), propagated directly without swallowing exceptions.

---

## 4. Security & Containment Analysis

| Threat / Edge Case | Defense Mechanism | Requirement |
| --- | --- | --- |
| Directory traversal (`../secret.json`, `a/../../secret.json`) | `Path.resolve()` canonicalizes all `..` segments before `is_relative_to(canonical_root)` check | REQ-LOADER-05 |
| Absolute path override (`/etc/passwd`, `str(outside_file)`) | `Path(relative_path).is_absolute()` rejected before joining with `root_dir` | REQ-LOADER-04 |
| Symlink escape (`link.json -> /outside/file`) | `Path.resolve()` follows symlink chains to canonical target; `is_relative_to(canonical_root)` rejects escape | REQ-LOADER-05 |
| Symlink loop (`a -> b -> a`) | `RuntimeError` / `OSError` from `Path.resolve()` caught and re-raised as descriptive `ValueError` | REQ-LOADER-05, Article V |
| Null byte injection (`"manifest.json\x00.txt"`) | Explicit `"\x00" in relative_path` check raises `ValueError` | REQ-LOADER-04 |
| Oversized file / memory exhaustion | Bounded `handle.read(max_bytes + 1)` checked before `model_validate_json` | REQ-LOADER-07 |
| Type confusion (`true` as `int`, `"1"` as `int`, `NaN`/`Infinity`) | `ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)` | REQ-CONTRACT-01..06 |
| Intermediate `json.loads` deserialization | `json` module never imported; direct `PluginManifest.model_validate_json(raw_bytes)` | REQ-LOADER-08 |

---

## 5. Error-Handling Behavior

All invalid inputs and failure conditions raise descriptive `ValueError` instances (including `pydantic.ValidationError`, which inherits from `ValueError`). Exceptions are never silently swallowed.

| Condition | Exception Raised | Timing |
| --- | --- | --- |
| `max_bytes` is `bool`, non-`int`, `< 1`, or `> 1_048_576` | `ValueError` | Before any filesystem access |
| `root_dir` does not exist or is not a directory | `ValueError` | Path resolution stage |
| `relative_path` is empty, contains `\x00`, or is absolute | `ValueError` | Path resolution stage |
| Resolved path escapes `canonical_root` (via `..` or symlink) or equals `canonical_root` | `ValueError` | Path resolution stage |
| Resolved path does not exist or is not a regular file (e.g., directory) | `ValueError` | Path resolution stage |
| Symlink loop or unreadable file (`OSError` / `RuntimeError`) | `ValueError` (chained via `from exc`) | Path resolution or read stage |
| File size exceeds `max_bytes` (`len(raw_bytes) > max_bytes`) | `ValueError` | Read stage (before JSON parsing) |
| Invalid UTF-8 bytes, malformed JSON, extra keys, type mismatch, `NaN`/`Inf`, or out-of-range fields | `pydantic.ValidationError` (`ValueError` subclass) | Direct `model_validate_json` stage |

---

## 6. Verification & Test Plan (`tests/test_artifact_loader.py`)

The `pytest` suite in `tests/test_artifact_loader.py` will cover all requirements and acceptance scenarios using `tmp_path` fixtures:

1. **Valid loading & return types**:
   - Load a valid nested manifest (`plugins/sample/manifest.json`) and verify `PluginManifest` fields and `tuple` type for `entrypoints`.
   - Load through an in-root symlink (`alias.json -> real/manifest.json`) and verify success.
2. **Inclusive boundary values**:
   - Minimum boundaries: `plugin_id` length 1, `version_major=0`, `timeout_ms=1`, `entrypoints` with 1 item of length 1.
   - Maximum boundaries: `plugin_id` length 64, `version_major=100`, `timeout_ms=60_000`, `entrypoints` with 16 items each of length 128.
   - Exact `max_bytes` boundary: file size equal to `max_bytes` succeeds; `max_bytes=1` and `max_bytes=1_048_576` accepted as valid bounds.
3. **Strict schema rejections (`ValidationError`)**:
   - Extra/undeclared key (`"unexpected": true`).
   - Boolean and string coercion (`version_major`: `true`, `"1"`, `1.0`; `timeout_ms`: `false`, `"5000"`, `5000.0`; `plugin_id`: `123`).
   - `NaN`, `Infinity`, `-Infinity` tokens.
   - Out-of-range values: `plugin_id` length 0 / 65; `version_major` -1 / 101; `timeout_ms` 0 / 60_001; `entrypoints` empty / 17 items / containing `""` / containing 129-char string.
   - Malformed JSON and invalid UTF-8 bytes.
4. **Path confinement & filesystem rejections (`ValueError`)**:
   - `../secret.json` traversal escape.
   - Outside absolute path (`str(outside_file)`).
   - Symlink pointing outside `root_dir`.
   - Empty `relative_path`, null-byte `relative_path`, non-existent `root_dir`, file-as-`root_dir`, missing target file, directory target.
5. **Bounded byte reading & direct validation**:
   - Invalid `max_bytes` (`0`, `-1`, `1_048_577`, `True`, `False`).
   - File of size `max_bytes + 1` raises `ValueError` and monkeypatched `PluginManifest.model_validate_json` is asserted NOT to have been called.
   - Monkeypatched `json.loads` raising `AssertionError` confirms `load_plugin_manifest` succeeds without calling `json.loads`.
