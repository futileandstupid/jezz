# Specification: Escrow Finite State Machine (`escrow_fsm`)

## 1. Overview

The `escrow_fsm` package implements a deterministic, idempotent finite state machine (FSM) and batch reconciler for managing monetary escrow accounts using exact integer cent arithmetic in Python 3.14.

### Target Files
- `src/escrow_fsm/contracts.py`
- `src/escrow_fsm/transitions.py`
- `src/escrow_fsm/reconciler.py`
- `tests/test_escrow_fsm.py`

### Architectural & Governance Constraints
- **Target Runtime**: Python 3.14 with explicit type annotations on all public functions, methods, and model fields.
- **Data Modeling**: Structured records use `pydantic.BaseModel` (with unexpected fields rejected via `extra="forbid"` and immutable instances via `frozen=True`), and state/action enumerations use `enum.StrEnum`.
- **Exact Integer Arithmetic**: All monetary values are represented in integer cents (`int`). Floating-point arithmetic (`float`) is strictly prohibited; total cents are strictly conserved (`held_cents + released_cents + refunded_cents == principal_cents`).
- **Fault Handling**: Invalid inputs, out-of-range amounts, and illegal state transitions raise descriptive `ValueError` exceptions without silently swallowing errors.
- **Clean Control Flow**: State-transition dispatch prefers structured lookup/dispatch tables over long `if/elif` chains.

---

## 2. Public API & Data Contracts

### 2.1 `src/escrow_fsm/contracts.py`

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

    event_id: str  # Non-empty identifier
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

**Model Invariants:**
- `EscrowEvent`: `event_id` must be a non-empty string; `amount_cents` must be an integer `>= 0` (rejecting floats/booleans); unknown fields are rejected.
- `EscrowLedger`: `principal_cents > 0`; `held_cents >= 0`; `released_cents >= 0`; `refunded_cents >= 0`; strict conservation invariant `held_cents + released_cents + refunded_cents == principal_cents`; state invariant (`state == EscrowState.CLOSED` if and only if `held_cents == 0`); unknown fields are rejected.

### 2.2 `src/escrow_fsm/transitions.py`

```python
def open_escrow(principal_cents: int) -> EscrowLedger: ...

def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger: ...
```

### 2.3 `src/escrow_fsm/reconciler.py`

```python
def replay_escrow_batch(
    principal_cents: int,
    events: tuple[EscrowEvent, ...],
) -> EscrowLedger: ...
```

---

## 3. User Stories

### US-1: Open a Funded Escrow Ledger
**As a** payments platform engineer,  
**I want** to initialize a new escrow ledger with a strictly positive integer principal in cents,  
**so that** funds start in the `FUNDED` state with zero released and zero refunded cents and guaranteed cent conservation.

### US-2: Freeze and Unfreeze Escrow Funds
**As a** compliance and risk officer,  
**I want** to freeze a `FUNDED` escrow account (blocking disbursements) and later unfreeze a `FROZEN` account back to `FUNDED`,  
**so that** disputed funds are held safely without altering balances until the dispute is resolved.

### US-3: Release and Refund Funds with Automatic Closure
**As a** marketplace settlement service,  
**I want** to release or refund partial or full held amounts from a `FUNDED` escrow ledger,  
**so that** payouts and refunds are tracked accurately in integer cents and the escrow transitions automatically to `CLOSED` as soon as `held_cents` reaches `0`.

### US-4: Idempotent Event Application
**As a** distributed event consumer,  
**I want** duplicate `event_id` deliveries to return the current ledger unchanged in any state (including `FROZEN` and `CLOSED`),  
**so that** at-least-once message delivery never double-spends funds or causes spurious transition errors.

### US-5: Deterministic Batch Reconciliation
**As a** financial reconciliation job,  
**I want** to replay an ordered tuple of `EscrowEvent` records against an initial `principal_cents` value,  
**so that** I can deterministically reconstruct the authoritative `EscrowLedger` state from an event log.

---

## 4. Functional Requirements (EARS)

### 4.1 Contracts & Validation
- **REQ-01**: WHEN an `EscrowEvent` is constructed with an empty or whitespace-only `event_id`, a negative `amount_cents`, a non-integer `amount_cents` (such as a `float` or `bool`), or any unexpected field, THE SYSTEM SHALL reject construction with a validation `ValueError`.
- **REQ-02**: WHEN an `EscrowLedger` is constructed with `principal_cents <= 0`, any negative balance field, `held_cents + released_cents + refunded_cents != principal_cents`, an inconsistent `state` relative to `held_cents == 0`, or any unexpected field, THE SYSTEM SHALL reject construction with a validation `ValueError`.

