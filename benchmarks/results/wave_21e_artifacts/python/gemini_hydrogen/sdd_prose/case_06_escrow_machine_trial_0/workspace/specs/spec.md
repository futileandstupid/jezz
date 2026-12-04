# Escrow Finite State Machine (FSM) Specification

## 1. Overview

This specification defines a deterministic, integer-cent-exact Escrow Finite State Machine (`escrow_fsm`) for managing funded escrow ledgers, state transitions (`FUNDED`, `FROZEN`, `CLOSED`), idempotent event application, and batch reconciliation.

### Target Files
- `src/escrow_fsm/contracts.py`
- `src/escrow_fsm/transitions.py`
- `src/escrow_fsm/reconciler.py`
- `tests/test_escrow_fsm.py`

---

## 2. Public Contracts & Signatures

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
def open_escrow(principal_cents: int) -> EscrowLedger:
    ...

def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    ...
```

### `src/escrow_fsm/reconciler.py`

```python
def replay_escrow_batch(principal_cents: int, events: tuple[EscrowEvent, ...]) -> EscrowLedger:
    ...
```

---

## 3. User Stories

- **US-1 (Escrow Initialization):** As a platform operator, I want to open an escrow ledger with a strictly positive integer principal in cents, so that funds are tracked accurately from the initial `FUNDED` state without floating-point rounding errors.
- **US-2 (Idempotent Event Processing):** As a payment processor, I want duplicate `event_id` submissions to return the existing `EscrowLedger` unchanged in any state, so that network retries never double-apply releases, refunds, freezes, or unfreezes.
- **US-3 (Dispute Freeze & Unfreeze):** As a compliance officer, I want to freeze a `FUNDED` escrow (`FREEZE` with `amount_cents == 0`) and later unfreeze a `FROZEN` escrow (`UNFREEZE` with `amount_cents == 0`), so that funds cannot be released or refunded while a dispute is active.
- **US-4 (Partial & Full Settlement):** As a settlement service, I want to apply `RELEASE` and `REFUND` events against a `FUNDED` escrow for integer amounts between `1` and `held_cents`, so that funds are conserved (`held_cents + released_cents + refunded_cents == principal_cents`) and the ledger automatically transitions to `CLOSED` if and only if `held_cents == 0`.
- **US-5 (Batch Reconciliation):** As an auditor, I want to replay a tuple of `EscrowEvent` records from an initial `principal_cents` via `replay_escrow_batch`, so that I can deterministically reconstruct and verify the final `EscrowLedger` state.

---

## 4. EARS Requirements

- **REQ-1 (Contract Validation):** WHEN constructing `EscrowEvent` or `EscrowLedger`, THE SYSTEM SHALL enforce `amount_cents >= 0`, `principal_cents > 0`, `held_cents >= 0`, `released_cents >= 0`, `refunded_cents >= 0`, and reject unexpected or malformed fields using Pydantic models.
- **REQ-2 (Open Escrow):** WHEN `open_escrow(principal_cents)` is called with `principal_cents >= 1`, THE SYSTEM SHALL return an `EscrowLedger` with `principal_cents=principal_cents`, `held_cents=principal_cents`, `released_cents=0`, `refunded_cents=0`, `state=EscrowState.FUNDED`, and `applied_event_ids=()`.
- **REQ-3 (Open Escrow Invalid Principal):** WHEN `open_escrow(principal_cents)` is called with `principal_cents < 1`, THE SYSTEM SHALL raise a `ValueError`.
- **REQ-4 (Idempotent Duplicate Event):** WHEN `apply_escrow_event(ledger, event)` is called and `event.event_id` is already present in `ledger.applied_event_ids` in any `EscrowState` (including `CLOSED`), THE SYSTEM SHALL return `ledger` unchanged without raising an error.
- **REQ-5 (Closed State Rejection):** WHEN `apply_escrow_event(ledger, event)` is called on a ledger in `EscrowState.CLOSED` with an unseen `event.event_id`, THE SYSTEM SHALL raise a `ValueError`.
- **REQ-6 (Freeze Transition):** WHEN `apply_escrow_event(ledger, event)` is called with `ActionKind.FREEZE`, `ledger.state == EscrowState.FUNDED`, `event.amount_cents == 0`, and an unseen `event.event_id`, THE SYSTEM SHALL transition `state` to `EscrowState.FROZEN` and append `event.event_id` to `applied_event_ids`.
- **REQ-7 (Invalid Freeze):** WHEN `apply_escrow_event(ledger, event)` is called with `ActionKind.FREEZE` and an unseen `event.event_id`, if `ledger.state != EscrowState.FUNDED` or `event.amount_cents != 0`, THE SYSTEM SHALL raise a `ValueError`.
- **REQ-8 (Unfreeze Transition):** WHEN `apply_escrow_event(ledger, event)` is called with `ActionKind.UNFREEZE`, `ledger.state == EscrowState.FROZEN`, `event.amount_cents == 0`, and an unseen `event.event_id`, THE SYSTEM SHALL transition `state` to `EscrowState.FUNDED` and append `event.event_id` to `applied_event_ids`.
- **REQ-9 (Invalid Unfreeze):** WHEN `apply_escrow_event(ledger, event)` is called with `ActionKind.UNFREEZE` and an unseen `event.event_id`, if `ledger.state != EscrowState.FROZEN` or `event.amount_cents != 0`, THE SYSTEM SHALL raise a `ValueError`.
- **REQ-10 (Release / Refund Transition):** WHEN `apply_escrow_event(ledger, event)` is called with `ActionKind.RELEASE` or `ActionKind.REFUND`, `ledger.state == EscrowState.FUNDED`, `1 <= event.amount_cents <= ledger.held_cents`, and an unseen `event.event_id`, THE SYSTEM SHALL decrement `held_cents` by `event.amount_cents`, increment `released_cents` (for `RELEASE`) or `refunded_cents` (for `REFUND`) by `event.amount_cents`, append `event.event_id` to `applied_event_ids`, and set `state` to `EscrowState.CLOSED` if and only if the resulting `held_cents == 0` (otherwise remaining `EscrowState.FUNDED`).
- **REQ-11 (Invalid Release / Refund):** WHEN `apply_escrow_event(ledger, event)` is called with `ActionKind.RELEASE` or `ActionKind.REFUND` and an unseen `event.event_id`, if `ledger.state != EscrowState.FUNDED` or `event.amount_cents < 1` or `event.amount_cents > ledger.held_cents`, THE SYSTEM SHALL raise a `ValueError`.
- **REQ-12 (Batch Replay):** WHEN `replay_escrow_batch(principal_cents, events)` is called, THE SYSTEM SHALL initialize a ledger via `open_escrow(principal_cents)` and sequentially apply each `EscrowEvent` in `events` via `apply_escrow_event`, returning the resulting `EscrowLedger`.

---

## 5. Acceptance Scenarios

#### Scenario: Open a valid escrow ledger
- **GIVEN** a positive integer `principal_cents = 10000`
- **WHEN** `open_escrow(10000)` is called
- **THEN** it returns an `EscrowLedger` with `principal_cents == 10000`, `held_cents == 10000`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState.FUNDED`, and `applied_event_ids == ()`.

