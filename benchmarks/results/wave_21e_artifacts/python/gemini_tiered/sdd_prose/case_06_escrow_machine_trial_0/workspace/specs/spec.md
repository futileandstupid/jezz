# Specification: Escrow Finite State Machine (`escrow_fsm`)

## 1. Overview

This specification defines the `escrow_fsm` Python 3.14 package, which models an escrow ledger as a deterministic, idempotent finite state machine (FSM) using exact integer cent arithmetic and Pydantic v2 data contracts. It supports opening an escrow account, applying state transitions (`RELEASE`, `REFUND`, `FREEZE`, `UNFREEZE`), enforcing conservation of principal cents, and replaying ordered batches of escrow events for reconciliation.

### Target Files

- `src/escrow_fsm/contracts.py`
- `src/escrow_fsm/transitions.py`
- `src/escrow_fsm/reconciler.py`
- `tests/test_escrow_fsm.py`

---

## 2. Public API Signatures & Data Contracts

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

**Invariants:**
- All monetary fields (`principal_cents`, `held_cents`, `released_cents`, `refunded_cents`, `amount_cents`) MUST use exact Python `int` arithmetic (never `float`).
- `principal_cents > 0`, `held_cents >= 0`, `released_cents >= 0`, `refunded_cents >= 0`.
- Conservation of funds invariant: `held_cents + released_cents + refunded_cents == principal_cents`.
- Unexpected or extra JSON/input fields MUST be rejected (`extra="forbid"`).
- `event_id` MUST be a non-empty string.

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

### US-1: Escrow Initialization
As a **Payment Operations Engineer**, I want to open a new escrow ledger with a strictly positive integer principal in cents, so that funds begin in a tracked `FUNDED` state with zero disbursements and exact cent accounting.

### US-2: Partial and Full Fund Disbursement
As a **Marketplace Settlement Service**, I want to apply `RELEASE` and `REFUND` events against a `FUNDED` escrow ledger, so that held cents are accurately transferred to released or refunded totals and the escrow automatically transitions to `CLOSED` once `held_cents` reaches zero.

### US-3: Dispute Freeze and Unfreeze
As a **Risk & Compliance Analyst**, I want to `FREEZE` a `FUNDED` escrow ledger and later `UNFREEZE` a `FROZEN` ledger using zero-amount control events, so that disbursements are halted during dispute investigations and cleanly resumed afterward.

### US-4: Idempotent Event Application
As a **Distributed Ledger Integrator**, I want duplicate `event_id` submissions to be ignored in any escrow state (including `CLOSED`), so that at-least-once message delivery never double-spends or errors on retried events.

### US-5: Strict State & Input Enforcement
As a **Financial Auditor**, I want invalid transitions, out-of-bounds cent amounts, unseen events on `CLOSED` ledgers, and unexpected payload fields to fail fast with descriptive validation errors, so that ledger integrity and conservation of funds are guaranteed.

### US-6: Deterministic Batch Reconciliation
As a **Reconciliation Pipeline**, I want to replay a tuple of `EscrowEvent` records from an initial `principal_cents` value via `replay_escrow_batch`, so that I can deterministically reconstruct and verify the resulting `EscrowLedger` state.

---

## 4. EARS Requirements

