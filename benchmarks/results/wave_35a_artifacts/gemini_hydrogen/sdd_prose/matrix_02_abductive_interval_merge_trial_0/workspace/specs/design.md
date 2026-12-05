# design.md
# Architecture & Design: interval_ledger

## 1. Overview & Architectural Goals
The `interval_ledger` package provides a validated `BillingSpan` data contract and a deterministic `merge_billing_spans` coalescing function. The design enforces:
- **Boundary validation** via Pydantic v2 (`pydantic.BaseModel`) with strict extra-field rejection and interval invariant checks.
- **Deterministic canonicalization** by filtering empty spans, sorting by `(start_sec, end_sec)`, and performing a single linear-pass merge.
- **Exact integer arithmetic** for `charge_cents` (no `float` operations), strictly conserving total cents across all non-empty input spans.
- **Python 3.14** type annotations throughout.

---

## 2. Module Architecture

```text
src/interval_ledger/
├── contracts.py      # BillingSpan Pydantic model & boundary validation
└── coalescer.py      # merge_billing_spans deterministic coalescing logic
tests/
└── test_interval_ledger.py  # pytest suite covering contracts & coalescer
```

### Dependency Direction
- `coalescer.py` depends on `contracts.py` (`BillingSpan`).
- `contracts.py` has no internal package dependencies (depends only on `pydantic`).
- `tests/test_interval_ledger.py` depends on both `interval_ledger.contracts` and `interval_ledger.coalescer`.

---

## 3. Detailed Module & Type Specifications

### 3.1 `src/interval_ledger/contracts.py`

```python
from pydantic import BaseModel, ConfigDict, Field, model_validator


class BillingSpan(BaseModel):
    """Validated billing time span with exact integer cent charge."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    start_sec: int = Field(ge=0)
    end_sec: int = Field(ge=0)
    charge_cents: int

    @model_validator(mode="after")
    def _validate_interval_order(self) -> "BillingSpan":
        if self.end_sec < self.start_sec:
            raise ValueError(
                f"Invalid billing span: end_sec ({self.end_sec}) must be >= start_sec ({self.start_sec})"
            )
        return self
```

#### Design Rationale
- **`ConfigDict(extra="forbid", frozen=True)`**:
  - `extra="forbid"` satisfies **REQ-3** by rejecting any unexpected fields with `ValidationError`.
  - `frozen=True` makes `BillingSpan` an immutable value object safe for tuple storage and equality comparisons.
- **`Field(ge=0)` on `start_sec` and `end_sec`**:
  - Satisfies **REQ-1** by raising `ValidationError` (a subclass of `ValueError`) whenever `start_sec < 0` or `end_sec < 0`.
- **`@model_validator(mode="after")`**:
  - Satisfies **REQ-2** by raising `ValueError` (wrapped by Pydantic into `ValidationError`) when `end_sec < start_sec`, with a descriptive error message.
- **`charge_cents: int`**:
  - Stored as an exact Python `int` (no `float` conversion or rounding).

---

### 3.2 `src/interval_ledger/coalescer.py`

```python
from interval_ledger.contracts import BillingSpan


def merge_billing_spans(spans: tuple[BillingSpan, ...]) -> tuple[BillingSpan, ...]:
    """Sort and coalesce overlapping, adjacent, and nested non-empty billing spans."""
    non_empty = [span for span in spans if span.end_sec > span.start_sec]
    if not non_empty:
        return ()

    ordered = sorted(non_empty, key=lambda span: (span.start_sec, span.end_sec))
    merged: list[BillingSpan] = [ordered[0]]

    for cur in ordered[1:]:
        prev = merged[-1]
        if cur.start_sec <= prev.end_sec:
            merged[-1] = BillingSpan(
                start_sec=prev.start_sec,
                end_sec=max(prev.end_sec, cur.end_sec),
                charge_cents=prev.charge_cents + cur.charge_cents,
            )
        else:
            merged.append(cur)

    return tuple(merged)
```

#### Algorithm Walkthrough
1. **Empty & Zero-Duration Filtering (REQ-4, REQ-5)**:
   - Filters `spans` to retain only spans where `span.end_sec > span.start_sec` (all valid spans already satisfy `end_sec >= start_sec`, so `end_sec == start_sec` intervals are excluded).
   - If `non_empty` is empty (either `spans == ()` or all spans had `end_sec == start_sec`), immediately returns `()`.
