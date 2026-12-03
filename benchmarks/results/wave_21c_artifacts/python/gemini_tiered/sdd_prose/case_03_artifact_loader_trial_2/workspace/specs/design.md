# Architecture & Technical Design: `artifact_loader`

## 1. Architectural Overview

`artifact_loader` is a Python 3.14 package for securely loading and validating plugin manifest JSON files. The design separates **schema contracts** from **filesystem I/O and containment enforcement** across two cohesive modules:

- `src/artifact_loader/contracts.py`: Pure Pydantic v2 data contract (`PluginManifest`) with strict type validation, forbidden extra fields, and disabled non-finite floats.
- `src/artifact_loader/loader.py`: Root-confined path resolution, bounded byte reading, and direct single-pass JSON validation (`load_plugin_manifest`).
- `src/artifact_loader/__init__.py`: Package public re-exports (`PluginManifest`, `load_plugin_manifest`).
- `tests/test_artifact_loader.py`: Comprehensive `pytest` test suite covering schema constraints, path containment, symlink resolution, bounded I/O, and direct `model_validate_json` invocation.

### Data Flow

```text
load_plugin_manifest(root_dir, relative_path, *, max_bytes=65_536)
  │
  ├─► 1. Validate `max_bytes` (strict int, not bool, 1..1_048_576)
  ├─► 2. Canonicalize & validate `root_dir` (exists, is directory)
  ├─► 3. Validate `relative_path` (non-empty str, no NUL bytes)
  ├─► 4. Resolve candidate path & enforce `is_relative_to(canonical_root)`
  ├─► 5. Verify target exists & is a regular file (`S_ISREG`)
  ├─► 6. Read at most `max_bytes + 1` bytes; reject if `len(data) > max_bytes`
  └─► 7. `PluginManifest.model_validate_json(data)` (no `json.loads`)
```

---

## 2. Package Layout & Exact Public Contracts

### 2.1 `src/artifact_loader/contracts.py`

Defines the immutable-shape strict schema for plugin manifests. No filesystem or I/O logic resides here.

```python
from typing import Annotated
from pydantic import BaseModel, ConfigDict, Field, StringConstraints


class PluginManifest(BaseModel):
    model_config = ConfigDict(
        strict=True,
        extra="forbid",
        allow_inf_nan=False,
    )

    plugin_id: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    version_major: Annotated[int, Field(ge=0, le=100)]
    timeout_ms: Annotated[int, Field(ge=1, le=60_000)]
    entrypoints: Annotated[
        tuple[Annotated[str, StringConstraints(min_length=1, max_length=128)], ...],
        Field(min_length=1, max_length=16),
    ]
```

#### Contract Invariants
- `strict=True`: Disables implicit coercions (e.g., `bool` or `str` to `int`, `float` to `int`).
- `extra="forbid"`: Rejects any unknown JSON keys with `pydantic.ValidationError`.
- `allow_inf_nan=False`: Rejects `NaN`, `Infinity`, and `-Infinity` both in JSON input and direct Python validation.
- `entrypoints`: Typed as `tuple[str, ...]`; Pydantic v2's `model_validate_json` natively parses JSON arrays into `tuple` under `strict=True` while enforcing `1 <= len(entrypoints) <= 16` and `1 <= len(item) <= 128` for each element.

### 2.2 `src/artifact_loader/loader.py`

Defines bounded, root-confined manifest loading.

