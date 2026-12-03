# Specification: Deterministic Escrow Ledger Finite State Machine (`escrow_fsm`)

## 1. Overview & Governance

This specification defines the `escrow_fsm` Python 3.14 package for modeling, transitioning, and reconciling a single-principal escrow ledger using exact integer cent arithmetic and strict Pydantic data contracts.

### Target Files
- `src/escrow_fsm/contracts.py`
- `src/escrow_fsm/transitions.py`
- `src/escrow_fsm/reconciler.py`
- `tests/test_escrow_fsm.py`

### Governing Constraints
- **Target Runtime**: Python 3.14 with explicit type annotations on all functions and methods.
- **Exact Integer Arithmetic**: All monetary values (`principal_cents`, `held_cents`, `released_cents`, `refunded_cents`, `amount_cents`) MUST use `int` (never `float`). Total cents MUST be strictly conserved across every valid state: `held_cents + released_cents + refunded_cents == principal_cents`.
- **Strict Input Containment**: Pydantic models MUST reject unexpected/extra fields (`ConfigDict(extra="forbid", frozen=True)`) and invalid field types or bounds.
- **Fault Handling**: Invalid inputs, disallowed state transitions, and out-of-range amounts MUST raise descriptive `ValueError` exceptions without silently swallowing errors.
- **Clean Control Flow**: State-action transition dispatch in `src/escrow_fsm/transitions.py` MUST use a lookup table mapping rather than long `if/elif` chains.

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

### US-1: Escrow Opening & Principal Initialization
As a **payments engineer**, I want to open an escrow ledger with a strictly positive integer principal in cents, so that the ledger starts in the `FUNDED` state with all funds accounted for as held.

### US-2: Partial and Full Disbursements (Release & Refund)
As a **settlement operator**, I want to apply `RELEASE` and `REFUND` events against a `FUNDED` escrow ledger, so that funds are accurately moved from `held_cents` to `released_cents` or `refunded_cents` and the escrow automatically transitions to `CLOSED` when `held_cents` reaches zero.

### US-3: Dispute Freeze & Unfreeze Controls
As a **compliance officer**, I want to `FREEZE` a `FUNDED` escrow and later `UNFREEZE` a `FROZEN` escrow with zero-cent control events, so that disbursements are halted during disputes without altering balances.

### US-4: Idempotent Event Application
As a **distributed systems engineer**, I want duplicate `event_id` deliveries in any ledger state (including `CLOSED`) to return the ledger unchanged, so that at-least-once message delivery never double-spends or fails idempotent retries.

### US-5: Deterministic Batch Reconciliation
As a **financial auditor**, I want to replay a finite ordered tuple of `EscrowEvent` records from an initial principal, so that I can deterministically reconstruct and verify the final `EscrowLedger` state.

---

## 4. EARS Requirements

### Contracts & Invariants (`src/escrow_fsm/contracts.py`)
- **REQ-01**: THE SYSTEM SHALL define `EscrowState(StrEnum)` with exact members `FUNDED = "funded"`, `FROZEN = "frozen"`, and `CLOSED = "closed"`.
- **REQ-02**: THE SYSTEM SHALL define `ActionKind(StrEnum)` with exact members `RELEASE = "release"`, `REFUND = "refund"`, `FREEZE = "freeze"`, and `UNFREEZE = "unfreeze"`.
- **REQ-03**: THE SYSTEM SHALL define `EscrowEvent(BaseModel)` with fields `event_id: str`, `action: ActionKind`, and `amount_cents: int = 0` constrained to `amount_cents >= 0`, rejecting unexpected extra fields.
- **REQ-04**: WHEN `EscrowEvent` is instantiated with `amount_cents < 0`, a non-integer `amount_cents` (such as a `float` or `bool`), an empty/whitespace-only `event_id`, or unexpected extra fields, THE SYSTEM SHALL raise a `ValidationError` (subclass of `ValueError`).
- **REQ-05**: THE SYSTEM SHALL define `EscrowLedger(BaseModel)` with fields `principal_cents: int` (`> 0`), `held_cents: int` (`>= 0`), `released_cents: int` (`>= 0`), `refunded_cents: int` (`>= 0`), `state: EscrowState`, and `applied_event_ids: tuple[str, ...] = ()`, rejecting unexpected extra fields.
- **REQ-06**: WHEN `EscrowLedger` is instantiated, THE SYSTEM SHALL enforce the conservation invariant `held_cents + released_cents + refunded_cents == principal_cents` and the closure invariant `(state == EscrowState.CLOSED) == (held_cents == 0)`, raising `ValidationError` (`ValueError`) if violated.

