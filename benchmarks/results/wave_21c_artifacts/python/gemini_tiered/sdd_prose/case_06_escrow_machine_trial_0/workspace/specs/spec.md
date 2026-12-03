# Specification: Escrow Finite-State Machine (`escrow_fsm`)

## 1. Overview

The `escrow_fsm` package implements a deterministic, idempotent, integer-cent finite-state machine (FSM) for managing escrow lifecycles and batch event reconciliation. Every state transition preserves strict monetary cent conservation (`principal_cents == held_cents + released_cents + refunded_cents`) using exact integer arithmetic without floating-point operations.

### Target Files
- `src/escrow_fsm/contracts.py`
- `src/escrow_fsm/transitions.py`
- `src/escrow_fsm/reconciler.py`
- `tests/test_escrow_fsm.py`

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
    model_config = ConfigDict(frozen=True, extra="forbid")

    event_id: str = Field(min_length=1)
    action: ActionKind
    amount_cents: int = Field(default=0, ge=0)

class EscrowLedger(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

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

### US-1: Open and Track an Escrow Ledger
**As a** payments engineer,
**I want** to initialize an escrow ledger with a strictly positive integer principal in cents,
**so that** all funds begin in the `FUNDED` state with exact cent accounting and zero floating-point drift.

### US-2: Freeze and Unfreeze Disputed Escrows
**As a** risk and compliance operator,
**I want** to freeze a `FUNDED` escrow and later unfreeze a `FROZEN` escrow using zero-amount control events,
**so that** fund movement is blocked during dispute investigation and restored once cleared.

### US-3: Release and Refund Funds with Automatic Closure
**As a** settlement processor,
**I want** to apply partial or full `RELEASE` and `REFUND` events to a `FUNDED` escrow,
**so that** released and refunded totals are tracked accurately and the escrow automatically transitions to `CLOSED` if and only if `held_cents` reaches `0`.

### US-4: Idempotent Event Delivery
**As a** distributed messaging consumer,
**I want** duplicate `event_id` deliveries to be safely ignored in every state (including `FROZEN` and `CLOSED`),
**so that** at-least-once event retries never double-spend funds or trigger spurious errors.

### US-5: Deterministic Batch Reconciliation
**As a** financial reconciliation service,
**I want** to replay an ordered tuple of `EscrowEvent` records against an initial principal amount,
**so that** the final escrow state and balances can be deterministically reconstructed and audited.

---

## 4. EARS Functional & Non-Functional Requirements

### 4.1 Contracts & Data Integrity (`contracts.py`)
- **REQ-1 (State & Action Enumerations):** THE SYSTEM SHALL define `EscrowState(StrEnum)` with members `FUNDED = "funded"`, `FROZEN = "frozen"`, and `CLOSED = "closed"`, and `ActionKind(StrEnum)` with members `RELEASE = "release"`, `REFUND = "refund"`, `FREEZE = "freeze"`, and `UNFREEZE = "unfreeze"`.
- **REQ-2 (Event Validation):** WHEN constructing an `EscrowEvent`, THE SYSTEM SHALL require `event_id: str` (non-empty), `action: ActionKind`, and `amount_cents: int` defaulting to `0` and satisfying `amount_cents >= 0`, rejecting unexpected extra fields, non-integer/float values, or booleans.
- **REQ-3 (Ledger Validation & Conservation):** WHEN constructing an `EscrowLedger`, THE SYSTEM SHALL enforce `principal_cents >= 1`, `held_cents >= 0`, `released_cents >= 0`, `refunded_cents >= 0`, `held_cents + released_cents + refunded_cents == principal_cents`, and reject unexpected extra fields.
- **REQ-4 (Immutability):** THE SYSTEM SHALL make `EscrowEvent` and `EscrowLedger` immutable (`frozen=True`) so state transitions always return a ledger value without mutating prior ledger instances.
- **REQ-5 (Exact Integer Arithmetic):** THE SYSTEM SHALL perform all monetary calculations using Python `int` cents exclusively and SHALL NOT use `float`.

### 4.2 Opening an Escrow (`transitions.py`)
- **REQ-6 (Valid Escrow Opening):** WHEN `open_escrow(principal_cents)` is called with an integer `principal_cents >= 1`, THE SYSTEM SHALL return an `EscrowLedger` with `principal_cents=principal_cents`, `held_cents=principal_cents`, `released_cents=0`, `refunded_cents=0`, `state=EscrowState.FUNDED`, and `applied_event_ids=()`.
- **REQ-7 (Invalid Principal):** IF `principal_cents < 1` or `principal_cents` is not an exact `int` (including `bool` or `float`), THEN THE SYSTEM SHALL raise a descriptive `ValueError`.

### 4.3 Event Application & Transition Rules (`transitions.py`)
- **REQ-8 (Global Idempotency):** WHEN `apply_escrow_event(ledger, event)` is called AND `event.event_id` is already present in `ledger.applied_event_ids` (regardless of whether `ledger.state` is `FUNDED`, `FROZEN`, or `CLOSED`), THE SYSTEM SHALL return `ledger` unchanged without modifying balances, state, or `applied_event_ids`.
- **REQ-9 (Terminal Closed Rejection):** WHILE `ledger.state == EscrowState.CLOSED`, WHEN an unseen `event.event_id` is applied, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-10 (Freeze Transition):** WHEN `event.action == ActionKind.FREEZE` for an unseen `event_id` AND `ledger.state == EscrowState.FUNDED` AND `event.amount_cents == 0`, THE SYSTEM SHALL transition `state` to `EscrowState.FROZEN`, preserve all cent balances, and append `event.event_id` to `applied_event_ids`.
- **REQ-11 (Invalid Freeze):** IF `event.action == ActionKind.FREEZE` for an unseen `event_id` AND (`ledger.state != EscrowState.FUNDED` OR `event.amount_cents != 0`), THEN THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-12 (Unfreeze Transition):** WHEN `event.action == ActionKind.UNFREEZE` for an unseen `event_id` AND `ledger.state == EscrowState.FROZEN` AND `event.amount_cents == 0`, THE SYSTEM SHALL transition `state` to `EscrowState.FUNDED`, preserve all cent balances, and append `event.event_id` to `applied_event_ids`.
- **REQ-13 (Invalid Unfreeze):** IF `event.action == ActionKind.UNFREEZE` for an unseen `event_id` AND (`ledger.state != EscrowState.FROZEN` OR `event.amount_cents != 0`), THEN THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-14 (Release Transition):** WHEN `event.action == ActionKind.RELEASE` for an unseen `event_id` AND `ledger.state == EscrowState.FUNDED` AND `1 <= event.amount_cents <= ledger.held_cents`, THE SYSTEM SHALL compute `new_held = ledger.held_cents - event.amount_cents`, `new_released = ledger.released_cents + event.amount_cents`, set `state = EscrowState.CLOSED` if and only if `new_held == 0` (otherwise `EscrowState.FUNDED`), and append `event.event_id` to `applied_event_ids`.
- **REQ-15 (Invalid Release):** IF `event.action == ActionKind.RELEASE` for an unseen `event_id` AND (`ledger.state != EscrowState.FUNDED` OR `event.amount_cents < 1` OR `event.amount_cents > ledger.held_cents`), THEN THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-16 (Refund Transition):** WHEN `event.action == ActionKind.REFUND` for an unseen `event_id` AND `ledger.state == EscrowState.FUNDED` AND `1 <= event.amount_cents <= ledger.held_cents`, THE SYSTEM SHALL compute `new_held = ledger.held_cents - event.amount_cents`, `new_refunded = ledger.refunded_cents + event.amount_cents`, set `state = EscrowState.CLOSED` if and only if `new_held == 0` (otherwise `EscrowState.FUNDED`), and append `event.event_id` to `applied_event_ids`.
- **REQ-17 (Invalid Refund):** IF `event.action == ActionKind.REFUND` for an unseen `event_id` AND (`ledger.state != EscrowState.FUNDED` OR `event.amount_cents < 1` OR `event.amount_cents > ledger.held_cents`), THEN THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-18 (Clean Control Flow):** THE SYSTEM SHALL dispatch action handlers via a lookup table keyed by `ActionKind` rather than a long `if/elif` chain.

### 4.4 Batch Reconciliation (`reconciler.py`)
- **REQ-19 (Sequential Batch Replay):** WHEN `replay_escrow_batch(principal_cents, events)` is called, THE SYSTEM SHALL initialize the ledger via `open_escrow(principal_cents)`, apply each `EscrowEvent` in `events` sequentially in tuple order via `apply_escrow_event`, and return the final `EscrowLedger`.
- **REQ-20 (Empty Batch):** WHEN `replay_escrow_batch(principal_cents, ())` is called with a valid `principal_cents >= 1`, THE SYSTEM SHALL return the newly opened `FUNDED` `EscrowLedger` with `applied_event_ids == ()`.
- **REQ-21 (Batch Error Propagation):** IF `principal_cents` is invalid OR any unseen event in `events` violates a transition rule, THEN THE SYSTEM SHALL propagate `ValueError` without swallowing the exception.

---

## 5. Acceptance Scenarios

#### Scenario: Open a valid escrow ledger
- **GIVEN** a positive integer principal of `10000` cents
- **WHEN** `open_escrow(10000)` is invoked
- **THEN** the returned `EscrowLedger` has `principal_cents == 10000`, `held_cents == 10000`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState.FUNDED`, and `applied_event_ids == ()`

#### Scenario: Reject non-positive principal when opening escrow
- **GIVEN** an invalid principal of `0` or `-500` cents
- **WHEN** `open_escrow(principal_cents)` is invoked
- **THEN** the system raises `ValueError`

#### Scenario: Partial release and partial refund leading to automatic closure
- **GIVEN** a `FUNDED` ledger with `principal_cents == 1000` and `held_cents == 1000`
- **WHEN** `RELEASE` event `e1` with `amount_cents == 600` is applied
- **THEN** `held_cents == 400`, `released_cents == 600`, `refunded_cents == 0`, `state == EscrowState.FUNDED`, and `applied_event_ids == ("e1",)`
- **WHEN** `REFUND` event `e2` with `amount_cents == 400` is applied
- **THEN** `held_cents == 0`, `released_cents == 600`, `refunded_cents == 400`, `state == EscrowState.CLOSED`, and `applied_event_ids == ("e1", "e2")`

#### Scenario: Freeze and unfreeze round-trip
- **GIVEN** a `FUNDED` ledger with `principal_cents == 500`
- **WHEN** `FREEZE` event `e1` with `amount_cents == 0` is applied
- **THEN** `state == EscrowState.FROZEN`, `held_cents == 500`, and `applied_event_ids == ("e1",)`
- **WHEN** `UNFREEZE` event `e2` with `amount_cents == 0` is applied
- **THEN** `state == EscrowState.FUNDED`, `held_cents == 500`, and `applied_event_ids == ("e1", "e2")`

#### Scenario: Reject monetary or invalid control actions while frozen
- **GIVEN** a `FROZEN` ledger with `held_cents == 500`
- **WHEN** an unseen `RELEASE`, `REFUND`, or `FREEZE` event is applied
- **THEN** the system raises `ValueError`

#### Scenario: Reject non-zero amount on freeze or unfreeze
- **GIVEN** a `FUNDED` ledger (for `FREEZE`) or a `FROZEN` ledger (for `UNFREEZE`)
- **WHEN** an unseen `FREEZE` or `UNFREEZE` event with `amount_cents == 1` is applied
- **THEN** the system raises `ValueError`

#### Scenario: Reject out-of-bounds release or refund amounts
- **GIVEN** a `FUNDED` ledger with `held_cents == 500`
- **WHEN** an unseen `RELEASE` or `REFUND` event with `amount_cents == 0` or `amount_cents == 501` is applied
- **THEN** the system raises `ValueError`

#### Scenario: Duplicate event_id is idempotent across all states including CLOSED
- **GIVEN** a ledger where event `e1` (`RELEASE` of `500` on a `500` principal) has already transitioned the ledger to `CLOSED`
- **WHEN** `apply_escrow_event(ledger, e1)` is called again with the same `event_id` (`"e1"`)
- **THEN** the system returns `ledger` unchanged with `state == EscrowState.CLOSED`, `held_cents == 0`, `released_cents == 500`, and `applied_event_ids == ("e1",)`

#### Scenario: Reject unseen event in CLOSED state
- **GIVEN** a `CLOSED` ledger with `applied_event_ids == ("e1",)`
- **WHEN** an unseen event `e2` (of any `ActionKind`) is applied
- **THEN** the system raises `ValueError`

#### Scenario: Batch reconciliation with duplicate events and mixed transitions
- **GIVEN** `principal_cents == 1000` and events `(FREEZE e1, FREEZE e1 [dup], UNFREEZE e2, RELEASE e3 400, RELEASE e3 400 [dup], REFUND e4 600, REFUND e4 600 [dup])`
- **WHEN** `replay_escrow_batch(1000, events)` is invoked
- **THEN** the returned ledger has `state == EscrowState.CLOSED`, `held_cents == 0`, `released_cents == 400`, `refunded_cents == 600`, and `applied_event_ids == ("e1", "e2", "e3", "e4")`

#### Scenario: Reject unexpected fields on Pydantic contracts
- **GIVEN** input data containing an undeclared field (e.g., `extra_field="x"`)
- **WHEN** constructing `EscrowEvent` or `EscrowLedger`
- **THEN** Pydantic raises a `ValidationError`
