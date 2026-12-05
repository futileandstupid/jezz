# Specification: Escrow Finite-State Machine (`escrow_fsm`)

## 1. Overview

The `escrow_fsm` package implements a deterministic, idempotent, integer-exact finite-state machine (FSM) and batch reconciler for managing escrow ledgers in Python 3.14. All monetary values are represented strictly as integer cents so total principal is conserved across every transition without floating-point rounding errors.

### Target Files
- `src/escrow_fsm/contracts.py` — Domain enums (`EscrowState`, `ActionKind`) and Pydantic v2 data models (`EscrowEvent`, `EscrowLedger`).
- `src/escrow_fsm/transitions.py` — Pure state-transition functions (`open_escrow`, `apply_escrow_event`) backed by lookup-table dispatch.
- `src/escrow_fsm/reconciler.py` — Deterministic batch replay entry point (`replay_escrow_batch`).
- `tests/test_escrow_fsm.py` — `pytest` unit test suite covering normal flows, edge cases, idempotency, invariants, and error paths.

---

## 2. Public Module, Type, and Function Signatures

### `src/escrow_fsm/contracts.py`
```python
from enum import StrEnum
from pydantic import BaseModel, ConfigDict, Field

class EscrowState(StrEnum):
    FUNDED = "funded"
    FROZEN = "frozen"
    CLOSED = "closed"

class ActionKind(StrEnum):
    RELEASE = "release"
    REFUND = "refund"
    FREEZE = "freeze"
    UNFREEZE = "unfreeze"

class EscrowEvent(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    event_id: str
    action: ActionKind
    amount_cents: int = Field(default=0, ge=0)

class EscrowLedger(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    principal_cents: int = Field(gt=0)
    held_cents: int = Field(ge=0)
    released_cents: int = Field(ge=0)
    refunded_cents: int = Field(ge=0)
    state: EscrowState
    applied_event_ids: tuple[str, ...] = ()
```

### `src/escrow_fsm/transitions.py`
```python
from escrow_fsm.contracts import EscrowEvent, EscrowLedger

def open_escrow(principal_cents: int) -> EscrowLedger: ...

def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger: ...
```

### `src/escrow_fsm/reconciler.py`
```python
from escrow_fsm.contracts import EscrowEvent, EscrowLedger

def replay_escrow_batch(
    principal_cents: int,
    events: tuple[EscrowEvent, ...],
) -> EscrowLedger: ...
```

---

## 3. Persona User Stories

### US-1: Open a Funded Escrow Account
As a **Payment Platform Operator**, I want to open a new escrow ledger with a strictly positive integer principal in cents, so that funds are tracked accurately in the `FUNDED` state from creation with zero released and zero refunded cents.

### US-2: Release and Refund Funds with Exact Cent Conservation
As a **Settlement Engineer**, I want to apply `RELEASE` and `REFUND` events in exact integer cents against a `FUNDED` escrow ledger, so that held funds decrease by the exact transfer amount, released/refunded totals increase correspondingly, and the escrow automatically transitions to `CLOSED` if and only if `held_cents` reaches `0`.

### US-3: Freeze and Unfreeze Disputed Escrows
As a **Risk & Compliance Officer**, I want to freeze a `FUNDED` escrow (`FREEZE` with `amount_cents == 0`) to block releases and refunds during a dispute, and later unfreeze it (`UNFREEZE` with `amount_cents == 0`) back to `FUNDED`, so that funds cannot move while an investigation is active.

### US-4: Idempotent Event Application
As a **Distributed Systems Engineer**, I want duplicate `event_id` deliveries in any escrow state (`FUNDED`, `FROZEN`, or `CLOSED`) to return the ledger unchanged, so that at-least-once message delivery never double-spends, double-refunds, or fails retries.

### US-5: Deterministic Batch Reconciliation
As a **Financial Reconciler**, I want to replay an ordered tuple of `EscrowEvent` records starting from an initial `principal_cents`, so that I can deterministically reconstruct and audit the final `EscrowLedger` state.

---

## 4. EARS Requirements

### 4.1 Contracts & Data Integrity (`contracts.py`)
- **REQ-001**: THE SYSTEM SHALL define `EscrowState(StrEnum)` with members `FUNDED = "funded"`, `FROZEN = "frozen"`, and `CLOSED = "closed"`.
- **REQ-002**: THE SYSTEM SHALL define `ActionKind(StrEnum)` with members `RELEASE = "release"`, `REFUND = "refund"`, `FREEZE = "freeze"`, and `UNFREEZE = "unfreeze"`.
- **REQ-003**: THE SYSTEM SHALL define `EscrowEvent(BaseModel)` with fields `event_id: str`, `action: ActionKind`, and `amount_cents: int = 0` constrained to `amount_cents >= 0`, rejecting booleans/floats for `amount_cents`, empty/whitespace-only `event_id` if disallowed or invalid types, and rejecting unexpected extra fields (`extra="forbid"`).
- **REQ-004**: THE SYSTEM SHALL define `EscrowLedger(BaseModel)` with fields `principal_cents: int` (`> 0`), `held_cents: int` (`>= 0`), `released_cents: int` (`>= 0`), `refunded_cents: int` (`>= 0`), `state: EscrowState`, and `applied_event_ids: tuple[str, ...] = ()`, rejecting unexpected extra fields (`extra="forbid"`).
- **REQ-005**: THE SYSTEM SHALL enforce the cent-conservation invariant `held_cents + released_cents + refunded_cents == principal_cents` and state consistency (`state == EscrowState.CLOSED` iff `held_cents == 0`) on `EscrowLedger` using exact integer arithmetic without `float`.