### 4.2 Opening an Escrow (`open_escrow`)
- **REQ-03**: WHEN `open_escrow(principal_cents)` is called with an integer `principal_cents >= 1`, THE SYSTEM SHALL return an `EscrowLedger` with `principal_cents=principal_cents`, `held_cents=principal_cents`, `released_cents=0`, `refunded_cents=0`, `state=EscrowState.FUNDED`, and `applied_event_ids=()`.
- **REQ-04**: WHEN `open_escrow(principal_cents)` is called with `principal_cents < 1` or a non-integer (including `bool` or `float`), THE SYSTEM SHALL raise a descriptive `ValueError`.

### 4.3 Idempotency & Terminal State (`apply_escrow_event`)
- **REQ-05**: WHEN `apply_escrow_event(ledger, event)` receives an `event` whose `event.event_id` is already present in `ledger.applied_event_ids`, regardless of whether `ledger.state` is `FUNDED`, `FROZEN`, or `CLOSED`, THE SYSTEM SHALL return `ledger` unchanged without raising an error.
- **REQ-06**: WHILE `ledger.state` is `EscrowState.CLOSED`, WHEN `apply_escrow_event(ledger, event)` receives an unseen `event.event_id`, THE SYSTEM SHALL raise a descriptive `ValueError`.

### 4.4 Freeze & Unfreeze Transitions (`apply_escrow_event`)
- **REQ-07**: WHEN `apply_escrow_event(ledger, event)` receives an unseen `ActionKind.FREEZE` event with `ledger.state == EscrowState.FUNDED` and `event.amount_cents == 0`, THE SYSTEM SHALL return a new `EscrowLedger` with `state=EscrowState.FROZEN`, unchanged cent balances, and `event.event_id` appended to `applied_event_ids`.
- **REQ-08**: WHEN `apply_escrow_event(ledger, event)` receives an unseen `ActionKind.FREEZE` event while `ledger.state != EscrowState.FUNDED` OR `event.amount_cents != 0`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-09**: WHEN `apply_escrow_event(ledger, event)` receives an unseen `ActionKind.UNFREEZE` event with `ledger.state == EscrowState.FROZEN` and `event.amount_cents == 0`, THE SYSTEM SHALL return a new `EscrowLedger` with `state=EscrowState.FUNDED`, unchanged cent balances, and `event.event_id` appended to `applied_event_ids`.
- **REQ-10**: WHEN `apply_escrow_event(ledger, event)` receives an unseen `ActionKind.UNFREEZE` event while `ledger.state != EscrowState.FROZEN` OR `event.amount_cents != 0`, THE SYSTEM SHALL raise a descriptive `ValueError`.

### 4.5 Release & Refund Transitions (`apply_escrow_event`)
- **REQ-11**: WHEN `apply_escrow_event(ledger, event)` receives an unseen `ActionKind.RELEASE` event with `ledger.state == EscrowState.FUNDED` and `1 <= event.amount_cents <= ledger.held_cents`, THE SYSTEM SHALL return a new `EscrowLedger` with `held_cents = ledger.held_cents - event.amount_cents`, `released_cents = ledger.released_cents + event.amount_cents`, `refunded_cents = ledger.refunded_cents`, `state = EscrowState.CLOSED` if the new `held_cents == 0` else `EscrowState.FUNDED`, and `event.event_id` appended to `applied_event_ids`.
- **REQ-12**: WHEN `apply_escrow_event(ledger, event)` receives an unseen `ActionKind.REFUND` event with `ledger.state == EscrowState.FUNDED` and `1 <= event.amount_cents <= ledger.held_cents`, THE SYSTEM SHALL return a new `EscrowLedger` with `held_cents = ledger.held_cents - event.amount_cents`, `released_cents = ledger.released_cents`, `refunded_cents = ledger.refunded_cents + event.amount_cents`, `state = EscrowState.CLOSED` if the new `held_cents == 0` else `EscrowState.FUNDED`, and `event.event_id` appended to `applied_event_ids`.
- **REQ-13**: WHEN `apply_escrow_event(ledger, event)` receives an unseen `ActionKind.RELEASE` or `ActionKind.REFUND` event while `ledger.state != EscrowState.FUNDED`, OR `event.amount_cents < 1`, OR `event.amount_cents > ledger.held_cents`, THE SYSTEM SHALL raise a descriptive `ValueError`.

### 4.6 Batch Reconciliation (`replay_escrow_batch`)
- **REQ-14**: WHEN `replay_escrow_batch(principal_cents, events)` is called with a valid `principal_cents >= 1` and an ordered tuple of `EscrowEvent` objects, THE SYSTEM SHALL initialize the ledger via `open_escrow(principal_cents)`, apply each event sequentially in order via `apply_escrow_event`, and return the resulting `EscrowLedger`.
- **REQ-15**: WHEN `replay_escrow_batch(principal_cents, ())` is called with an empty tuple of events, THE SYSTEM SHALL return the initial `FUNDED` `EscrowLedger` with `applied_event_ids=()`.
- **REQ-16**: WHEN any event in `events` triggers an illegal transition during `replay_escrow_batch`, THE SYSTEM SHALL propagate the `ValueError` without swallowing it.

