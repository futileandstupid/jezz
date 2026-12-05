# tasks.md
# Implementation & Verification Tasks: interval_ledger

## Phase 1: Data Contract (`src/interval_ledger/contracts.py`)

- [x] 1.1 Implement `BillingSpan(BaseModel)` in `src/interval_ledger/contracts.py` with `model_config = ConfigDict(extra="forbid", frozen=True)`, `start_sec: int = Field(ge=0)`, `end_sec: int = Field(ge=0)`, and `charge_cents: int` (REQ-1, REQ-3).
- [x] 1.2 Add `@model_validator(mode="after")` method `_validate_interval_order(self) -> "BillingSpan"` on `BillingSpan` to raise a descriptive `ValueError` when `self.end_sec < self.start_sec` (REQ-2).

## Phase 2: Coalescer Logic (`src/interval_ledger/coalescer.py`)

- [x] 2.1 Implement `merge_billing_spans(spans: tuple[BillingSpan, ...]) -> tuple[BillingSpan, ...]` in `src/interval_ledger/coalescer.py` to filter out empty spans (`end_sec == start_sec`) and return `()` when no non-empty spans remain (REQ-4, REQ-5).
- [x] 2.2 Sort non-empty `BillingSpan` instances in ascending order by `(span.start_sec, span.end_sec)` before coalescing (REQ-6).
- [x] 2.3 Perform a single linear pass over the sorted spans to merge overlapping, adjacent, and nested spans (`cur.start_sec <= prev.end_sec`) with `end_sec=max(prev.end_sec, cur.end_sec)` and exact integer `charge_cents=prev.charge_cents + cur.charge_cents`, while preserving disjoint spans (`cur.start_sec > prev.end_sec`) (REQ-7, REQ-8, REQ-9).

## Phase 3: Unit Tests & Verification (`tests/test_interval_ledger.py`)

- [x] 3.1 Add `pytest` unit tests in `tests/test_interval_ledger.py` verifying `BillingSpan` accepts valid intervals (including zero-timestamp and zero-length) and raises `ValidationError` (a `ValueError` subclass) for negative `start_sec` or `end_sec`, reversed intervals (`end_sec < start_sec`), and unexpected extra fields (REQ-1, REQ-2, REQ-3).
- [x] 3.2 Add `pytest` unit tests in `tests/test_interval_ledger.py` verifying `merge_billing_spans` handles empty input `()`, all-empty intervals, mixed empty and non-empty intervals, adjacent intervals, overlapping intervals, nested intervals without shrinking `end_sec`, disjoint intervals, and unsorted mixed intervals while strictly conserving exact integer `sum(charge_cents)` (REQ-4, REQ-5, REQ-6, REQ-7, REQ-8, REQ-9).
- [x] 3.3 Run `pytest tests/test_interval_ledger.py` and confirm all unit tests pass without skipped or relaxed assertions.
