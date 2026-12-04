# Specification: interval_ledger

## Overview
Repair the `interval_ledger` package (`src/interval_ledger/contracts.py`, `src/interval_ledger/coalescer.py`, `tests/test_interval_ledger.py`) to provide a validated `BillingSpan` data model and a deterministic `merge_billing_spans` coalescer that handles unsorted, overlapping, adjacent, nested, empty, and reversed billing intervals while strictly conserving exact integer `charge_cents`.

## Public Signatures & Module Layout

- `src/interval_ledger/contracts.py`
  - `class BillingSpan(BaseModel)`:
    - `start_sec: int` (constrained `>= 0`)
    - `end_sec: int` (constrained `>= 0`)
    - `charge_cents: int`
    - Model configuration forbids unexpected extra fields (`extra="forbid"`) and validates `end_sec >= start_sec`.
- `src/interval_ledger/coalescer.py`
  - `def merge_billing_spans(spans: tuple[BillingSpan, ...]) -> tuple[BillingSpan, ...]:`
- `tests/test_interval_ledger.py`
  - `pytest` unit test suite verifying `BillingSpan` validation and `merge_billing_spans` behavior.

## User Stories

### US-1: Validated Billing Span Contract
As a billing pipeline engineer, I want `BillingSpan` to enforce non-negative second bounds and non-reversed intervals, so that malformed time ranges are rejected immediately at the data boundary.

### US-2: Accurate Interval Coalescing
As a ledger reconciliation service, I want `merge_billing_spans` to sort and coalesce overlapping, adjacent, and nested spans while ignoring empty spans, so that downstream invoicing receives a canonical, non-overlapping, ordered timeline.

### US-3: Exact Cent Conservation
As a financial auditor, I want coalesced spans to sum `charge_cents` using exact integer arithmetic, so that no cents are lost or rounded during interval merging.

## EARS Requirements

- **REQ-1 (Non-negative bounds):** WHEN a `BillingSpan` is instantiated with `start_sec < 0` or `end_sec < 0`, THE SYSTEM SHALL raise a `ValidationError` (subclass of `ValueError`).
- **REQ-2 (Reject reversed intervals):** WHEN a `BillingSpan` is instantiated with `end_sec < start_sec`, THE SYSTEM SHALL raise a `ValidationError` (subclass of `ValueError`) describing the invalid interval.
- **REQ-3 (Strict input containment):** WHEN a `BillingSpan` is instantiated with unexpected extra fields, THE SYSTEM SHALL reject the input.
- **REQ-4 (Empty input handling):** WHEN `merge_billing_spans` is called with an empty tuple `()`, THE SYSTEM SHALL return an empty tuple `()`.
- **REQ-5 (Ignore empty intervals):** WHEN `merge_billing_spans` receives one or more intervals with `end_sec == start_sec`, THE SYSTEM SHALL ignore those empty intervals and omit them from the returned tuple.
- **REQ-6 (Unsorted input normalization):** WHEN `merge_billing_spans` receives intervals in arbitrary order, THE SYSTEM SHALL sort valid non-empty intervals by `(start_sec, end_sec)` in ascending order before coalescing.
- **REQ-7 (Coalesce overlapping, adjacent, and nested intervals):** WHEN two consecutive sorted intervals `prev` and `cur` satisfy `cur.start_sec <= prev.end_sec`, THE SYSTEM SHALL merge them into a single `BillingSpan` with `start_sec = prev.start_sec`, `end_sec = max(prev.end_sec, cur.end_sec)`, and `charge_cents = prev.charge_cents + cur.charge_cents`.
- **REQ-8 (Disjoint interval preservation):** WHEN a sorted interval `cur` satisfies `cur.start_sec > prev.end_sec`, THE SYSTEM SHALL preserve `cur` as a separate `BillingSpan` following `prev`.
- **REQ-9 (Exact integer cent conservation):** WHEN `merge_billing_spans` coalesces any collection of non-empty `BillingSpan` instances, THE SYSTEM SHALL conserve the exact integer `sum(span.charge_cents)` across all non-empty input spans without using floating-point arithmetic.

## Acceptance Scenarios

#### Scenario: Empty input tuple
- **GIVEN** an empty tuple `()`
- **WHEN** `merge_billing_spans(())` is called
- **THEN** the function returns `()`.

#### Scenario: Reject reversed interval
- **GIVEN** `start_sec = 20`, `end_sec = 10`, `charge_cents = 100`
- **WHEN** `BillingSpan(start_sec=20, end_sec=10, charge_cents=100)` is constructed
- **THEN** a `ValidationError` (which is a `ValueError`) is raised.

#### Scenario: Reject negative timestamp
- **GIVEN** `start_sec = -1`, `end_sec = 10`, `charge_cents = 50`
- **WHEN** `BillingSpan(start_sec=-1, end_sec=10, charge_cents=50)` is constructed
- **THEN** a `ValidationError` is raised.

#### Scenario: Ignore empty intervals
- **GIVEN** `spans = (BillingSpan(start_sec=5, end_sec=5, charge_cents=10), BillingSpan(start_sec=10, end_sec=20, charge_cents=200), BillingSpan(start_sec=30, end_sec=30, charge_cents=0))`
- **WHEN** `merge_billing_spans(spans)` is called
- **THEN** the result is `(BillingSpan(start_sec=10, end_sec=20, charge_cents=200),)`.

#### Scenario: Only empty intervals
- **GIVEN** `spans = (BillingSpan(start_sec=0, end_sec=0, charge_cents=0), BillingSpan(start_sec=5, end_sec=5, charge_cents=15))`
- **WHEN** `merge_billing_spans(spans)` is called
- **THEN** the result is `()`.

#### Scenario: Coalesce adjacent intervals
- **GIVEN** `spans = (BillingSpan(start_sec=0, end_sec=10, charge_cents=100), BillingSpan(start_sec=10, end_sec=25, charge_cents=150))`
- **WHEN** `merge_billing_spans(spans)` is called
- **THEN** the result is `(BillingSpan(start_sec=0, end_sec=25, charge_cents=250),)`.

#### Scenario: Coalesce nested interval without shrinking end_sec
- **GIVEN** `spans = (BillingSpan(start_sec=0, end_sec=50, charge_cents=500), BillingSpan(start_sec=10, end_sec=30, charge_cents=200))`
- **WHEN** `merge_billing_spans(spans)` is called
- **THEN** the result is `(BillingSpan(start_sec=0, end_sec=50, charge_cents=700),)`.

#### Scenario: Coalesce unsorted overlapping, adjacent, and disjoint intervals
- **GIVEN** `spans = (BillingSpan(start_sec=30, end_sec=40, charge_cents=40), BillingSpan(start_sec=0, end_sec=15, charge_cents=15), BillingSpan(start_sec=15, end_sec=25, charge_cents=25), BillingSpan(start_sec=5, end_sec=10, charge_cents=10))`
- **WHEN** `merge_billing_spans(spans)` is called
- **THEN** the result is `(BillingSpan(start_sec=0, end_sec=25, charge_cents=50), BillingSpan(start_sec=30, end_sec=40, charge_cents=40))` and the total `charge_cents` equals `90`.