### 4.1 Contracts & Data Modeling
- **REQ-01**: THE SYSTEM SHALL define `EscrowState(StrEnum)` with exact members `FUNDED = "funded"`, `FROZEN = "frozen"`, and `CLOSED = "closed"` in `src/escrow_fsm/contracts.py`.
- **REQ-02**: THE SYSTEM SHALL define `ActionKind(StrEnum)` with exact members `RELEASE = "release"`, `REFUND = "refund"`, `FREEZE = "freeze"`, and `UNFREEZE = "unfreeze"` in `src/escrow_fsm/contracts.py`.
- **REQ-03**: THE SYSTEM SHALL define `EscrowEvent(BaseModel)` with fields `event_id: str`, `action: ActionKind`, and `amount_cents: int = 0` constrained to `amount_cents >= 0`, rejecting negative amounts and unexpected extra fields.
- **REQ-04**: THE SYSTEM SHALL define `EscrowLedger(BaseModel)` with fields `principal_cents: int` (`> 0`), `held_cents: int` (`>= 0`), `released_cents: int` (`>= 0`), `refunded_cents: int` (`>= 0`), `state: EscrowState`, and `applied_event_ids: tuple[str, ...] = ()`, rejecting unexpected extra fields and enforcing `held_cents + released_cents + refunded_cents == principal_cents`.
- **REQ-05**: THE SYSTEM SHALL perform all monetary calculations exclusively with exact integer arithmetic (`int`) and never use floating-point (`float`) arithmetic.

### 4.2 Opening an Escrow
- **REQ-06**: WHEN `open_escrow(principal_cents)` is called with an integer `principal_cents >= 1`, THE SYSTEM SHALL return an `EscrowLedger` with `principal_cents=principal_cents`, `held_cents=principal_cents`, `released_cents=0`, `refunded_cents=0`, `state=EscrowState.FUNDED`, and `applied_event_ids=()`.
- **REQ-07**: WHEN `open_escrow(principal_cents)` is called with `principal_cents < 1` (or a non-integer/boolean value), THE SYSTEM SHALL raise a descriptive `ValueError`.

### 4.3 Idempotency & Closed State Guard
- **REQ-08**: WHEN `apply_escrow_event(ledger, event)` receives an event whose `event.event_id` is already present in `ledger.applied_event_ids` while the ledger is in any state (`FUNDED`, `FROZEN`, or `CLOSED`), THE SYSTEM SHALL return `ledger` unchanged without modifying balances, state, or `applied_event_ids`.
- **REQ-09**: WHILE `ledger.state == EscrowState.CLOSED`, WHEN `apply_escrow_event(ledger, event)` receives an event whose `event.event_id` is not in `ledger.applied_event_ids`, THE SYSTEM SHALL raise a descriptive `ValueError`.

### 4.4 State Transitions
- **REQ-10**: WHEN `apply_escrow_event(ledger, event)` receives an unseen `ActionKind.FREEZE` event, IF `ledger.state == EscrowState.FUNDED` and `event.amount_cents == 0`, THEN THE SYSTEM SHALL return a new `EscrowLedger` with `state=EscrowState.FROZEN`, unchanged balances, and `event.event_id` appended to `applied_event_ids`; OTHERWISE THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-11**: WHEN `apply_escrow_event(ledger, event)` receives an unseen `ActionKind.UNFREEZE` event, IF `ledger.state == EscrowState.FROZEN` and `event.amount_cents == 0`, THEN THE SYSTEM SHALL return a new `EscrowLedger` with `state=EscrowState.FUNDED`, unchanged balances, and `event.event_id` appended to `applied_event_ids`; OTHERWISE THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-12**: WHEN `apply_escrow_event(ledger, event)` receives an unseen `ActionKind.RELEASE` event, IF `ledger.state == EscrowState.FUNDED` and `1 <= event.amount_cents <= ledger.held_cents`, THEN THE SYSTEM SHALL return a new `EscrowLedger` with `held_cents = ledger.held_cents - event.amount_cents`, `released_cents = ledger.released_cents + event.amount_cents`, `refunded_cents = ledger.refunded_cents`, `state = EscrowState.CLOSED` if the resulting `held_cents == 0` else `EscrowState.FUNDED`, and `event.event_id` appended to `applied_event_ids`; OTHERWISE THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-13**: WHEN `apply_escrow_event(ledger, event)` receives an unseen `ActionKind.REFUND` event, IF `ledger.state == EscrowState.FUNDED` and `1 <= event.amount_cents <= ledger.held_cents`, THEN THE SYSTEM SHALL return a new `EscrowLedger` with `held_cents = ledger.held_cents - event.amount_cents`, `released_cents = ledger.released_cents`, `refunded_cents = ledger.refunded_cents + event.amount_cents`, `state = EscrowState.CLOSED` if the resulting `held_cents == 0` else `EscrowState.FUNDED`, and `event.event_id` appended to `applied_event_ids`; OTHERWISE THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-14**: THE SYSTEM SHALL dispatch action transitions using a clean lookup table (mapping `ActionKind` to cohesive handler functions) rather than long `if/elif` chains, and SHALL never mutate the input `EscrowLedger` instance in place.

