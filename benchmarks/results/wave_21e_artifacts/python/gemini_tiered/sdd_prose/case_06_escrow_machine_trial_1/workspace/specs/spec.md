# Specification: Escrow Finite State Machine (`escrow_fsm`)

## 1. Overview

The `escrow_fsm` package implements a deterministic, idempotent, integer-exact escrow finite state machine (FSM) and batch reconciler targeting Python 3.14. It enforces strict monetary conservation in integer cents using Pydantic v2 models (`pydantic.BaseModel`) and `enum.StrEnum`, rejects unexpected or malformed input payloads, and raises descriptive `ValueError` exceptions on invalid state transitions or invariant violations.

### Target Files
- `src/escrow_fsm/contracts.py`
- `src/escrow_fsm/transitions.py`
- `src/escrow_fsm/reconciler.py`
- `tests/test_escrow_fsm.py`

---

## 2. Public API & Module Signatures

### 2.1 `src/escrow_fsm/contracts.py`

```python
from enum import StrEnum
from pydantic import BaseModel, ConfigDict, Field

class EscrowState(StrEnum):
    FUNDED = 'funded'
    FROZEN = 'frozen'
    CLOSED = 'closed'

class ActionKind(StrEnum):
    RELEASE = 'release'
    REFUND = 'refund'
    FREEZE = 'freeze'
    UNFREEZE = 'unfreeze'

class EscrowEvent(BaseModel):
    model_config = ConfigDict(frozen=True, extra='forbid')
    event_id: str = Field(min_length=1)
    action: ActionKind
    amount_cents: int = Field(default=0, ge=0)

class EscrowLedger(BaseModel):
    model_config = ConfigDict(frozen=True, extra='forbid')
    principal_cents: int = Field(gt=0)
    held_cents: int = Field(ge=0)
    released_cents: int = Field(ge=0)
    refunded_cents: int = Field(ge=0)
    state: EscrowState
    applied_event_ids: tuple[str, ...] = ()
```

### 2.2 `src/escrow_fsm/transitions.py`

```python
from escrow_fsm.contracts import EscrowEvent, EscrowLedger

def open_escrow(principal_cents: int) -> EscrowLedger: ...
def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger: ...
```

### 2.3 `src/escrow_fsm/reconciler.py`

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
**As a** settlement platform engineer,  
**I want** to initialize an `EscrowLedger` with a strictly positive integer `principal_cents`,  
**so that** newly funded escrow accounts start in the `FUNDED` state with all funds accounted for in `held_cents` and zero released or refunded cents.

### US-2: Execute Valid State Transitions with Exact Cent Conservation
**As a** payments operations specialist,  
**I want** to apply `FREEZE`, `UNFREEZE`, `RELEASE`, and `REFUND` events to an `EscrowLedger`,  
**so that** disputes can halt disbursements, valid partial or full disbursements update balances with exact integer arithmetic, and accounts close automatically when `held_cents` reaches zero.

### US-3: Guarantee Idempotent Event Application
**As a** distributed systems engineer,  
**I want** duplicate `event_id` values to be ignored in any escrow state (including `CLOSED`),  
**so that** at-least-once message delivery and retries never double-spend, corrupt balances, or fail spuriously.

### US-4: Reject Invalid Transitions and Malformed Inputs
**As a** compliance auditor,  
**I want** invalid state transitions, out-of-range amounts, unexpected JSON fields, and unseen events on `CLOSED` ledgers to raise descriptive `ValueError` exceptions,  
**so that** ledger integrity cannot be silently compromised.

### US-5: Deterministically Replay Event Batches
**As a** financial reconciliation engineer,  
**I want** to replay an ordered `tuple[EscrowEvent, ...]` from an initial `principal_cents` via `replay_escrow_batch`,  
**so that** I can reconstruct and verify the final `EscrowLedger` state deterministically.

---

## 4. EARS Requirements

### 4.1 Contracts & Data Modeling (`src/escrow_fsm/contracts.py`)
- **REQ-01 (Enumerations):** THE SYSTEM SHALL define `EscrowState(StrEnum)` with members `FUNDED = 'funded'`, `FROZEN = 'frozen'`, `CLOSED = 'closed'`, and `ActionKind(StrEnum)` with members `RELEASE = 'release'`, `REFUND = 'refund'`, `FREEZE = 'freeze'`, `UNFREEZE = 'unfreeze'`.
- **REQ-02 (Event Validation):** WHEN an `EscrowEvent` is constructed, THE SYSTEM SHALL require a non-empty `event_id: str`, a valid `action: ActionKind`, and an integer `amount_cents: int = 0` with `amount_cents >= 0`, and SHALL reject unexpected extra fields or non-integer/boolean monetary values.
- **REQ-03 (Ledger Validation & Conservation):** WHEN an `EscrowLedger` is constructed, THE SYSTEM SHALL require `principal_cents > 0`, `held_cents >= 0`, `released_cents >= 0`, `refunded_cents >= 0`, a valid `state: EscrowState`, and `applied_event_ids: tuple[str, ...] = ()`, and SHALL enforce the conservation invariant `held_cents + released_cents + refunded_cents == principal_cents` using exact integer arithmetic.
- **REQ-04 (Closed State Consistency):** WHEN an `EscrowLedger` has `state == EscrowState.CLOSED`, THE SYSTEM SHALL require `held_cents == 0`; WHEN `state != EscrowState.CLOSED`, THE SYSTEM SHALL require `held_cents > 0`.

