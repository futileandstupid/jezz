# Design Document: `interval_ledger` Billing Span Coalescer Repair

## 1. Architecture Overview

The `interval_ledger` package (targeting Python 3.14) is structured into two cohesive runtime modules and one regression test module:

```text
src/interval_ledger/
├── __init__.py      # Package public exports (BillingSpan, merge_billing_spans)
├── contracts.py     # Immutable, strictly validated domain model (BillingSpan)
└── coalescer.py     # Pure, deterministic O(N log N) interval coalescing algorithm
tests/
└── test_interval_ledger.py  # Unit and regression tests covering REQ-01..REQ-13
```

### Design Principles
- **Single Responsibility (Article VI):** `contracts.py` owns data modeling and boundary validation; `coalescer.py` owns pure interval normalization and coalescing logic with no side effects.
- **Immutability & Non-Mutation:** `BillingSpan` is frozen (`frozen=True`), and `merge_billing_spans` accepts and returns `tuple[BillingSpan, ...]`, ensuring neither the input container nor input records are mutated.
- **Exact Integer Arithmetic (Article III):** All monetary amounts (`charge_cents`) and timestamps (`start_sec`, `end_sec`) are strictly Python `int` values. No floating-point operations are used anywhere.
- **Defense-in-Depth Validation (Articles IV & V):** `BillingSpan` enforces schema constraints at construction time, and `merge_billing_spans` performs defensive bound checks before coalescing so even spans created via `model_construct()` cannot corrupt output.

---

## 2. Module Specifications & Public API

### 2.1 `src/interval_ledger/contracts.py`

Defines the immutable `BillingSpan` Pydantic v2 model.

```python
from pydantic import BaseModel, ConfigDict, Field, model_validator


class BillingSpan(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    start_sec: int = Field(ge=0)
    end_sec: int = Field(ge=0)
    charge_cents: int

    @model_validator(mode="after")
    def _validate_interval_bounds(self) -> "BillingSpan":
        if self.end_sec < self.start_sec:
            raise ValueError(
                f"end_sec ({self.end_sec}) must be greater than or equal to start_sec ({self.start_sec})"
            )
        return self
```

#### Contract Semantics
- **Half-open interval `[start_sec, end_sec)`:**
  - `start_sec >= 0` and `end_sec >= 0` (REQ-01, REQ-03).
  - `end_sec >= start_sec` (REQ-02). Equal bounds (`end_sec == start_sec`) represent a valid zero-duration empty span at the model layer and are filtered during coalescing (REQ-06).
  - `charge_cents: int` accepts negative (credit), zero (zero-rated), and positive (debit) integer cent values (REQ-01).
- **Strict Schema (`extra="forbid"`):** Any unknown field passed to `BillingSpan(...)`, `BillingSpan.model_validate(...)`, or `BillingSpan.model_validate_json(...)` raises `pydantic.ValidationError` (a subclass of `ValueError`) (REQ-04).
- **Immutability (`frozen=True`):** Attribute mutation raises `ValidationError`, guaranteeing safe sharing and hashability (REQ-13).

---

### 2.2 `src/interval_ledger/coalescer.py`

Defines the pure coalescing function `merge_billing_spans`.

```python
from interval_ledger.contracts import BillingSpan


def merge_billing_spans(spans: tuple[BillingSpan, ...]) -> tuple[BillingSpan, ...]:
    ...
```

### 2.3 `src/interval_ledger/__init__.py`

Re-exports the public symbols for package-level ergonomics while preserving canonical module import paths:

```python
from interval_ledger.coalescer import merge_billing_spans
from interval_ledger.contracts import BillingSpan

__all__ = ["BillingSpan", "merge_billing_spans"]
```

---

## 3. Coalescing Algorithm Design

`merge_billing_spans(spans: tuple[BillingSpan, ...]) -> tuple[BillingSpan, ...]` executes a bounded, four-phase sweep-line algorithm:

### Phase 1: Defensive Validation & Empty-Span Filtering
Iterate once over `spans`:
1. If `span.start_sec < 0` or `span.end_sec < 0`, raise `ValueError` with a descriptive message (defensive guard for bypassed validation, REQ-03).
2. If `span.end_sec < span.start_sec`, raise `ValueError(f"end_sec ({span.end_sec}) must be greater than or equal to start_sec ({span.start_sec})")` (REQ-02).
3. If `span.end_sec == span.start_sec`, skip the span (REQ-06).
4. Otherwise (`span.end_sec > span.start_sec`), append `span` to `non_empty: list[BillingSpan]`.

### Phase 2: Empty Short-Circuit
If `not non_empty`, return `()` immediately (satisfies REQ-05 for empty input and REQ-06 when all input spans are zero-duration).

### Phase 3: Deterministic Normalization Sort
Sort `non_empty` into a new list using Python's Timsort:
```python
ordered = sorted(non_empty, key=lambda span: (span.start_sec, span.end_sec))
```
This guarantees that for all `i < j`, `ordered[i].start_sec <= ordered[j].start_sec`, and ties are broken deterministically by `end_sec` (REQ-07).

