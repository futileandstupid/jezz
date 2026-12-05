# Escrow FSM Specification (`spec.md`)

## Overview

This specification defines a deterministic, integer-exact Escrow Finite State Machine (FSM) and batch reconciler in Python 3.14. All monetary amounts are represented in integer cents to guarantee strict conservation of principal (`held_cents + released_cents + refunded_cents == principal_cents`).

### Target Files
- `src/escrow_fsm/contracts.py`
- `src/escrow_fsm/transitions.py`
- `src/escrow_fsm/reconciler.py`
- `tests/test_escrow_fsm.py`

---

## Public Module, Type, and Function Signatures

### `src/escrow_fsm/contracts.py`
```python
from enum import StrEnum
from pydantic import BaseModel, Field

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
    event_id: str
    action: ActionKind
    amount_cents: int = Field(default=0, ge=0)

class EscrowLedger(BaseModel):
    principal_cents: int = Field(gt=0)
    held_cents: int = Field(ge=0)
    released_cents: int = Field(ge=0)
    refunded_cents: int = Field(ge=0)
    state: EscrowState
    applied_event_ids: tuple[str, ...] = ()
```

### `src/escrow_fsm/transitions.py`
```python
def open_escrow(principal_cents: int) -> EscrowLedger: ...
def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger: ...
```

### `src/escrow_fsm/reconciler.py`
```python
def replay_escrow_batch(principal_cents: int, events: tuple[EscrowEvent, ...]) -> EscrowLedger: ...
```

---

## Persona User Stories

- **US-1 (Escrow Opening):** As a payment platform operator, I want to open an escrow ledger with a strictly positive integer principal in cents, so that funds are safely held in the `FUNDED` state with zero released or refunded cents.
- **US-2 (Idempotent Event Processing):** As a distributed systems engineer, I want duplicate `event_id` deliveries to return the existing ledger unchanged regardless of state, so that at-least-once message delivery never double-applies releases, refunds, or state transitions.
- **US-3 (Dispute Freeze & Unfreeze):** As a compliance officer, I want to freeze a `FUNDED` escrow into `FROZEN` and later unfreeze a `FROZEN` escrow back to `FUNDED` using zero-amount events, so that disbursements are halted during disputes and resumed upon resolution.
- **US-4 (Exact Partial & Full Disbursement):** As a marketplace settlement service, I want to release or refund positive integer cent amounts up to `held_cents` while `FUNDED`, automatically transitioning to `CLOSED` if and only if `held_cents` reaches `0`, so that principal is conserved and closed ledgers reject further unseen mutations.
- **US-5 (Batch Reconciliation):** As a ledger auditor, I want to replay a tuple of `EscrowEvent` records from an initial principal via `replay_escrow_batch`, so that the final `EscrowLedger` state can be deterministically reconstructed and verified.

---

## EARS Requirements

- **REQ-1 (Contracts & Validation):**
  - WHEN `EscrowEvent` is instantiated with `amount_cents < 0` or invalid `action` or extra/malformed fields, THE SYSTEM SHALL reject instantiation with a validation error.
  - WHEN `EscrowLedger` is instantiated with `principal_cents <= 0` or any negative cent balance (`held_cents < 0`, `released_cents < 0`, `refunded_cents < 0`), THE SYSTEM SHALL reject instantiation with a validation error.
