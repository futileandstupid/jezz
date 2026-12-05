# Specification: `interval_ledger` Billing Span Coalescer Repair

## 1. Overview

Repair the `interval_ledger` Python 3.14 package (`src/interval_ledger/contracts.py`, `src/interval_ledger/coalescer.py`, and `tests/test_interval_ledger.py`) so that billing time intervals represented by `BillingSpan` are strictly validated and accurately coalesced by `merge_billing_spans`.

The legacy implementation in `src/interval_ledger/coalescer.py` fails to sort unsorted inputs, fails to ignore empty intervals (`end_sec == start_sec`), fails to reject reversed intervals (`end_sec < start_sec`), fails to merge adjacent intervals (`cur.start_sec == prev.end_sec`), and truncates `end_sec` when encountering nested intervals (`cur.end_sec < prev.end_sec`).

---

## 2. Public Module, Type, and Function Signatures

### Package Layout
- `src/interval_ledger/__init__.py`
- `src/interval_ledger/contracts.py`
- `src/interval_ledger/coalescer.py`
- `tests/test_interval_ledger.py`

### `src/interval_ledger/contracts.py`
```python
from pydantic import BaseModel, ConfigDict, Field, model_validator


class BillingSpan(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    start_sec: int = Field(ge=0)
    end_sec: int = Field(ge=0)
    charge_cents: int

    @model_validator(mode="after")
    def _validate_interval_bounds(self) -> "BillingSpan": ...
```

### `src/interval_ledger/coalescer.py`
```python
from interval_ledger.contracts import BillingSpan


def merge_billing_spans(spans: tuple[BillingSpan, ...]) -> tuple[BillingSpan, ...]: ...
```

---

## 3. Persona User Stories

### US-1: Strict Billing Interval Validation
As a billing platform engineer, I want `BillingSpan` to enforce non-negative integer timestamps, non-reversed bounds (`end_sec >= start_sec`), integer cent amounts, and strict schema validation, so that malformed or corrupted billing records are rejected immediately before entering ledger calculations.

### US-2: Deterministic Coalescing of Unsorted, Overlapping, Adjacent, and Nested Spans
As a revenue reconciliation analyst, I want `merge_billing_spans` to sort unsorted billing spans, ignore zero-duration empty spans, and coalesce all overlapping, adjacent, and nested spans into canonical disjoint spans, so that consolidated usage periods are accurate regardless of ingestion order.

### US-3: Exact Integer Charge Conservation
As a financial auditor, I want `merge_billing_spans` to use exact integer arithmetic for `charge_cents` so that the sum of `charge_cents` across all non-empty input spans is strictly conserved in the coalesced output without floating-point rounding drift.

### US-4: Automated Regression Coverage
As a maintainer of `interval_ledger`, I want comprehensive `pytest` unit tests in `tests/test_interval_ledger.py` covering normal flows, boundary conditions, and invalid inputs, so that legacy adjacent-boundary, nested-span, and ordering regressions cannot recur.

---

## 4. EARS Requirements

- **REQ-01 (Model Schema & Field Constraints):** WHEN a `BillingSpan` is instantiated with `start_sec: int`, `end_sec: int`, and `charge_cents: int`, THE SYSTEM SHALL enforce `start_sec >= 0`, `end_sec >= 0`, and integer `charge_cents` (allowing negative, zero, or positive integer cents for credits, zero-rated spans, or charges).
- **REQ-02 (Reversed Interval Rejection):** WHEN a `BillingSpan` is constructed with `end_sec < start_sec`, OR WHEN `merge_billing_spans` receives a span with `end_sec < start_sec`, THE SYSTEM SHALL raise a descriptive `ValueError` (note: Pydantic `ValidationError` is a subclass of `ValueError`).
- **REQ-03 (Negative Timestamp Rejection):** WHEN a `BillingSpan` is constructed with `start_sec < 0` or `end_sec < 0`, THE SYSTEM SHALL reject the input by raising a `ValueError` (`ValidationError`).
- **REQ-04 (Unexpected Field Rejection):** WHEN a `BillingSpan` is constructed or parsed from JSON/dict input containing unexpected or unknown fields, THE SYSTEM SHALL reject the input via `ConfigDict(extra="forbid")`.
- **REQ-05 (Empty Input Handling):** WHEN `merge_billing_spans` is called with an empty tuple `()`, THE SYSTEM SHALL return an empty tuple `()`.
- **REQ-06 (Empty Interval Filtering):** WHEN `merge_billing_spans` receives one or more empty intervals where `end_sec == start_sec`, THE SYSTEM SHALL ignore and omit those empty intervals from the merged result (and return `()` if all input intervals are empty).
- **REQ-07 (Unsorted Input Normalization):** WHEN `merge_billing_spans` receives non-empty spans in arbitrary unsorted order, THE SYSTEM SHALL sort them in ascending order by `(start_sec, end_sec)` prior to coalescing so the output is strictly ordered and non-overlapping.
- **REQ-08 (Overlapping Interval Coalescing):** WHEN two spans overlap (`cur.start_sec < prev.end_sec`), THE SYSTEM SHALL merge them into a single `BillingSpan` with `start_sec = prev.start_sec`, `end_sec = max(prev.end_sec, cur.end_sec)`, and `charge_cents = prev.charge_cents + cur.charge_cents`.
- **REQ-09 (Adjacent Interval Coalescing):** WHEN two spans are adjacent (`cur.start_sec == prev.end_sec`), THE SYSTEM SHALL coalesce them into a single contiguous `BillingSpan` with `start_sec = prev.start_sec`, `end_sec = cur.end_sec`, and `charge_cents = prev.charge_cents + cur.charge_cents`.
- **REQ-10 (Nested Interval Coalescing):** WHEN a subsequent span is nested inside an earlier span (`prev.start_sec <= cur.start_sec` and `cur.end_sec <= prev.end_sec`), THE SYSTEM SHALL preserve `prev.end_sec` (`max(prev.end_sec, cur.end_sec)`) and add `cur.charge_cents` to `prev.charge_cents`.
- **REQ-11 (Disjoint Interval Preservation):** WHEN a subsequent span starts strictly after the previous merged span ends (`cur.start_sec > prev.end_sec`), THE SYSTEM SHALL emit it as a separate `BillingSpan` in the output tuple.
- **REQ-12 (Exact Integer Charge Conservation):** WHEN `merge_billing_spans` coalesces any valid tuple of spans, THE SYSTEM SHALL perform all arithmetic using exact Python `int` operations (never `float`) and SHALL conserve `sum(s.charge_cents for s in output) == sum(s.charge_cents for s in input if s.end_sec > s.start_sec)`.
- **REQ-13 (Bounded Deterministic Execution):** WHEN `merge_billing_spans` processes `N` spans, THE SYSTEM SHALL complete in bounded `O(N log N)` time and `O(N)` space without mutating the input tuple or input `BillingSpan` instances.