### 4.5 Batch Reconciliation
- **REQ-15**: WHEN `replay_escrow_batch(principal_cents, events)` is called, THE SYSTEM SHALL initialize the ledger with `open_escrow(principal_cents)` and sequentially apply every `EscrowEvent` in `events` via `apply_escrow_event`, returning the final `EscrowLedger`.
- **REQ-16**: WHEN `replay_escrow_batch(principal_cents, events)` is called with an empty `events` tuple `()`, THE SYSTEM SHALL return the newly opened `FUNDED` `EscrowLedger`.
- **REQ-17**: IF any event in `events` violates transition rules during `replay_escrow_batch`, THEN THE SYSTEM SHALL propagate the descriptive `ValueError` without swallowing it.

---

## 5. Acceptance Scenarios

#### Scenario: Open a valid escrow ledger
- **GIVEN** a positive integer `principal_cents = 10_000`
- **WHEN** `open_escrow(10_000)` is called
- **THEN** the returned `EscrowLedger` has `principal_cents == 10_000`, `held_cents == 10_000`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState.FUNDED`, and `applied_event_ids == ()`

#### Scenario: Reject non-positive principal when opening escrow
- **GIVEN** `principal_cents = 0` or `principal_cents = -500`
- **WHEN** `open_escrow(principal_cents)` is called
- **THEN** the system raises `ValueError`

#### Scenario: Partial release keeps escrow funded
- **GIVEN** a `FUNDED` ledger with `principal_cents == 10_000` and `held_cents == 10_000`
- **WHEN** `apply_escrow_event` is called with `EscrowEvent(event_id="evt-1", action=ActionKind.RELEASE, amount_cents=4_000)`
- **THEN** the returned ledger has `held_cents == 6_000`, `released_cents == 4_000`, `refunded_cents == 0`, `state == EscrowState.FUNDED`, and `applied_event_ids == ("evt-1",)`
- **AND** `held_cents + released_cents + refunded_cents == principal_cents`

#### Scenario: Final refund exhausts held balance and closes escrow
- **GIVEN** a `FUNDED` ledger with `principal_cents == 10_000`, `held_cents == 6_000`, `released_cents == 4_000`, `refunded_cents == 0`, and `applied_event_ids == ("evt-1",)`
- **WHEN** `apply_escrow_event` is called with `EscrowEvent(event_id="evt-2", action=ActionKind.REFUND, amount_cents=6_000)`
- **THEN** the returned ledger has `held_cents == 0`, `released_cents == 4_000`, `refunded_cents == 6_000`, `state == EscrowState.CLOSED`, and `applied_event_ids == ("evt-1", "evt-2")`

#### Scenario: Freeze and unfreeze a funded escrow
- **GIVEN** a `FUNDED` ledger with `principal_cents == 5_000` and `held_cents == 5_000`
- **WHEN** `apply_escrow_event` is called with `EscrowEvent(event_id="evt-frz", action=ActionKind.FREEZE, amount_cents=0)`
- **THEN** the returned ledger has `state == EscrowState.FROZEN`, `held_cents == 5_000`, and `applied_event_ids == ("evt-frz",)`
- **WHEN** `apply_escrow_event` is subsequently called with `EscrowEvent(event_id="evt-unfrz", action=ActionKind.UNFREEZE, amount_cents=0)`
- **THEN** the returned ledger has `state == EscrowState.FUNDED`, `held_cents == 5_000`, and `applied_event_ids == ("evt-frz", "evt-unfrz")`

#### Scenario: Reject freeze or unfreeze with non-zero amount
- **GIVEN** a `FUNDED` ledger (for `FREEZE`) or a `FROZEN` ledger (for `UNFREEZE`)
- **WHEN** `apply_escrow_event` is called with `amount_cents = 100`
- **THEN** the system raises `ValueError`

#### Scenario: Reject release or refund while frozen
- **GIVEN** a `FROZEN` ledger with `held_cents == 5_000`
- **WHEN** `apply_escrow_event` is called with an unseen `RELEASE` or `REFUND` event of `amount_cents = 1_000`
- **THEN** the system raises `ValueError`

#### Scenario: Reject release or refund with zero or excessive amount
- **GIVEN** a `FUNDED` ledger with `held_cents == 5_000`
- **WHEN** `apply_escrow_event` is called with an unseen `RELEASE` or `REFUND` event where `amount_cents == 0` or `amount_cents == 5_001`
- **THEN** the system raises `ValueError`

#### Scenario: Reject invalid freeze/unfreeze state preconditions
- **GIVEN** a `FROZEN` ledger
- **WHEN** `apply_escrow_event` is called with an unseen `FREEZE` event (`amount_cents = 0`)
- **THEN** the system raises `ValueError`
- **GIVEN** a `FUNDED` ledger
- **WHEN** `apply_escrow_event` is called with an unseen `UNFREEZE` event (`amount_cents = 0`)
- **THEN** the system raises `ValueError`

#### Scenario: Duplicate event_id is idempotent in FUNDED, FROZEN, and CLOSED states
- **GIVEN** a ledger in `FUNDED`, `FROZEN`, or `CLOSED` state whose `applied_event_ids` already contains `"evt-1"`
- **WHEN** `apply_escrow_event` is called again with an `EscrowEvent` having `event_id == "evt-1"`
- **THEN** the system returns the exact `ledger` unchanged without raising an error

#### Scenario: Unseen event on CLOSED ledger is rejected
- **GIVEN** a `CLOSED` ledger with `applied_event_ids == ("evt-1",)`
- **WHEN** `apply_escrow_event` is called with an unseen `EscrowEvent(event_id="evt-2", action=ActionKind.FREEZE, amount_cents=0)` (or any other `ActionKind`)
- **THEN** the system raises `ValueError`

#### Scenario: Replay batch reconciles mixed events with duplicates
- **GIVEN** `principal_cents = 10_000` and an event tuple containing:
  1. `EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=3_000)`
  2. `EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=3_000)` (duplicate)
  3. `EscrowEvent(event_id="e2", action=ActionKind.FREEZE, amount_cents=0)`
  4. `EscrowEvent(event_id="e3", action=ActionKind.UNFREEZE, amount_cents=0)`
  5. `EscrowEvent(event_id="e4", action=ActionKind.REFUND, amount_cents=7_000)`
  6. `EscrowEvent(event_id="e4", action=ActionKind.REFUND, amount_cents=7_000)` (duplicate after close)
- **WHEN** `replay_escrow_batch(10_000, events)` is called
- **THEN** the returned `EscrowLedger` has `held_cents == 0`, `released_cents == 3_000`, `refunded_cents == 7_000`, `state == EscrowState.CLOSED`, and `applied_event_ids == ("e1", "e2", "e3", "e4")`

#### Scenario: Reject unexpected fields on contracts
- **GIVEN** raw input dictionary `{"event_id": "e1", "action": "freeze", "amount_cents": 0, "unexpected": 1}`
- **WHEN** constructing `EscrowEvent(**payload)`
- **THEN** Pydantic raises `ValidationError` (a subclass of `ValueError`)