2. **Normalization / Sorting (REQ-6)**:
   - Sorts `non_empty` in ascending order by `(span.start_sec, span.end_sec)`.
   - Time complexity: $O(N \log N)$.
3. **Linear-Pass Coalescing (REQ-7, REQ-8, REQ-9)**:
   - Initializes `merged` with `ordered[0]`.
   - For each subsequent `cur` in `ordered[1:]`, compares `cur.start_sec` against `prev.end_sec` (`merged[-1].end_sec`):
     - **Overlap, adjacent, or nested (`cur.start_sec <= prev.end_sec`)**:
       - Replaces `merged[-1]` with a new `BillingSpan` having `start_sec=prev.start_sec`, `end_sec=max(prev.end_sec, cur.end_sec)` (preventing shrinkage on nested intervals), and `charge_cents=prev.charge_cents + cur.charge_cents` (exact integer addition).
     - **Disjoint (`cur.start_sec > prev.end_sec`)**:
       - Appends `cur` to `merged` unchanged.
   - Returns `tuple(merged)`.
4. **Complexity & Invariants**:
   - **Time**: $O(N \log N)$ dominated by sorting; merge pass is $O(N)$.
   - **Space**: $O(N)$ for filtered, sorted, and merged sequences.
   - **Bounded execution**: Single finite iteration over `ordered[1:]` with no recursion or unbounded loops.
   - **Cent conservation**: Every non-empty span contributes its `charge_cents` exactly once via integer addition, so `sum(s.charge_cents for s in result) == sum(s.charge_cents for s in spans if s.end_sec > s.start_sec)`.

---

## 4. Error Handling & Edge Cases

| Condition | Trigger | Behavior / Exception |
| :--- | :--- | :--- |
| Negative `start_sec` or `end_sec` | `BillingSpan(start_sec=-1, ...)` | Raises `pydantic.ValidationError` (`ValueError` subclass) from `Field(ge=0)` |
| Reversed interval (`end_sec < start_sec`) | `BillingSpan(start_sec=20, end_sec=10, ...)` | Raises `pydantic.ValidationError` (`ValueError` subclass) with descriptive message |
| Unexpected extra field | `BillingSpan(..., extra_field=1)` | Raises `pydantic.ValidationError` due to `ConfigDict(extra="forbid")` |
| Empty input tuple | `merge_billing_spans(())` | Returns `()` |
| Only empty spans (`end_sec == start_sec`) | `merge_billing_spans((BillingSpan(0, 0, 0), ...))` | Returns `()` |
| Nested span (`cur.end_sec < prev.end_sec`) | `(0, 50)` followed by `(10, 30)` | `max(prev.end_sec, cur.end_sec)` preserves `50` |
| Adjacent spans (`cur.start_sec == prev.end_sec`) | `(0, 10)` followed by `(10, 25)` | Merged into `(0, 25)` with summed `charge_cents` |

---

## 5. Verification Strategy (`tests/test_interval_ledger.py`)

The `pytest` suite will verify:
1. **Contract Validation (`BillingSpan`)**:
   - Valid spans including zero-length (`start_sec == end_sec`) and zero-timestamp (`start_sec == 0`).
   - Rejection of `start_sec < 0` and `end_sec < 0` (`ValidationError`).
   - Rejection of reversed intervals `end_sec < start_sec` (`ValidationError`, also verified as `isinstance(exc, ValueError)`).
   - Rejection of unexpected extra fields (`ValidationError`).
2. **Coalescer Behavior (`merge_billing_spans`)**:
   - Empty tuple `()` returns `()`.
   - All-empty intervals return `()`.
   - Empty intervals mixed with non-empty intervals are omitted.
   - Adjacent intervals (`cur.start_sec == prev.end_sec`) merge and sum `charge_cents`.
   - Overlapping intervals merge and sum `charge_cents`.
   - Nested intervals preserve `max(prev.end_sec, cur.end_sec)` without shrinking.
   - Disjoint intervals remain separate and ordered.
   - Unsorted mixed intervals (overlapping, adjacent, nested, disjoint) produce canonical output and conserve exact integer `sum(charge_cents)`.