#### Scenario: Reject non-positive principal on open
- **GIVEN** `principal_cents = 0` (or `-500`)
- **WHEN** `open_escrow(principal_cents)` is called
- **THEN** a `ValueError` is raised.

#### Scenario: Partial release and partial refund leading to closure
- **GIVEN** a `FUNDED` ledger with `principal_cents = 1000`, `held_cents = 1000`
- **WHEN** `RELEASE` of `600` cents (`event_id="e1"`) is applied, followed by `REFUND` of `400` cents (`event_id="e2"`)
- **THEN** after `e1`, `held_cents == 400`, `released_cents == 600`, `refunded_cents == 0`, `state == EscrowState.FUNDED`, `applied_event_ids == ("e1",)`
- **AND** after `e2`, `held_cents == 0`, `released_cents == 600`, `refunded_cents == 400`, `state == EscrowState.CLOSED`, `applied_event_ids == ("e1", "e2")`.

#### Scenario: Freeze and unfreeze lifecycle
- **GIVEN** a `FUNDED` ledger with `held_cents = 500`
- **WHEN** `FREEZE` (`amount_cents=0`, `event_id="f1"`) is applied, then `UNFREEZE` (`amount_cents=0`, `event_id="u1"`) is applied
- **THEN** after `f1`, `state == EscrowState.FROZEN` and `applied_event_ids == ("f1",)`
- **AND** after `u1`, `state == EscrowState.FUNDED` and `applied_event_ids == ("f1", "u1")`.

#### Scenario: Reject release or refund while frozen
- **GIVEN** a `FROZEN` ledger with `held_cents = 500`
- **WHEN** `RELEASE` (`amount_cents=100`, `event_id="r1"`) or `REFUND` (`amount_cents=100`, `event_id="r2"`) is applied
- **THEN** a `ValueError` is raised.

#### Scenario: Reject non-zero amount on freeze or unfreeze
- **GIVEN** a `FUNDED` ledger (for `FREEZE`) or `FROZEN` ledger (for `UNFREEZE`)
- **WHEN** `FREEZE` or `UNFREEZE` is applied with `amount_cents = 50` and an unseen `event_id`
- **THEN** a `ValueError` is raised.

#### Scenario: Idempotent duplicate event in any state including CLOSED
- **GIVEN** a ledger in `FUNDED`, `FROZEN`, or `CLOSED` state where `"e1"` is already in `applied_event_ids`
- **WHEN** `apply_escrow_event(ledger, event)` is called with `event.event_id == "e1"`
- **THEN** it returns `ledger` unchanged without raising an error.

#### Scenario: Reject unseen event when CLOSED
- **GIVEN** a ledger in `EscrowState.CLOSED`
- **WHEN** `apply_escrow_event(ledger, event)` is called with an unseen `event_id`
- **THEN** a `ValueError` is raised.

#### Scenario: Reject out-of-bounds release or refund amount
- **GIVEN** a `FUNDED` ledger with `held_cents = 300`
- **WHEN** `RELEASE` or `REFUND` is applied with `amount_cents = 0` or `amount_cents = 301` and an unseen `event_id`
- **THEN** a `ValueError` is raised.

#### Scenario: Batch replay with duplicate and settlement events
- **GIVEN** `principal_cents = 1000` and `events = (FREEZE(0, "e1"), FREEZE(0, "e1"), UNFREEZE(0, "e2"), RELEASE(1000, "e3"), RELEASE(1000, "e3"))`
- **WHEN** `replay_escrow_batch(1000, events)` is called
- **THEN** it returns an `EscrowLedger` with `held_cents == 0`, `released_cents == 1000`, `refunded_cents == 0`, `state == EscrowState.CLOSED`, and `applied_event_ids == ("e1", "e2", "e3")`.