### 4.2 Opening an Escrow (`transitions.py`)
- **REQ-006**: WHEN `open_escrow(principal_cents)` is called with an integer `principal_cents >= 1`, THE SYSTEM SHALL return an `EscrowLedger` with `principal_cents=principal_cents`, `held_cents=principal_cents`, `released_cents=0`, `refunded_cents=0`, `state=EscrowState.FUNDED`, and `applied_event_ids=()`.
- **REQ-007**: IF `open_escrow(principal_cents)` is called with `principal_cents < 1` or a non-integer value (including `bool` or `float`), THEN THE SYSTEM SHALL raise a descriptive `ValueError`.

### 4.3 Idempotency & Terminal State Guard (`transitions.py`)
- **REQ-008**: WHEN `apply_escrow_event(ledger, event)` is called and `event.event_id` is already present in `ledger.applied_event_ids`, THE SYSTEM SHALL return `ledger` unchanged regardless of `ledger.state` (`FUNDED`, `FROZEN`, or `CLOSED`).
- **REQ-009**: WHEN `apply_escrow_event(ledger, event)` is called with `ledger.state == EscrowState.CLOSED` and an unseen `event.event_id`, THE SYSTEM SHALL raise a descriptive `ValueError`.

### 4.4 State Transitions (`transitions.py`)
- **REQ-010**: WHEN `apply_escrow_event(ledger, event)` receives an unseen `ActionKind.FREEZE` event in `EscrowState.FUNDED` with `event.amount_cents == 0`, THE SYSTEM SHALL return a new `EscrowLedger` in `EscrowState.FROZEN` with unchanged balances and `event.event_id` appended to `applied_event_ids`.
- **REQ-011**: IF an unseen `ActionKind.FREEZE` event is received when `ledger.state != EscrowState.FUNDED` OR `event.amount_cents != 0`, THEN THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-012**: WHEN `apply_escrow_event(ledger, event)` receives an unseen `ActionKind.UNFREEZE` event in `EscrowState.FROZEN` with `event.amount_cents == 0`, THE SYSTEM SHALL return a new `EscrowLedger` in `EscrowState.FUNDED` with unchanged balances and `event.event_id` appended to `applied_event_ids`.
- **REQ-013**: IF an unseen `ActionKind.UNFREEZE` event is received when `ledger.state != EscrowState.FROZEN` OR `event.amount_cents != 0`, THEN THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-014**: WHEN `apply_escrow_event(ledger, event)` receives an unseen `ActionKind.RELEASE` event in `EscrowState.FUNDED` with `1 <= event.amount_cents <= ledger.held_cents`, THE SYSTEM SHALL return a new `EscrowLedger` with `held_cents = ledger.held_cents - event.amount_cents`, `released_cents = ledger.released_cents + event.amount_cents`, `refunded_cents = ledger.refunded_cents`, `state = EscrowState.CLOSED` if the new `held_cents == 0` else `EscrowState.FUNDED`, and `event.event_id` appended to `applied_event_ids`.
- **REQ-015**: WHEN `apply_escrow_event(ledger, event)` receives an unseen `ActionKind.REFUND` event in `EscrowState.FUNDED` with `1 <= event.amount_cents <= ledger.held_cents`, THE SYSTEM SHALL return a new `EscrowLedger` with `held_cents = ledger.held_cents - event.amount_cents`, `refunded_cents = ledger.refunded_cents + event.amount_cents`, `released_cents = ledger.released_cents`, `state = EscrowState.CLOSED` if the new `held_cents == 0` else `EscrowState.FUNDED`, and `event.event_id` appended to `applied_event_ids`.
- **REQ-016**: IF an unseen `ActionKind.RELEASE` or `ActionKind.REFUND` event is received when `ledger.state != EscrowState.FUNDED` OR `event.amount_cents < 1` OR `event.amount_cents > ledger.held_cents`, THEN THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-017**: THE SYSTEM SHALL route action handling in `apply_escrow_event` via a clean lookup/dispatch table keyed by `ActionKind` rather than a long `if/elif` chain, and SHALL NOT mutate the input `EscrowLedger`.

