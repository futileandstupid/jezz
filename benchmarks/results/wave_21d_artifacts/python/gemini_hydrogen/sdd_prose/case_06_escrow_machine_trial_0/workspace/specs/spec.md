# Specification: Escrow Finite State Machine (`escrow_fsm`)

## 1. Overview

This specification defines a deterministic, idempotent, integer-cent Escrow Finite State Machine (`escrow_fsm`) targeting Python 3.14. It models escrow lifecycle states (`FUNDED`, `FROZEN`, `CLOSED`), validated events (`RELEASE`, `REFUND`, `FREEZE`, `UNFREEZE`), immutable/validated Pydantic data contracts, pure state transitions, and batch reconciliation.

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

def replay_escrow_batch(principal_cents: int, events: tuple[EscrowEvent, ...]) -> EscrowLedger: ...
```

---

## 3. Persona User Stories

### Story 1: Opening an Escrow Ledger
**As a** settlement service,  
**I want** to open a new escrow ledger with a strictly positive integer `principal_cents`,  
**so that** funds are tracked in exact integer cents starting in the `FUNDED` state with full conservation of principal.

### Story 2: Releasing and Refunding Held Funds
**As a** payment orchestrator,  
**I want** to apply `RELEASE` and `REFUND` events against a `FUNDED` escrow ledger,  
**so that** partial or full payouts and refunds are accurately accounted for and the escrow automatically transitions to `CLOSED` when `held_cents` reaches `0`.

### Story 3: Freezing and Unfreezing an Escrow
**As a** compliance and risk officer,  
**I want** to `FREEZE` a `FUNDED` escrow and later `UNFREEZE` a `FROZEN` escrow using zero-amount control events,  
**so that** disbursements are blocked during a dispute without altering held balances.

### Story 4: Idempotent Event Application and Batch Reconciliation
**As a** ledger reconciler,  
**I want** duplicate `event_id`s to be safely ignored in any state and event batches to replay deterministically from an initial principal,  
**so that** message retries and batch replays never double-apply financial mutations.

---

## 4. EARS Requirements

### Data Contracts & Invariants
- **REQ-01 (Integer Cent Conservation):** THE SYSTEM SHALL use exact integer arithmetic (`int`) for all monetary amounts and maintain the invariant `held_cents + released_cents + refunded_cents == principal_cents` across every valid `EscrowLedger`.
- **REQ-02 (Strict Schema Validation):** WHEN constructing `EscrowEvent` or `EscrowLedger` with unexpected fields, non-positive `principal_cents` (`<= 0`), negative `amount_cents` (`< 0`), or negative ledger balances, THE SYSTEM SHALL reject the input with a validation error.
- **REQ-03 (Non-Empty Event ID):** WHEN `EscrowEvent.event_id` is empty or whitespace-only, THE SYSTEM SHALL reject the event.

### Escrow Opening
- **REQ-04 (Open Escrow):** WHEN `open_escrow(principal_cents)` is called with `principal_cents >= 1`, THE SYSTEM SHALL return an `EscrowLedger` with `principal_cents=principal_cents`, `held_cents=principal_cents`, `released_cents=0`, `refunded_cents=0`, `state=EscrowState.FUNDED`, and `applied_event_ids=()`.
- **REQ-05 (Invalid Principal):** WHEN `open_escrow(principal_cents)` is called with `principal_cents < 1`, THE SYSTEM SHALL raise `ValueError`.

### Idempotency & Terminal State
- **REQ-06 (Idempotent Duplicate Handling):** WHEN `apply_escrow_event(ledger, event)` is called and `event.event_id` is already present in `ledger.applied_event_ids` in any `EscrowState` (`FUNDED`, `FROZEN`, or `CLOSED`), THE SYSTEM SHALL return `ledger` unchanged.
- **REQ-07 (Closed State Rejection):** WHEN `apply_escrow_event(ledger, event)` is called on a ledger with `state == EscrowState.CLOSED` and `event.event_id` is not in `ledger.applied_event_ids`, THE SYSTEM SHALL raise `ValueError`.

### State Transitions
- **REQ-08 (Freeze):** WHEN `apply_escrow_event(ledger, event)` receives an unseen `ActionKind.FREEZE` event, IF `ledger.state == EscrowState.FUNDED` AND `event.amount_cents == 0`, THE SYSTEM SHALL return a new `EscrowLedger` with `state=EscrowState.FROZEN`, unchanged balances, and `event.event_id` appended to `applied_event_ids`; OTHERWISE THE SYSTEM SHALL raise `ValueError`.
- **REQ-09 (Unfreeze):** WHEN `apply_escrow_event(ledger, event)` receives an unseen `ActionKind.UNFREEZE` event, IF `ledger.state == EscrowState.FROZEN` AND `event.amount_cents == 0`, THE SYSTEM SHALL return a new `EscrowLedger` with `state=EscrowState.FUNDED`, unchanged balances, and `event.event_id` appended to `applied_event_ids`; OTHERWISE THE SYSTEM SHALL raise `ValueError`.
- **REQ-10 (Release):** WHEN `apply_escrow_event(ledger, event)` receives an unseen `ActionKind.RELEASE` event, IF `ledger.state == EscrowState.FUNDED` AND `1 <= event.amount_cents <= ledger.held_cents`, THE SYSTEM SHALL return a new `EscrowLedger` with `held_cents = ledger.held_cents - event.amount_cents`, `released_cents = ledger.released_cents + event.amount_cents`, `event.event_id` appended to `applied_event_ids`, and `state = EscrowState.CLOSED` if the new `held_cents == 0` else `EscrowState.FUNDED`; OTHERWISE THE SYSTEM SHALL raise `ValueError`.
- **REQ-11 (Refund):** WHEN `apply_escrow_event(ledger, event)` receives an unseen `ActionKind.REFUND` event, IF `ledger.state == EscrowState.FUNDED` AND `1 <= event.amount_cents <= ledger.held_cents`, THE SYSTEM SHALL return a new `EscrowLedger` with `held_cents = ledger.held_cents - event.amount_cents`, `refunded_cents = ledger.refunded_cents + event.amount_cents`, `event.event_id` appended to `applied_event_ids`, and `state = EscrowState.CLOSED` if the new `held_cents == 0` else `EscrowState.FUNDED`; OTHERWISE THE SYSTEM SHALL raise `ValueError`.

### Batch Reconciliation
- **REQ-12 (Replay Batch):** WHEN `replay_escrow_batch(principal_cents, events)` is called, THE SYSTEM SHALL open an escrow via `open_escrow(principal_cents)` and sequentially apply each `EscrowEvent` in `events` via `apply_escrow_event`, returning the resulting `EscrowLedger`.

---

## 5. Acceptance Scenarios

#### Scenario: Opening a valid escrow ledger
- **GIVEN** `principal_cents = 10000`
- **WHEN** `open_escrow(10000)` is called
- **THEN** it returns an `EscrowLedger` with `state=EscrowState.FUNDED`, `held_cents=10000`, `released_cents=0`, `refunded_cents=0`, and `applied_event_ids=()`.

#### Scenario: Opening an escrow with non-positive principal fails
- **GIVEN** `principal_cents = 0` or `principal_cents = -50`
- **WHEN** `open_escrow(principal_cents)` is called
- **THEN** `ValueError` is raised.

#### Scenario: Partial release keeps escrow funded
- **GIVEN** a `FUNDED` ledger with `principal_cents=1000`, `held_cents=1000`, `released_cents=0`
- **WHEN** `apply_escrow_event` is called with `EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=400)`
- **THEN** the returned ledger has `held_cents=600`, `released_cents=400`, `refunded_cents=0`, `state=EscrowState.FUNDED`, and `applied_event_ids=("e1",)`.

#### Scenario: Full release or final refund transitions escrow to closed
- **GIVEN** a `FUNDED` ledger with `principal_cents=1000`, `held_cents=600`, `released_cents=400`, `applied_event_ids=("e1",)`
- **WHEN** `apply_escrow_event` is called with `EscrowEvent(event_id="e2", action=ActionKind.REFUND, amount_cents=600)`
- **THEN** the returned ledger has `held_cents=0`, `released_cents=400`, `refunded_cents=600`, `state=EscrowState.CLOSED`, and `applied_event_ids=("e1", "e2")`.

#### Scenario: Over-release or zero-amount release is rejected
- **GIVEN** a `FUNDED` ledger with `held_cents=500`
- **WHEN** `apply_escrow_event` is called with `ActionKind.RELEASE` and `amount_cents=501` or `amount_cents=0`
- **THEN** `ValueError` is raised.

#### Scenario: Freeze and unfreeze cycle
- **GIVEN** a `FUNDED` ledger with `held_cents=1000`
- **WHEN** `ActionKind.FREEZE` (`amount_cents=0`, `event_id="f1"`) is applied, followed by `ActionKind.UNFREEZE` (`amount_cents=0`, `event_id="u1"`)
- **THEN** the ledger transitions to `EscrowState.FROZEN` after `f1` and back to `EscrowState.FUNDED` after `u1`, with `held_cents=1000` unchanged and `applied_event_ids=("f1", "u1")`.

#### Scenario: Freeze or unfreeze with non-zero amount or invalid state fails
- **GIVEN** a `FUNDED` ledger
- **WHEN** `ActionKind.FREEZE` is applied with `amount_cents=10`, OR `ActionKind.UNFREEZE` is applied while `FUNDED`, OR `ActionKind.RELEASE` is applied while `FROZEN`
- **THEN** `ValueError` is raised.

#### Scenario: Duplicate event_id is idempotent in any state including CLOSED
- **GIVEN** a `CLOSED` ledger with `applied_event_ids=("e1", "e2")`
- **WHEN** `apply_escrow_event` is called with a duplicate `event_id="e1"` (even with any action/amount)
- **THEN** the exact `ledger` is returned unchanged without raising an error.

#### Scenario: Unseen event on CLOSED ledger is rejected
- **GIVEN** a `CLOSED` ledger with `applied_event_ids=("e1",)`
- **WHEN** `apply_escrow_event` is called with an unseen `event_id="e_new"`
- **THEN** `ValueError` is raised.

#### Scenario: Batch replay reconciles events with duplicates deterministically
- **GIVEN** `principal_cents=1000` and `events=(e1_release_300, e1_release_300_dup, e2_freeze, e3_unfreeze, e4_refund_700)`
- **WHEN** `replay_escrow_batch(1000, events)` is called
- **THEN** it returns a `CLOSED` ledger with `held_cents=0`, `released_cents=300`, `refunded_cents=700`, and `applied_event_ids=("e1", "e2", "e3", "e4")`.