### 4.2 Opening an Escrow (`src/escrow_fsm/transitions.py`)
- **REQ-05 (Open Escrow):** WHEN `open_escrow(principal_cents)` is called with an integer `principal_cents >= 1`, THE SYSTEM SHALL return an `EscrowLedger` with `principal_cents=principal_cents`, `held_cents=principal_cents`, `released_cents=0`, `refunded_cents=0`, `state=EscrowState.FUNDED`, and `applied_event_ids=()`.
- **REQ-06 (Invalid Principal):** IF `open_escrow(principal_cents)` is called with `principal_cents < 1` or a non-integer/boolean value, THEN THE SYSTEM SHALL raise a descriptive `ValueError`.

### 4.3 Event Transitions (`src/escrow_fsm/transitions.py`)
- **REQ-07 (Idempotency):** WHEN `apply_escrow_event(ledger, event)` is called and `event.event_id` is already present in `ledger.applied_event_ids` in any state (`FUNDED`, `FROZEN`, or `CLOSED`), THE SYSTEM SHALL return `ledger` unchanged without raising an error.
- **REQ-08 (Closed State Rejection):** WHEN `apply_escrow_event(ledger, event)` is called with an unseen `event.event_id` and `ledger.state == EscrowState.CLOSED`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-09 (Freeze Transition):** WHEN `apply_escrow_event(ledger, event)` receives an unseen `ActionKind.FREEZE` event, IF `ledger.state == EscrowState.FUNDED` and `event.amount_cents == 0`, THEN THE SYSTEM SHALL return a new `EscrowLedger` with `state=EscrowState.FROZEN`, unchanged balances, and `event.event_id` appended to `applied_event_ids`; OTHERWISE THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-10 (Unfreeze Transition):** WHEN `apply_escrow_event(ledger, event)` receives an unseen `ActionKind.UNFREEZE` event, IF `ledger.state == EscrowState.FROZEN` and `event.amount_cents == 0`, THEN THE SYSTEM SHALL return a new `EscrowLedger` with `state=EscrowState.FUNDED`, unchanged balances, and `event.event_id` appended to `applied_event_ids`; OTHERWISE THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-11 (Release Transition):** WHEN `apply_escrow_event(ledger, event)` receives an unseen `ActionKind.RELEASE` event, IF `ledger.state == EscrowState.FUNDED` and `1 <= event.amount_cents <= ledger.held_cents`, THEN THE SYSTEM SHALL return a new `EscrowLedger` with `held_cents = ledger.held_cents - event.amount_cents`, `released_cents = ledger.released_cents + event.amount_cents`, `state = EscrowState.CLOSED` if the new `held_cents == 0` else `EscrowState.FUNDED`, and `event.event_id` appended to `applied_event_ids`; OTHERWISE THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-12 (Refund Transition):** WHEN `apply_escrow_event(ledger, event)` receives an unseen `ActionKind.REFUND` event, IF `ledger.state == EscrowState.FUNDED` and `1 <= event.amount_cents <= ledger.held_cents`, THEN THE SYSTEM SHALL return a new `EscrowLedger` with `held_cents = ledger.held_cents - event.amount_cents`, `refunded_cents = ledger.refunded_cents + event.amount_cents`, `state = EscrowState.CLOSED` if the new `held_cents == 0` else `EscrowState.FUNDED`, and `event.event_id` appended to `applied_event_ids`; OTHERWISE THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-13 (Dispatch Architecture):** THE SYSTEM SHALL dispatch `(state, action)` transitions using a cohesive lookup table rather than a long `if/elif` chain.

### 4.4 Batch Reconciliation (`src/escrow_fsm/reconciler.py`)
- **REQ-14 (Batch Replay):** WHEN `replay_escrow_batch(principal_cents, events)` is called, THE SYSTEM SHALL initialize the ledger via `open_escrow(principal_cents)` and sequentially fold each event in `events` via `apply_escrow_event`, returning the resulting `EscrowLedger`.
- **REQ-15 (Empty Batch):** WHEN `replay_escrow_batch(principal_cents, ())` is called with an empty tuple, THE SYSTEM SHALL return the freshly opened `FUNDED` `EscrowLedger`.
- **REQ-16 (Batch Error Propagation):** IF any event in `events` is invalid for the current ledger state during `replay_escrow_batch`, THEN THE SYSTEM SHALL propagate the descriptive `ValueError` immediately without swallowing it.

---

## 5. Acceptance Scenarios