### Opening & State Transitions (`src/escrow_fsm/transitions.py`)
- **REQ-07**: WHEN `open_escrow(principal_cents)` is called with an integer `principal_cents >= 1` (excluding `bool`), THE SYSTEM SHALL return an `EscrowLedger` with `principal_cents=principal_cents`, `held_cents=principal_cents`, `released_cents=0`, `refunded_cents=0`, `state=EscrowState.FUNDED`, and `applied_event_ids=()`.
- **REQ-08**: WHEN `open_escrow(principal_cents)` is called with `principal_cents < 1` or a non-integer (including `bool` or `float`), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-09**: WHEN `apply_escrow_event(ledger, event)` is called AND `event.event_id` is already present in `ledger.applied_event_ids`, THE SYSTEM SHALL return `ledger` unchanged regardless of `ledger.state` (including `FUNDED`, `FROZEN`, or `CLOSED`) and regardless of `event.action` or `event.amount_cents`.
- **REQ-10**: WHEN `apply_escrow_event(ledger, event)` is called with an unseen `event.event_id` AND `ledger.state == EscrowState.CLOSED`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-11**: WHEN `apply_escrow_event(ledger, event)` is called with an unseen `event.event_id` AND `event.action == ActionKind.FREEZE`, IF `ledger.state == EscrowState.FUNDED` AND `event.amount_cents == 0`, THEN THE SYSTEM SHALL return a new `EscrowLedger` with `state=EscrowState.FROZEN`, identical cent balances, and `applied_event_ids = ledger.applied_event_ids + (event.event_id,)`; OTHERWISE THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-12**: WHEN `apply_escrow_event(ledger, event)` is called with an unseen `event.event_id` AND `event.action == ActionKind.UNFREEZE`, IF `ledger.state == EscrowState.FROZEN` AND `event.amount_cents == 0`, THEN THE SYSTEM SHALL return a new `EscrowLedger` with `state=EscrowState.FUNDED`, identical cent balances, and `applied_event_ids = ledger.applied_event_ids + (event.event_id,)`; OTHERWISE THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-13**: WHEN `apply_escrow_event(ledger, event)` is called with an unseen `event.event_id` AND `event.action == ActionKind.RELEASE`, IF `ledger.state == EscrowState.FUNDED` AND `1 <= event.amount_cents <= ledger.held_cents`, THEN THE SYSTEM SHALL return a new `EscrowLedger` with `held_cents = ledger.held_cents - event.amount_cents`, `released_cents = ledger.released_cents + event.amount_cents`, `refunded_cents = ledger.refunded_cents`, `state = EscrowState.CLOSED` iff the new `held_cents == 0` else `EscrowState.FUNDED`, and `applied_event_ids = ledger.applied_event_ids + (event.event_id,)`; OTHERWISE THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-14**: WHEN `apply_escrow_event(ledger, event)` is called with an unseen `event.event_id` AND `event.action == ActionKind.REFUND`, IF `ledger.state == EscrowState.FUNDED` AND `1 <= event.amount_cents <= ledger.held_cents`, THEN THE SYSTEM SHALL return a new `EscrowLedger` with `held_cents = ledger.held_cents - event.amount_cents`, `released_cents = ledger.released_cents`, `refunded_cents = ledger.refunded_cents + event.amount_cents`, `state = EscrowState.CLOSED` iff the new `held_cents == 0` else `EscrowState.FUNDED`, and `applied_event_ids = ledger.applied_event_ids + (event.event_id,)`; OTHERWISE THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-15**: THE SYSTEM SHALL preserve immutability of input `EscrowLedger` instances when applying events and dispatch valid `(EscrowState, ActionKind)` pairs via a lookup table.

### Batch Reconciliation (`src/escrow_fsm/reconciler.py`)
- **REQ-16**: WHEN `replay_escrow_batch(principal_cents, events)` is called, THE SYSTEM SHALL initialize the ledger via `open_escrow(principal_cents)` and sequentially apply each `EscrowEvent` in `events` using `apply_escrow_event`, returning the final `EscrowLedger`.
- **REQ-17**: WHEN `replay_escrow_batch(principal_cents, ())` is called with an empty tuple of events, THE SYSTEM SHALL return the newly opened `FUNDED` `EscrowLedger`.
- **REQ-18**: WHEN `replay_escrow_batch(principal_cents, events)` encounters an invalid `principal_cents` or any invalid unseen event in `events`, THE SYSTEM SHALL propagate the descriptive `ValueError` without swallowing it.

---

## 5. Acceptance Scenarios