---

## 5. Acceptance Scenarios

#### Scenario: Empty input tuple returns empty tuple
- **GIVEN** an empty tuple `()` of `BillingSpan` records
- **WHEN** `merge_billing_spans(())` is called
- **THEN** it returns `()`

#### Scenario: Reversed interval is rejected with ValueError
- **GIVEN** interval bounds `start_sec=100`, `end_sec=50`, `charge_cents=250`
- **WHEN** constructing `BillingSpan(start_sec=100, end_sec=50, charge_cents=250)` (or passing a reversed span to `merge_billing_spans`)
- **THEN** a `ValueError` is raised describing that `end_sec` must be greater than or equal to `start_sec`

#### Scenario: Negative timestamps and extra fields are rejected
- **GIVEN** a negative timestamp (`start_sec=-1, end_sec=10, charge_cents=100`) or an unexpected field (`extra_field=1`)
- **WHEN** constructing `BillingSpan`
- **THEN** Pydantic validation raises a `ValueError` (`ValidationError`)

#### Scenario: Empty intervals are ignored
- **GIVEN** spans `(BillingSpan(start_sec=10, end_sec=10, charge_cents=50), BillingSpan(start_sec=20, end_sec=30, charge_cents=100), BillingSpan(start_sec=30, end_sec=30, charge_cents=25))`
- **WHEN** `merge_billing_spans` is called
- **THEN** the empty spans `[10, 10)` and `[30, 30)` are ignored and the output is `(BillingSpan(start_sec=20, end_sec=30, charge_cents=100),)`
- **AND** if all input spans are empty, `merge_billing_spans` returns `()`

#### Scenario: Adjacent intervals are coalesced
- **GIVEN** adjacent spans `(BillingSpan(start_sec=0, end_sec=60, charge_cents=100), BillingSpan(start_sec=60, end_sec=120, charge_cents=150))`
- **WHEN** `merge_billing_spans` is called
- **THEN** the output is `(BillingSpan(start_sec=0, end_sec=120, charge_cents=250),)`

#### Scenario: Nested intervals preserve the outer end boundary
- **GIVEN** nested spans `(BillingSpan(start_sec=0, end_sec=300, charge_cents=500), BillingSpan(start_sec=50, end_sec=100, charge_cents=75), BillingSpan(start_sec=100, end_sec=200, charge_cents=25))`
- **WHEN** `merge_billing_spans` is called
- **THEN** the output is `(BillingSpan(start_sec=0, end_sec=300, charge_cents=600),)` without shrinking `end_sec`

#### Scenario: Unsorted overlapping, adjacent, nested, and disjoint intervals coalesce deterministically
- **GIVEN** unsorted spans:
  - `BillingSpan(start_sec=200, end_sec=250, charge_cents=40)`
  - `BillingSpan(start_sec=10, end_sec=50, charge_cents=100)`
  - `BillingSpan(start_sec=50, end_sec=80, charge_cents=60)`
  - `BillingSpan(start_sec=20, end_sec=40, charge_cents=30)`
  - `BillingSpan(start_sec=75, end_sec=100, charge_cents=90)`
  - `BillingSpan(start_sec=250, end_sec=300, charge_cents=-10)`
- **WHEN** `merge_billing_spans` is called
- **THEN** the output is:
  - `(BillingSpan(start_sec=10, end_sec=100, charge_cents=280), BillingSpan(start_sec=200, end_sec=300, charge_cents=30))`
- **AND** `sum(s.charge_cents for s in output) == 310`, exactly conserving the sum of `charge_cents` across all non-empty input spans using integer arithmetic
