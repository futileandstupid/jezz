# Tasks: `interval_ledger` Billing Span Coalescer Repair

## Phase 1: Domain Contracts & Package Exports

- [ ] 1.1 Update `src/interval_ledger/contracts.py` to define `BillingSpan(BaseModel)` with `model_config = ConfigDict(frozen=True, extra="forbid")`, `start_sec: int = Field(ge=0)`, `end_sec: int = Field(ge=0)`, `charge_cents: int`, and `@model_validator(mode="after")` method `_validate_interval_bounds(self) -> "BillingSpan"` that raises a descriptive `ValueError` when `self.end_sec < self.start_sec` (REQ-01, REQ-02, REQ-03, REQ-04).
- [ ] 1.2 Verify and update `src/interval_ledger/__init__.py` to export `BillingSpan` and `merge_billing_spans` in `__all__` while preserving canonical import paths (`interval_ledger.contracts`, `interval_ledger.coalescer`).

## Phase 2: Coalescer Algorithm Implementation

- [ ] 2.1 Implement Phase 1 defensive validation and filtering in `merge_billing_spans(spans: tuple[BillingSpan, ...]) -> tuple[BillingSpan, ...]` in `src/interval_ledger/coalescer.py`: raise descriptive `ValueError` if any span has `start_sec < 0`, `end_sec < 0`, or `end_sec < start_sec`, and skip zero-duration empty spans where `end_sec == start_sec` (REQ-02, REQ-03, REQ-06).
- [ ] 2.2 Implement Phase 2 empty short-circuit (return `()` when no non-empty spans remain) and Phase 3 deterministic normalization sort using `sorted(non_empty, key=lambda span: (span.start_sec, span.end_sec))` without mutating input containers or `BillingSpan` instances (REQ-05, REQ-06, REQ-07, REQ-13).
- [ ] 2.3 Implement Phase 4 single-pass sweep-line merge in `src/interval_ledger/coalescer.py` using exact Python `int` accumulators (`cur_start`, `cur_end`, `cur_charge`) so overlapping (`span.start_sec < cur_end`), adjacent (`span.start_sec == cur_end`), and nested (`span.end_sec <= cur_end`) intervals coalesce with `cur_end = max(cur_end, span.end_sec)` and `cur_charge += span.charge_cents`, while disjoint intervals (`span.start_sec > cur_end`) emit separate `BillingSpan` records in bounded `O(N log N)` time and `O(N)` space (REQ-08, REQ-09, REQ-10, REQ-11, REQ-12, REQ-13).

## Phase 3: Unit & Regression Tests

- [ ] 3.1 Add `BillingSpan` contract tests in `tests/test_interval_ledger.py` covering positive/zero/negative `charge_cents`, valid zero-duration spans (`start_sec == end_sec`), rejection of negative `start_sec` and `end_sec`, rejection of reversed bounds (`end_sec < start_sec`) with descriptive `ValueError`, rejection of unexpected extra fields via kwargs and `model_validate_json`, and immutability enforcement (`frozen=True`) (REQ-01, REQ-02, REQ-03, REQ-04, REQ-13).
- [ ] 3.2 Add `merge_billing_spans` core coalescing tests in `tests/test_interval_ledger.py` covering empty tuple `()`, mixed and all-empty zero-duration interval filtering, adjacent interval coalescing (`cur.start_sec == prev.end_sec`), overlapping interval coalescing, nested interval preservation of outer `end_sec`, duplicate identical intervals, and disjoint interval preservation (REQ-05, REQ-06, REQ-08, REQ-09, REQ-10, REQ-11).
- [ ] 3.3 Add `merge_billing_spans` unsorted, exact-arithmetic, and defensive-validation tests in `tests/test_interval_ledger.py` covering the unsorted mixed acceptance scenario (asserting canonical output and exact total `charge_cents == 310`), large integer cent conservation (`10**18 + 1` and `10**18 + 2` without float drift), defensive `ValueError` for reversed or negative spans constructed via `BillingSpan.model_construct(...)`, and non-mutation of input tuples and spans (REQ-02, REQ-03, REQ-07, REQ-12, REQ-13).

## Phase 4: Verification & Sign-Off

- [ ] 4.1 Run `pytest` on `tests/test_interval_ledger.py` and confirm all unit and regression tests pass.
- [ ] 4.2 Review `src/interval_ledger/contracts.py`, `src/interval_ledger/coalescer.py`, `src/interval_ledger/__init__.py`, and `tests/test_interval_ledger.py` against `spec.md`, `design.md`, and the Project Engineering Constitution (Python 3.14 typing, exact `int` arithmetic, exact signatures, no swallowed exceptions), then mark all completed items in `tasks.md` as `- [x]`.