#### Scenario: Open a valid escrow ledger
- **GIVEN** a positive integer `principal_cents = 10_000`
- **WHEN** `open_escrow(10_000)` is called
- **THEN** the returned `EscrowLedger` has `principal_cents == 10_000`, `held_cents == 10_000`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState.FUNDED`, and `applied_event_ids == ()`

#### Scenario: Reject non-positive principal on open
- **GIVEN** `principal_cents = 0` or `principal_cents = -500`
- **WHEN** `open_escrow(principal_cents)` is called
- **THEN** the system raises `ValueError`

#### Scenario: Partial release keeps escrow funded and conserves cents
- **GIVEN** a `FUNDED` ledger with `principal_cents = 10_000` and `held_cents = 10_000`
- **WHEN** `apply_escrow_event` is called with `EscrowEvent(event_id="ev-1", action=ActionKind.RELEASE, amount_cents=4_000)`
- **THEN** the returned ledger has `held_cents == 6_000`, `released_cents == 4_000`, `refunded_cents == 0`, `state == EscrowState.FUNDED`, and `applied_event_ids == ("ev-1",)`

#### Scenario: Final refund drains held balance and closes escrow
- **GIVEN** a `FUNDED` ledger with `principal_cents = 10_000`, `held_cents = 6_000`, `released_cents = 4_000`, `refunded_cents = 0`, `applied_event_ids = ("ev-1",)`
- **WHEN** `apply_escrow_event` is called with `EscrowEvent(event_id="ev-2", action=ActionKind.REFUND, amount_cents=6_000)`
- **THEN** the returned ledger has `held_cents == 0`, `released_cents == 4_000`, `refunded_cents == 6_000`, `state == EscrowState.CLOSED`, and `applied_event_ids == ("ev-1", "ev-2")`

#### Scenario: Freeze and unfreeze cycle with zero-cent control events
- **GIVEN** a `FUNDED` ledger with `principal_cents = 5_000`
- **WHEN** `FREEZE` (`event_id="f-1"`, `amount_cents=0`) is applied, followed by `UNFREEZE` (`event_id="u-1"`, `amount_cents=0`)
- **THEN** after `FREEZE` the ledger is `FROZEN` with `held_cents == 5_000` and `applied_event_ids == ("f-1",)`
- **AND** after `UNFREEZE` the ledger is `FUNDED` with `held_cents == 5_000` and `applied_event_ids == ("f-1", "u-1")`

#### Scenario: Reject non-zero amount on freeze or unfreeze
- **GIVEN** a `FUNDED` ledger (for `FREEZE`) or a `FROZEN` ledger (for `UNFREEZE`)
- **WHEN** `apply_escrow_event` is called with `amount_cents = 1`
- **THEN** the system raises `ValueError`

#### Scenario: Reject disbursement while frozen
- **GIVEN** a `FROZEN` ledger with `held_cents = 5_000`
- **WHEN** `apply_escrow_event` is called with an unseen `RELEASE` or `REFUND` event of `amount_cents = 1_000`
- **THEN** the system raises `ValueError`

#### Scenario: Reject out-of-bounds disbursement amount
- **GIVEN** a `FUNDED` ledger with `held_cents = 5_000`
- **WHEN** `apply_escrow_event` is called with an unseen `RELEASE` or `REFUND` event having `amount_cents = 0` or `amount_cents = 5_001`
- **THEN** the system raises `ValueError`

#### Scenario: Reject freeze when already frozen and unfreeze when already funded
- **GIVEN** a `FROZEN` ledger receiving an unseen `FREEZE` event, OR a `FUNDED` ledger receiving an unseen `UNFREEZE` event
- **WHEN** `apply_escrow_event` is called
- **THEN** the system raises `ValueError`

#### Scenario: Reject unseen event in CLOSED state
- **GIVEN** a `CLOSED` ledger with `held_cents == 0`
- **WHEN** `apply_escrow_event` is called with any unseen `event_id` (regardless of `action` or `amount_cents`)
- **THEN** the system raises `ValueError`

#### Scenario: Duplicate event_id is idempotent in any state including CLOSED
- **GIVEN** a ledger in `FUNDED`, `FROZEN`, or `CLOSED` state whose `applied_event_ids` contains `"ev-1"`
- **WHEN** `apply_escrow_event` is called again with an `EscrowEvent` having `event_id == "ev-1"`
- **THEN** the system returns the ledger unchanged with no error and without duplicating `"ev-1"` in `applied_event_ids`

#### Scenario: Batch replay reconciles mixed events and duplicates deterministically
- **GIVEN** `principal_cents = 10_000` and an ordered tuple of events: `[FREEZE(e1, 0), UNFREEZE(e2, 0), RELEASE(e3, 3_000), RELEASE(e3, 3_000), REFUND(e4, 7_000), REFUND(e4, 7_000)]`
- **WHEN** `replay_escrow_batch(10_000, events)` is called
- **THEN** the returned `EscrowLedger` has `held_cents == 0`, `released_cents == 3_000`, `refunded_cents == 7_000`, `state == EscrowState.CLOSED`, and `applied_event_ids == ("e1", "e2", "e3", "e4")`

#### Scenario: Reject malformed payloads with unexpected fields
- **GIVEN** raw event or ledger input containing an unexpected field such as `{"event_id": "e1", "action": "freeze", "extra_field": 1}`
- **WHEN** validating with `EscrowEvent.model_validate(...)` or `EscrowLedger.model_validate(...)`
- **THEN** Pydantic raises `ValidationError`