### 4.5 Batch Reconciliation (`reconciler.py`)
- **REQ-018**: WHEN `replay_escrow_batch(principal_cents, events)` is called, THE SYSTEM SHALL initialize the ledger via `open_escrow(principal_cents)`, apply each `EscrowEvent` in `events` sequentially in order via `apply_escrow_event`, and return the resulting `EscrowLedger`.
- **REQ-019**: IF `principal_cents` is invalid or any event in `events` fails transition validation, THEN `replay_escrow_batch` SHALL propagate the `ValueError` without swallowing it.

---

## 5. Acceptance Scenarios

#### Scenario: Open a valid escrow ledger
GIVEN a principal amount of `10000` cents
WHEN `open_escrow(10000)` is called
THEN it returns an `EscrowLedger` with `principal_cents == 10000`, `held_cents == 10000`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState.FUNDED`, and `applied_event_ids == ()`.

#### Scenario: Reject non-positive principal when opening escrow
GIVEN a principal amount of `0` or `-500` cents
WHEN `open_escrow(principal_cents)` is called
THEN the system raises `ValueError`.

#### Scenario: Partial release keeps escrow funded and conserves cents
GIVEN a `FUNDED` ledger with `principal_cents == 1000` and `held_cents == 1000`
WHEN `apply_escrow_event` is called with `EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=400)`
THEN the returned ledger has `held_cents == 600`, `released_cents == 400`, `refunded_cents == 0`, `state == EscrowState.FUNDED`, `applied_event_ids == ("e1",)`, and `held_cents + released_cents + refunded_cents == 1000`.

#### Scenario: Full refund closes escrow
GIVEN a `FUNDED` ledger with `principal_cents == 1000`, `held_cents == 600`, `released_cents == 400`, `refunded_cents == 0`, `applied_event_ids == ("e1",)`
WHEN `apply_escrow_event` is called with `EscrowEvent(event_id="e2", action=ActionKind.REFUND, amount_cents=600)`
THEN the returned ledger has `held_cents == 0`, `released_cents == 400`, `refunded_cents == 600`, `state == EscrowState.CLOSED`, and `applied_event_ids == ("e1", "e2")`.

#### Scenario: Freeze and unfreeze round-trip
GIVEN a `FUNDED` ledger with `held_cents == 500`
WHEN `apply_escrow_event` applies `EscrowEvent(event_id="f1", action=ActionKind.FREEZE, amount_cents=0)` followed by `EscrowEvent(event_id="u1", action=ActionKind.UNFREEZE, amount_cents=0)`
THEN after `FREEZE` the state is `EscrowState.FROZEN` with unchanged balances and `applied_event_ids == ("f1",)`, and after `UNFREEZE` the state is `EscrowState.FUNDED` with unchanged balances and `applied_event_ids == ("f1", "u1")`.

#### Scenario: Reject freeze or unfreeze with non-zero amount or invalid state
GIVEN a `FUNDED` ledger
WHEN `apply_escrow_event` is called with `FREEZE` and `amount_cents=10`, OR `UNFREEZE` while `FUNDED`, OR `FREEZE` while already `FROZEN`
THEN the system raises `ValueError` in each case.

#### Scenario: Reject release or refund while frozen or with out-of-range amount
GIVEN a ledger in `FROZEN` state with `held_cents == 500`, or a `FUNDED` ledger with `held_cents == 500`
WHEN `apply_escrow_event` is called with `RELEASE` or `REFUND` while `FROZEN`, OR with `amount_cents == 0`, OR with `amount_cents == 501` while `FUNDED`
THEN the system raises `ValueError` in each case.

#### Scenario: Duplicate event_id is idempotent in FUNDED, FROZEN, and CLOSED states
GIVEN a ledger whose `applied_event_ids` contains `"e1"` (whether the ledger is currently `FUNDED`, `FROZEN`, or `CLOSED`)
WHEN `apply_escrow_event` is called again with an event having `event_id="e1"`
THEN the system returns the ledger completely unchanged without raising an error.

#### Scenario: Unseen event rejected in CLOSED state
GIVEN a `CLOSED` ledger with `applied_event_ids == ("e1",)`
WHEN `apply_escrow_event` is called with an unseen `event_id="e2"` (for any `ActionKind`)
THEN the system raises `ValueError`.

#### Scenario: Replay batch with duplicates and mixed transitions
GIVEN `principal_cents == 1000` and a tuple of events: `(FREEZE("e1", 0), FREEZE("e1", 0), UNFREEZE("e2", 0), RELEASE("e3", 300), RELEASE("e3", 300), REFUND("e4", 700), REFUND("e4", 700))`
WHEN `replay_escrow_batch(1000, events)` is called
THEN it returns a `CLOSED` `EscrowLedger` with `held_cents == 0`, `released_cents == 300`, `refunded_cents == 700`, and `applied_event_ids == ("e1", "e2", "e3", "e4")`.

#### Scenario: Reject unexpected fields on Pydantic models
GIVEN a JSON or dict payload for `EscrowEvent` or `EscrowLedger` containing an unexpected extra key (e.g., `"unknown": 1`)
WHEN validating the model
THEN Pydantic raises a `ValidationError`.