```python
from pathlib import Path
from typing import Final
from artifact_loader.contracts import PluginManifest

DEFAULT_MAX_BYTES: Final[int] = 65_536
MIN_MAX_BYTES: Final[int] = 1
MAX_ALLOWED_BYTES: Final[int] = 1_048_576


def load_plugin_manifest(
    root_dir: Path,
    relative_path: str,
    *,
    max_bytes: int = 65_536,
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

## 3. Detailed Algorithms

To keep control flow clean and modular (Article VI), `loader.py` decomposes `load_plugin_manifest` into four small, single-purpose private helpers:

### 3.1 `_validate_max_bytes(max_bytes: int) -> int`
1. Reject `bool` and non-`int` values explicitly: `if isinstance(max_bytes, bool) or not isinstance(max_bytes, int): raise ValueError(...)`. (In Python, `isinstance(True, int)` is `True`, so the `bool` check must precede or pair with the `int` check.)
2. Enforce inclusive bounds: `if not (MIN_MAX_BYTES <= max_bytes <= MAX_ALLOWED_BYTES): raise ValueError(...)`.
3. Return `max_bytes`.

### 3.2 `_resolve_root_dir(root_dir: Path) -> Path`
1. Validate `isinstance(root_dir, Path)`; otherwise raise `ValueError("root_dir must be a Path")`.
2. Canonicalize with `canonical_root = root_dir.resolve(strict=True)` inside a `try/except (OSError, RuntimeError)` block, converting any OS error (missing path, broken symlink, symlink loop) into a descriptive `ValueError`.
3. Verify `canonical_root.is_dir()`; if not, raise `ValueError(f"root_dir is not a directory: {root_dir}")`.
4. Return `canonical_root`.

### 3.3 `_resolve_confined_file(canonical_root: Path, relative_path: str) -> Path`
1. Validate `relative_path`:
   - Must be `str` and non-empty (`if not isinstance(relative_path, str) or not relative_path: raise ValueError(...)`).
   - Must not contain NUL bytes (`if "\x00" in relative_path: raise ValueError(...)`).
2. Construct candidate path: `candidate = canonical_root / Path(relative_path)`.
   - Note: In `pathlib`, if `relative_path` is absolute, `canonical_root / Path(relative_path)` evaluates to `Path(relative_path)`, which is then checked against `canonical_root` below.
3. Canonicalize without revealing outside file existence first:
   - Call `resolved = candidate.resolve(strict=False)` inside `try/except (OSError, RuntimeError)` (catching symlink loops or invalid path errors and raising `ValueError`).
   - Enforce containment: `if not resolved.is_relative_to(canonical_root): raise ValueError(f"Manifest path escapes root_dir: {relative_path!r}")`.
   - This single canonical containment check blocks:
     - `../` traversal escapes,
     - absolute paths outside `root_dir`, and
     - single or chained symlinks resolving outside `root_dir`,
     while permitting internal symlinks whose final canonical target lies within `canonical_root`.
4. Enforce existence and regular-file status:
   - Re-resolve strictly (`canonical_target = candidate.resolve(strict=True)`) inside `try/except (OSError, RuntimeError)` to ensure all intermediate symlinks and the target exist, then re-verify `canonical_target.is_relative_to(canonical_root)`.
   - Verify `canonical_target.is_file()` (rejecting directories, sockets, devices, etc.); if false, raise `ValueError(f"Manifest target is not a regular file: {relative_path!r}")`.
5. Return `canonical_target`.

### 3.4 `_read_bounded_bytes(file_path: Path, max_bytes: int) -> bytes`
1. Open `file_path` in binary read mode (`with file_path.open("rb") as fh:`), catching `OSError` and raising a descriptive `ValueError`.
2. Re-check the opened file descriptor with `stat.S_ISREG(os.fstat(fh.fileno()).st_mode)` to prevent TOCTOU swaps to directories or blocking special files (e.g., FIFOs); raise `ValueError` if not a regular file.
3. Read at most `max_bytes + 1` bytes from the stream (`payload = fh.read(max_bytes + 1)`).
   - Because `BufferedReader.read(n)` reads at most `n` bytes, memory usage is strictly bounded to `O(max_bytes)` regardless of actual file size (e.g., multi-gigabyte files).
4. Check ceiling before parsing:
   - `if len(payload) > max_bytes: raise ValueError(f"Manifest exceeds max_bytes limit of {max_bytes} bytes")`.
5. Return `payload`.

### 3.5 Direct Validation in `load_plugin_manifest`
1. Execute helpers in order:
   ```python
   bounded_max = _validate_max_bytes(max_bytes)
   canonical_root = _resolve_root_dir(root_dir)
   target_file = _resolve_confined_file(canonical_root, relative_path)
   raw_bytes = _read_bounded_bytes(target_file, bounded_max)
   return PluginManifest.model_validate_json(raw_bytes)
   ```
2. `json` is never imported and `json.loads` is never called.
3. `PluginManifest.model_validate_json(raw_bytes)` validates UTF-8/JSON syntax and all Pydantic schema constraints in a single pass.

---

## 4. Error Handling & Exception Contract

No exceptions are swallowed (Article V). All failure modes raise either `ValueError` or `pydantic.ValidationError` (which is a subclass of `ValueError`):

| Failure Condition | Raised Exception | Requirement |
| --- | --- | --- |
| `max_bytes` is `bool`, non-`int`, `< 1`, or `> 1_048_576` | `ValueError` | REQ-008 |
| `root_dir` missing, not a `Path`, or not a directory | `ValueError` | REQ-009 |
| `relative_path` empty, contains `\x00`, traverses via `../`, or is outside absolute path | `ValueError` | REQ-010 |
| Symlink (or symlink chain) resolves outside `canonical_root`, or symlink loop | `ValueError` | REQ-011 |
| Target path does not exist or is not a regular file (e.g., directory) | `ValueError` | REQ-012 |
| File content exceeds `max_bytes` (`len(payload) > max_bytes`) | `ValueError` | REQ-013 |
| Malformed JSON, extra keys, strict type mismatch (`bool`/`str` for `int`), `NaN`/`Infinity`, or field bound violation | `pydantic.ValidationError` | REQ-001..007, REQ-015 |

---

## 5. Security & Reliability Properties

- **Path Containment (Article IV)**: Both `root_dir` and the target path are canonicalized via `Path.resolve()` and checked using `Path.is_relative_to(canonical_root)`. String prefix checks (`startswith`) are avoided because they are vulnerable to sibling directory prefix collisions (e.g., `<HOST_PATH>` vs `<HOST_PATH>`).
- **No Outside Existence Oracle**: Checking `resolve(strict=False).is_relative_to(canonical_root)` before checking existence ensures outside paths fail uniformly with a containment error.
- **Bounded Memory (Article V)**: Reading `max_bytes + 1` bytes directly from the binary stream guarantees an upper bound on heap allocation before any JSON parser runs, and avoids relying solely on `st_size` (which can be inaccurate or race with concurrent writers).
- **Single-Pass Strict Parsing**: Delegating raw bytes directly to Pydantic v2's Rust-backed `model_validate_json` eliminates double-parsing overhead and enforces `strict=True`, `extra="forbid"`, and `allow_inf_nan=False` consistently.

---

## 6. Verification & Test Strategy (`tests/test_artifact_loader.py`)

Unit tests using `pytest` and `tmp_path` will cover every requirement and acceptance scenario:

1. **Happy Path**: Loading a valid manifest from a nested subdirectory and verifying all fields and `tuple` type of `entrypoints`.
2. **Strict Schema Enforcement (REQ-001..007)**:
   - Reject extra/unknown keys.
   - Reject `bool` (`true`/`false`), `float`, and numeric `str` for `version_major` and `timeout_ms`.
   - Reject `NaN`, `Infinity`, `-Infinity` via `model_validate_json` and direct model validation.
   - Boundary tests for `plugin_id` (`0`, `1`, `64`, `65`), `version_major` (`-1`, `0`, `100`, `101`), `timeout_ms` (`0`, `1`, `60_000`, `60_001`), `entrypoints` count (`0`, `1`, `16`, `17`), and entry length (`0`, `1`, `128`, `129`).
3. **Path Containment & Symlinks (REQ-009..012)**:
   - Missing `root_dir` and file-as-`root_dir`.
   - Empty `relative_path` and NUL-byte `relative_path`.
   - `../` traversal escape to a valid JSON file outside `root_dir`.
   - Absolute path pointing outside `root_dir`.
   - Symlink inside `root_dir` pointing outside `root_dir` (rejected).
   - Internal symlink inside `root_dir` pointing to a valid manifest inside `root_dir` (allowed).
   - Missing target file and directory target inside `root_dir` (rejected).
4. **Bounded Read & Direct Validation (REQ-008, REQ-013..015)**:
   - `max_bytes` validation for `0`, `-1`, `1_048_577`, `True`, `False`, `10.5`.
   - File of exact size `max_bytes` succeeds; file of size `max_bytes + 1` raises `ValueError` before `PluginManifest.model_validate_json` is called (verified with `monkeypatch`/spy).
   - Verify `json.loads` is never called (e.g., monkeypatching `json.loads` to raise `AssertionError`).
   - Verify malformed JSON raises `pydantic.ValidationError`.