- **REQ-2 (Opening Escrow):**
  - WHEN `open_escrow(principal_cents)` is called with `principal_cents >= 1`, THE SYSTEM SHALL return an `EscrowLedger` with `principal_cents`, `held_cents == principal_cents`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState.FUNDED`, and `applied_event_ids == ()`.
  - WHEN `open_escrow(principal_cents)` is called with `principal_cents < 1`, THE SYSTEM SHALL raise `ValueError`.
- **REQ-3 (Idempotency Across All States):**
  - WHEN `apply_escrow_event(ledger, event)` is called and `event.event_id` is already present in `ledger.applied_event_ids` (in `FUNDED`, `FROZEN`, or `CLOSED` state), THE SYSTEM SHALL return `ledger` unchanged without raising an error or modifying balances or `applied_event_ids`.
- **REQ-4 (Closed Ledger Rejection):**
  - WHEN `apply_escrow_event(ledger, event)` is called on a ledger in `EscrowState.CLOSED` with an unseen `event.event_id`, THE SYSTEM SHALL raise `ValueError`.
- **REQ-5 (Freeze Transition):**
  - WHEN `apply_escrow_event(ledger, event)` is called with an unseen `event_id` and `event.action == ActionKind.FREEZE`, `ledger.state == EscrowState.FUNDED`, and `event.amount_cents == 0`, THE SYSTEM SHALL transition `state` to `EscrowState.FROZEN`, preserve all cent balances, and append `event.event_id` to `applied_event_ids`.
  - WHEN `event.action == ActionKind.FREEZE` is applied in a state other than `EscrowState.FUNDED` or with `event.amount_cents != 0`, THE SYSTEM SHALL raise `ValueError`.
- **REQ-6 (Unfreeze Transition):**
  - WHEN `apply_escrow_event(ledger, event)` is called with an unseen `event_id` and `event.action == ActionKind.UNFREEZE`, `ledger.state == EscrowState.FROZEN`, and `event.amount_cents == 0`, THE SYSTEM SHALL transition `state` to `EscrowState.FUNDED`, preserve all cent balances, and append `event.event_id` to `applied_event_ids`.
  - WHEN `event.action == ActionKind.UNFREEZE` is applied in a state other than `EscrowState.FROZEN` or with `event.amount_cents != 0`, THE SYSTEM SHALL raise `ValueError`.
- **REQ-7 (Release & Refund Transitions):**
  - WHEN `apply_escrow_event(ledger, event)` is called with an unseen `event_id`, `event.action` in `{ActionKind.RELEASE, ActionKind.REFUND}`, `ledger.state == EscrowState.FUNDED`, and `1 <= event.amount_cents <= ledger.held_cents`, THE SYSTEM SHALL subtract `event.amount_cents` from `held_cents`, add `event.amount_cents` to `released_cents` (for `RELEASE`) or `refunded_cents` (for `REFUND`), append `event.event_id` to `applied_event_ids`, and set `state` to `EscrowState.CLOSED` if and only if the new `held_cents == 0` (otherwise keeping `EscrowState.FUNDED`).
  - WHEN `event.action` is `RELEASE` or `REFUND` and `ledger.state != EscrowState.FUNDED`, OR `event.amount_cents < 1`, OR `event.amount_cents > ledger.held_cents`, THE SYSTEM SHALL raise `ValueError`.
- **REQ-8 (Batch Reconciliation):**
  - WHEN `replay_escrow_batch(principal_cents, events)` is called, THE SYSTEM SHALL initialize a ledger via `open_escrow(principal_cents)` and sequentially apply each event in `events` via `apply_escrow_event`, returning the final `EscrowLedger`.

---

## Acceptance Scenarios

#### Scenario: Open a valid escrow ledger
- **GIVEN** `principal_cents = 10000`
- **WHEN** `open_escrow(10000)` is called
- **THEN** it returns `EscrowLedger(principal_cents=10000, held_cents=10000, released_cents=0, refunded_cents=0, state=EscrowState.FUNDED, applied_event_ids=())`

#### Scenario: Reject non-positive principal on open
- **GIVEN** `principal_cents = 0` or `principal_cents = -500`
- **WHEN** `open_escrow(principal_cents)` is called
- **THEN** `ValueError` is raised

#### Scenario: Partial release keeps ledger FUNDED and conserves principal
- **GIVEN** a `FUNDED` ledger with `principal_cents=1000`, `held_cents=1000`, `released_cents=0`, `refunded_cents=0`
- **WHEN** `apply_escrow_event` is called with `EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=400)`
- **THEN** the returned ledger has `held_cents=600`, `released_cents=400`, `refunded_cents=0`, `state=EscrowState.FUNDED`, and `applied_event_ids=("e1",)`

#### Scenario: Final refund exhausting held_cents closes ledger
- **GIVEN** a `FUNDED` ledger with `principal_cents=1000`, `held_cents=600`, `released_cents=400`, `refunded_cents=0`, `applied_event_ids=("e1",)`
- **WHEN** `apply_escrow_event` is called with `EscrowEvent(event_id="e2", action=ActionKind.REFUND, amount_cents=600)`
- **THEN** the returned ledger has `held_cents=0`, `released_cents=400`, `refunded_cents=600`, `state=EscrowState.CLOSED`, and `applied_event_ids=("e1", "e2")`

#### Scenario: Duplicate event_id is idempotent in any state including CLOSED
- **GIVEN** a `CLOSED` ledger with `applied_event_ids=("e1", "e2")`
- **WHEN** `apply_escrow_event` is called with `EscrowEvent(event_id="e2", action=ActionKind.REFUND, amount_cents=600)`
- **THEN** the exact unchanged ledger is returned without raising an error

#### Scenario: Unseen event on CLOSED ledger is rejected
- **GIVEN** a `CLOSED` ledger with `applied_event_ids=("e1", "e2")`
- **WHEN** `apply_escrow_event` is called with an unseen `event_id="e3"`
- **THEN** `ValueError` is raised

#### Scenario: Freeze and unfreeze cycle
- **GIVEN** a `FUNDED` ledger with `held_cents=500`
- **WHEN** `EscrowEvent(event_id="f1", action=ActionKind.FREEZE, amount_cents=0)` is applied
- **THEN** `state` becomes `EscrowState.FROZEN` and `held_cents` remains `500`
- **WHEN** `EscrowEvent(event_id="u1", action=ActionKind.UNFREEZE, amount_cents=0)` is subsequently applied
- **THEN** `state` becomes `EscrowState.FUNDED` and `applied_event_ids` contains `"f1"` and `"u1"`

#### Scenario: Invalid freeze/unfreeze or disbursement while FROZEN raises ValueError
- **GIVEN** a `FROZEN` ledger with `held_cents=500`
- **WHEN** `RELEASE`, `REFUND`, or `FREEZE` is attempted with an unseen `event_id`, OR `UNFREEZE` is attempted with `amount_cents > 0`
- **THEN** `ValueError` is raised

#### Scenario: Over-release or zero-amount release raises ValueError
- **GIVEN** a `FUNDED` ledger with `held_cents=500`
- **WHEN** `RELEASE` is attempted with `amount_cents=0` or `amount_cents=501`
- **THEN** `ValueError` is raised

#### Scenario: Batch replay reconciles events deterministically
- **GIVEN** `principal_cents=1000` and a tuple of events `[RELEASE(300, "e1"), FREEZE(0, "e2"), UNFREEZE(0, "e3"), RELEASE(300, "e1"), REFUND(700, "e4")]`
- **WHEN** `replay_escrow_batch(1000, events)` is called
- **THEN** it returns a `CLOSED` ledger with `held_cents=0`, `released_cents=300`, `refunded_cents=700`, and `applied_event_ids=("e1", "e2", "e3", "e4")`