---

## 5. Acceptance Scenarios

#### Scenario: Open a valid escrow ledger
- **GIVEN** `principal_cents = 10000`
- **WHEN** `open_escrow(10000)` is called
- **THEN** it returns an `EscrowLedger` with `principal_cents=10000`, `held_cents=10000`, `released_cents=0`, `refunded_cents=0`, `state=EscrowState.FUNDED`, and `applied_event_ids=()`.

#### Scenario: Reject non-positive principal on open
- **GIVEN** `principal_cents = 0` or `principal_cents = -500`
- **WHEN** `open_escrow(principal_cents)` is called
- **THEN** it raises a `ValueError`.

#### Scenario: Freeze and unfreeze a funded escrow
- **GIVEN** a `FUNDED` ledger with `held_cents = 5000`
- **WHEN** an event `EscrowEvent(event_id="ev-1", action=ActionKind.FREEZE, amount_cents=0)` is applied, followed by `EscrowEvent(event_id="ev-2", action=ActionKind.UNFREEZE, amount_cents=0)`
- **THEN** after `ev-1`, `state == EscrowState.FROZEN`, `held_cents == 5000`, and `applied_event_ids == ("ev-1",)`; after `ev-2`, `state == EscrowState.FUNDED`, `held_cents == 5000`, and `applied_event_ids == ("ev-1", "ev-2")`.

#### Scenario: Reject freeze or unfreeze with non-zero amount or invalid state
- **GIVEN** a `FUNDED` ledger with `held_cents = 5000`
- **WHEN** `FREEZE` is applied with `amount_cents = 100`, OR `UNFREEZE` is applied while `state == EscrowState.FUNDED`, OR `FREEZE` is applied while `state == EscrowState.FROZEN`
- **THEN** `apply_escrow_event` raises a `ValueError`.

#### Scenario: Partial release and partial refund closing the escrow
- **GIVEN** a `FUNDED` ledger with `principal_cents = 10000`, `held_cents = 10000`
- **WHEN** `RELEASE` of `6000` (`ev-1`) is applied, followed by `REFUND` of `4000` (`ev-2`)
- **THEN** after `ev-1`, `held_cents == 4000`, `released_cents == 6000`, `refunded_cents == 0`, `state == EscrowState.FUNDED`; after `ev-2`, `held_cents == 0`, `released_cents == 6000`, `refunded_cents == 4000`, `state == EscrowState.CLOSED`, and `applied_event_ids == ("ev-1", "ev-2")`.

#### Scenario: Reject release or refund when frozen, zero amount, or exceeding held_cents
- **GIVEN** a `FUNDED` ledger with `held_cents = 2000` (or a `FROZEN` ledger with `held_cents = 2000`)
- **WHEN** `RELEASE` or `REFUND` is applied with `amount_cents = 0`, OR `amount_cents = 2001`, OR while `state == EscrowState.FROZEN`
- **THEN** `apply_escrow_event` raises a `ValueError`.

#### Scenario: Idempotent duplicate event in FUNDED, FROZEN, and CLOSED states
- **GIVEN** a ledger whose `applied_event_ids` already contains `"ev-1"` (whether the ledger is currently `FUNDED`, `FROZEN`, or `CLOSED`)
- **WHEN** `apply_escrow_event` is called again with an `EscrowEvent` having `event_id="ev-1"`
- **THEN** `apply_escrow_event` returns the exact `ledger` unchanged without modifying balances, state, or `applied_event_ids`.

#### Scenario: Reject unseen event in CLOSED state
- **GIVEN** a `CLOSED` ledger with `held_cents = 0` and `applied_event_ids = ("ev-1",)`
- **WHEN** `apply_escrow_event` is called with any unseen `event_id="ev-2"` (for `RELEASE`, `REFUND`, `FREEZE`, or `UNFREEZE`)
- **THEN** `apply_escrow_event` raises a `ValueError`.

#### Scenario: Replay a batch of events including duplicates
- **GIVEN** `principal_cents = 1000` and `events = (FREEZE ev-1, FREEZE ev-1, UNFREEZE ev-2, RELEASE 400 ev-3, RELEASE 400 ev-3, REFUND 600 ev-4, REFUND 600 ev-4)`
- **WHEN** `replay_escrow_batch(1000, events)` is called
- **THEN** it returns a `CLOSED` `EscrowLedger` with `principal_cents=1000`, `held_cents=0`, `released_cents=400`, `refunded_cents=600`, and `applied_event_ids=("ev-1", "ev-2", "ev-3", "ev-4")`.

#### Scenario: Reject unexpected fields on Pydantic contracts
- **GIVEN** raw input dictionary containing an unknown key such as `{"event_id": "ev-1", "action": "freeze", "amount_cents": 0, "extra_field": 1}`
- **WHEN** validating into `EscrowEvent` (or similarly for `EscrowLedger`)
- **THEN** Pydantic raises a validation `ValueError`.