### Phase 4: Single-Pass Sweep-Line Merge
Maintain accumulator state for the active merged interval using primitive `int` variables (avoiding unnecessary intermediate `BillingSpan` allocations):
```python
merged: list[BillingSpan] = []
cur_start = ordered[0].start_sec
cur_end = ordered[0].end_sec
cur_charge = ordered[0].charge_cents

for span in ordered[1:]:
    if span.start_sec <= cur_end:
        cur_end = max(cur_end, span.end_sec)
        cur_charge += span.charge_cents
    else:
        merged.append(
            BillingSpan(
                start_sec=cur_start,
                end_sec=cur_end,
                charge_cents=cur_charge,
            )
        )
        cur_start = span.start_sec
        cur_end = span.end_sec
        cur_charge = span.charge_cents

merged.append(
    BillingSpan(
        start_sec=cur_start,
        end_sec=cur_end,
        charge_cents=cur_charge,
    )
)
return tuple(merged)
```

### Case Coverage Proof
Because `ordered` is sorted by `(start_sec, end_sec)` and every element satisfies `start_sec < end_sec`:
- **Overlapping (`span.start_sec < cur_end`, REQ-08):** Matches `span.start_sec <= cur_end`. Extends `cur_end = max(cur_end, span.end_sec)` and sums `cur_charge += span.charge_cents`.
- **Adjacent (`span.start_sec == cur_end`, REQ-09):** Matches `span.start_sec <= cur_end`. Extends `cur_end` to `span.end_sec` (since `span.end_sec > span.start_sec == cur_end`) and sums `cur_charge += span.charge_cents`.
- **Nested (`cur_start <= span.start_sec` and `span.end_sec <= cur_end`, REQ-10):** Matches `span.start_sec <= cur_end`. `max(cur_end, span.end_sec)` preserves `cur_end` without truncation, and `cur_charge += span.charge_cents` accumulates the nested charge.
- **Disjoint (`span.start_sec > cur_end`, REQ-11):** Emits the completed active `BillingSpan` and starts a new active interval at `(span.start_sec, span.end_sec, span.charge_cents)`.
- **Exact Charge Conservation (REQ-12):** Every non-empty span's `charge_cents` is added exactly once using exact Python `int` addition; empty spans are excluded in Phase 1. Thus `sum(s.charge_cents for s in output) == sum(s.charge_cents for s in input if s.end_sec > s.start_sec)` holds identically, including for arbitrarily large integers.

### Complexity Analysis (REQ-13)
- **Time Complexity:** `O(N)` validation/filtering + `O(N log N)` sort + `O(N)` sweep = **`O(N log N)`** bounded execution with no recursion or unbounded loops.
- **Space Complexity:** **`O(N)`** for `non_empty`, `ordered`, and `merged`.

---

## 4. Error-Handling Behavior

| Condition | Detection Layer | Exception Raised | Notes |
| --- | --- | --- | --- |
| `start_sec < 0` or `end_sec < 0` | `BillingSpan` (`Field(ge=0)`) & `merge_billing_spans` | `ValidationError` / `ValueError` | `ValidationError` inherits from `ValueError` (REQ-03) |
| `end_sec < start_sec` | `BillingSpan._validate_interval_bounds` & `merge_billing_spans` | `ValidationError` / `ValueError` | Descriptive message naming both bounds (REQ-02) |
| Unexpected/unknown fields | `BillingSpan` (`ConfigDict(extra="forbid")`) | `ValidationError` (`ValueError`) | Rejects extra dict/JSON/kwarg fields (REQ-04) |
| Mutation of `BillingSpan` fields | `BillingSpan` (`ConfigDict(frozen=True)`) | `ValidationError` | Preserves immutability (REQ-13) |
| Non-integer/malformed types | `BillingSpan` Pydantic validation | `ValidationError` (`ValueError`) | Fails fast without swallowing errors |

---

## 5. Verification Strategy (`tests/test_interval_ledger.py`)

Unit and regression tests using `pytest` will verify all requirements and acceptance scenarios:

1. **Contract Validation (`REQ-01`..`REQ-04`):**
   - Valid positive, zero, and negative `charge_cents`.
   - Zero-duration span (`start_sec == end_sec`) accepted by `BillingSpan`.
   - Rejection of negative `start_sec` and negative `end_sec`.
   - Rejection of reversed bounds (`end_sec < start_sec`) with descriptive `ValueError`.
   - Rejection of unexpected extra fields via kwargs and `model_validate_json`.
   - Immutability enforcement (`frozen=True`).
2. **Coalescer Behavior (`REQ-05`..`REQ-13`):**
   - Empty tuple `()` returns `()`.
   - Empty spans (`end_sec == start_sec`) ignored when mixed with non-empty spans; all-empty input returns `()`.
   - Adjacent spans (`cur.start_sec == prev.end_sec`) coalesce into a single span.
   - Overlapping spans (`cur.start_sec < prev.end_sec`) coalesce with `max(prev.end_sec, cur.end_sec)`.
   - Nested spans (`cur.end_sec <= prev.end_sec`) preserve outer `end_sec` and accumulate charges.
   - Duplicate identical intervals coalesce into one span with summed charges.
   - Disjoint spans remain separate and ordered.
   - Unsorted mixed scenario (overlapping, adjacent, nested, disjoint, credits) matches expected canonical output and exact total charge (`310`).
   - Large integer cent conservation (e.g., `10**18 + 1` and `10**18 + 2`) verifying exact `int` arithmetic without `float` precision loss.
   - Defensive `ValueError` when `merge_billing_spans` receives a reversed span constructed via `BillingSpan.model_construct(start_sec=100, end_sec=50, charge_cents=250)`.
   - Input tuple and `BillingSpan` instances remain unmodified.