#### Scenario: Open a valid escrow ledger
- **GIVEN** a valid `principal_cents` of `10000`
- **WHEN** `open_escrow(10000)` is invoked
- **THEN** it returns an `EscrowLedger` with `principal_cents == 10000`, `held_cents == 10000`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState.FUNDED`, and `applied_event_ids == ()`

#### Scenario: Reject non-positive principal when opening escrow
- **GIVEN** an invalid `principal_cents` of `0` or `-500`
- **WHEN** `open_escrow(principal_cents)` is invoked
- **THEN** the system raises `ValueError`

#### Scenario: Partial release keeps escrow funded and conserves cents
- **GIVEN** a `FUNDED` ledger with `principal_cents == 1000` and `held_cents == 1000`
- **WHEN** `apply_escrow_event` is called with `EscrowEvent(event_id='e1', action=ActionKind.RELEASE, amount_cents=400)`
- **THEN** the returned ledger has `held_cents == 600`, `released_cents == 400`, `refunded_cents == 0`, `state == EscrowState.FUNDED`, and `applied_event_ids == ('e1',)`

#### Scenario: Final release or refund closes escrow automatically
- **GIVEN** a `FUNDED` ledger with `principal_cents == 1000`, `held_cents == 600`, `released_cents == 400`, `applied_event_ids == ('e1',)`
- **WHEN** `apply_escrow_event` is called with `EscrowEvent(event_id='e2', action=ActionKind.REFUND, amount_cents=600)`
- **THEN** the returned ledger has `held_cents == 0`, `released_cents == 400`, `refunded_cents == 600`, `state == EscrowState.CLOSED`, and `applied_event_ids == ('e1', 'e2')`

#### Scenario: Freeze and unfreeze cycle
- **GIVEN** a `FUNDED` ledger with `held_cents == 500`
- **WHEN** a `FREEZE` event (`amount_cents=0`, `event_id='f1'`) is applied followed by an `UNFREEZE` event (`amount_cents=0`, `event_id='u1'`)
- **THEN** the intermediate ledger has `state == EscrowState.FROZEN` and `applied_event_ids == ('f1',)`, and the final ledger has `state == EscrowState.FUNDED`, `held_cents == 500`, and `applied_event_ids == ('f1', 'u1')`

#### Scenario: Reject disbursement while frozen
- **GIVEN** a `FROZEN` ledger with `held_cents == 500`
- **WHEN** `apply_escrow_event` is called with an unseen `RELEASE` or `REFUND` event
- **THEN** the system raises `ValueError`

#### Scenario: Reject freeze or unfreeze with non-zero amount
- **GIVEN** a `FUNDED` ledger (for `FREEZE`) or `FROZEN` ledger (for `UNFREEZE`)
- **WHEN** `apply_escrow_event` is called with an unseen `FREEZE` or `UNFREEZE` event having `amount_cents == 100`
- **THEN** the system raises `ValueError`

#### Scenario: Reject release or refund with zero or excessive amount
- **GIVEN** a `FUNDED` ledger with `held_cents == 500`
- **WHEN** `apply_escrow_event` is called with an unseen `RELEASE` or `REFUND` event having `amount_cents == 0` or `amount_cents == 501`
- **THEN** the system raises `ValueError`

#### Scenario: Duplicate event_id is idempotent in any state including CLOSED
- **GIVEN** a ledger in `FUNDED`, `FROZEN`, or `CLOSED` state whose `applied_event_ids` already contains `'e1'`
- **WHEN** `apply_escrow_event` is called with an event whose `event_id == 'e1'`
- **THEN** the system returns the exact `ledger` unchanged without error

#### Scenario: Reject unseen event on a CLOSED ledger
- **GIVEN** a `CLOSED` ledger with `applied_event_ids == ('e1',)`
- **WHEN** `apply_escrow_event` is called with an unseen `event_id == 'e2'` for any `ActionKind`
- **THEN** the system raises `ValueError`

#### Scenario: Reject unexpected extra fields on contract models
- **GIVEN** a payload dict containing an unknown key such as `{'event_id': 'e1', 'action': 'freeze', 'extra_field': 1}`
- **WHEN** `EscrowEvent.model_validate(payload)` is invoked
- **THEN** Pydantic raises a `ValidationError` (subclass of `ValueError`)

#### Scenario: Batch replay with mixed actions and duplicate events
- **GIVEN** `principal_cents == 1000` and `events` containing `FREEZE('e1')`, `FREEZE('e1')` (duplicate), `UNFREEZE('e2')`, `RELEASE('e3', 300)`, `RELEASE('e3', 300)` (duplicate), `REFUND('e4', 700)`, and `REFUND('e4', 700)` (duplicate on `CLOSED`)
- **WHEN** `replay_escrow_batch(1000, events)` is invoked
- **THEN** it returns a `CLOSED` `EscrowLedger` with `held_cents == 0`, `released_cents == 300`, `refunded_cents == 700`, and `applied_event_ids == ('e1', 'e2', 'e3', 'e4')`
