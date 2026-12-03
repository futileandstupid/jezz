# Specification: Escrow Finite-State Machine (`escrow_fsm`)

## 1. Overview

This specification defines a deterministic, integer-exact escrow finite-state machine (`escrow_fsm`) for Python 3.14. It models escrow lifecycles (`FUNDED`, `FROZEN`, `CLOSED`), idempotent event application, strict cent conservation, and batch event replay.

### Target Files
- `src/escrow_fsm/contracts.py`
- `src/escrow_fsm/transitions.py`
- `src/escrow_fsm/reconciler.py`
- `tests/test_escrow_fsm.py`

---

## 2. User Stories

- **US-1 (Escrow Initialization):** As a payment platform operator, I want to open an escrow ledger with a strictly positive integer principal in cents, so that all funds begin in a `FUNDED` state with exact cent accounting.
- **US-2 (Idempotent Event Processing):** As a distributed settlement service, I want duplicate `event_id` deliveries to return the existing `EscrowLedger` unchanged in any state (including `CLOSED`), so that at-least-once message delivery never double-applies releases, refunds, or state transitions.
- **US-3 (Dispute Freeze & Unfreeze):** As a compliance officer, I want to freeze a `FUNDED` escrow (`FREEZE` with `amount_cents == 0`) and later unfreeze a `FROZEN` escrow (`UNFREEZE` with `amount_cents == 0`), so that funds cannot be released or refunded while a dispute is active.
- **US-4 (Partial & Full Settlement):** As a marketplace payee or payer, I want to release or refund an integer amount between `1` and `held_cents` while `FUNDED`, automatically transitioning the escrow to `CLOSED` if and only if `held_cents` reaches `0`, so that principal cents are strictly conserved (`held_cents + released_cents + refunded_cents == principal_cents`).
- **US-5 (Terminal State Protection):** As an auditor, I want a `CLOSED` escrow to reject any unseen `event_id` with a descriptive `ValueError`, so that settled ledgers remain immutable against new mutations.
- **US-6 (Batch Reconciliation):** As a ledger reconciler, I want to replay a tuple of `EscrowEvent` records against an initial principal via `replay_escrow_batch`, so that I can deterministically reconstruct the final `EscrowLedger` state.

---

## 3. Exact Public Module, Type, and Function Signatures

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

## 4. Functional Requirements (EARS)

- **REQ-01 (Data Contracts & Strict Validation):** WHEN `EscrowEvent` or `EscrowLedger` is instantiated with unexpected extra fields, non-integer amounts, `EscrowEvent.amount_cents < 0`, or `EscrowLedger.principal_cents <= 0`, THE SYSTEM SHALL reject the input with a Pydantic `ValidationError`.
- **REQ-02 (Exact Integer Arithmetic):** WHEN any monetary calculation or balance update is performed, THE SYSTEM SHALL use exact integer arithmetic (`int`) with no floating-point (`float`) operations, conserving `held_cents + released_cents + refunded_cents == principal_cents`.
- **REQ-03 (Open Escrow):** WHEN `open_escrow(principal_cents)` is called with `principal_cents >= 1`, THE SYSTEM SHALL return an `EscrowLedger` with `principal_cents=principal_cents`, `held_cents=principal_cents`, `released_cents=0`, `refunded_cents=0`, `state=EscrowState.FUNDED`, and `applied_event_ids=()`.
- **REQ-04 (Open Escrow Invalid Principal):** WHEN `open_escrow(principal_cents)` is called with `principal_cents < 1` (or non-integer/bool), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-05 (Idempotent Duplicate Event):** WHEN `apply_escrow_event(ledger, event)` is called and `event.event_id` is already present in `ledger.applied_event_ids` in any state (`FUNDED`, `FROZEN`, or `CLOSED`), THE SYSTEM SHALL return `ledger` completely unchanged without raising an error.
- **REQ-06 (Closed State Rejection):** WHEN `apply_escrow_event(ledger, event)` is called with `ledger.state == EscrowState.CLOSED` and `event.event_id` not in `ledger.applied_event_ids`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-07 (Freeze Transition):** WHEN `apply_escrow_event(ledger, event)` is called with an unseen `event_id` and `event.action == ActionKind.FREEZE`, THE SYSTEM SHALL require `ledger.state == EscrowState.FUNDED` and `event.amount_cents == 0`, transitioning `state` to `EscrowState.FROZEN` and appending `event.event_id` to `applied_event_ids`; otherwise THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-08 (Unfreeze Transition):** WHEN `apply_escrow_event(ledger, event)` is called with an unseen `event_id` and `event.action == ActionKind.UNFREEZE`, THE SYSTEM SHALL require `ledger.state == EscrowState.FROZEN` and `event.amount_cents == 0`, transitioning `state` to `EscrowState.FUNDED` and appending `event.event_id` to `applied_event_ids`; otherwise THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-09 (Release & Refund Transitions):** WHEN `apply_escrow_event(ledger, event)` is called with an unseen `event_id` and `event.action` in `{ActionKind.RELEASE, ActionKind.REFUND}`, THE SYSTEM SHALL require `ledger.state == EscrowState.FUNDED` and `1 <= event.amount_cents <= ledger.held_cents`, decrement `held_cents` by `event.amount_cents`, increment `released_cents` (for `RELEASE`) or `refunded_cents` (for `REFUND`) by `event.amount_cents`, set `state` to `EscrowState.CLOSED` if and only if the resulting `held_cents == 0` (remaining `EscrowState.FUNDED` otherwise), and append `event.event_id` to `applied_event_ids`; otherwise THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-10 (Batch Replay):** WHEN `replay_escrow_batch(principal_cents, events)` is called, THE SYSTEM SHALL initialize a ledger via `open_escrow(principal_cents)` and sequentially apply each `EscrowEvent` in `events` via `apply_escrow_event`, returning the resulting `EscrowLedger` (or propagating `ValueError` on the first invalid transition).

---

## 5. Acceptance Scenarios

#### Scenario: Open a valid escrow ledger
- **GIVEN** a positive integer `principal_cents = 10_000`
- **WHEN** `open_escrow(10_000)` is called
- **THEN** it returns an `EscrowLedger` with `principal_cents=10_000`, `held_cents=10_000`, `released_cents=0`, `refunded_cents=0`, `state=EscrowState.FUNDED`, and `applied_event_ids=()`.

#### Scenario: Reject non-positive principal on open
- **GIVEN** `principal_cents = 0` or `principal_cents = -500`
- **WHEN** `open_escrow(principal_cents)` is called
- **THEN** a `ValueError` is raised.

#### Scenario: Partial release and partial refund followed by full closure
- **GIVEN** an open `EscrowLedger` with `principal_cents=1_000`
- **WHEN** `apply_escrow_event` is called with `RELEASE` of `400` (`e1`), then `REFUND` of `350` (`e2`), then `RELEASE` of `250` (`e3`)
- **THEN** after `e1`: `held_cents=600`, `released_cents=400`, `refunded_cents=0`, `state=EscrowState.FUNDED`
- **AND** after `e2`: `held_cents=250`, `released_cents=400`, `refunded_cents=350`, `state=EscrowState.FUNDED`
- **AND** after `e3`: `held_cents=0`, `released_cents=650`, `refunded_cents=350`, `state=EscrowState.CLOSED`, `applied_event_ids=("e1", "e2", "e3")`.

#### Scenario: Freeze and unfreeze lifecycle
- **GIVEN** a `FUNDED` `EscrowLedger` with `held_cents=500`
- **WHEN** `FREEZE` (`e1`, `amount_cents=0`) is applied, followed by `UNFREEZE` (`e2`, `amount_cents=0`)
- **THEN** after `e1`, `state == EscrowState.FROZEN` and `held_cents == 500`
- **AND** after `e2`, `state == EscrowState.FUNDED` and `applied_event_ids == ("e1", "e2")`.

#### Scenario: Reject release or refund while frozen
- **GIVEN** a `FROZEN` `EscrowLedger` with `held_cents=500`
- **WHEN** `apply_escrow_event` is called with an unseen `RELEASE` or `REFUND` event
- **THEN** a `ValueError` is raised.

#### Scenario: Reject freeze or unfreeze with non-zero amount or wrong state
- **GIVEN** a `FUNDED` `EscrowLedger`
- **WHEN** `FREEZE` is called with `amount_cents=10`, or `UNFREEZE` is called while `FUNDED`, or `FREEZE` is called while `FROZEN`
- **THEN** a `ValueError` is raised.

#### Scenario: Reject invalid release/refund amounts
- **GIVEN** a `FUNDED` `EscrowLedger` with `held_cents=500`
- **WHEN** `RELEASE` or `REFUND` is called with `amount_cents=0` or `amount_cents=501`
- **THEN** a `ValueError` is raised.

#### Scenario: Idempotent duplicate event_id in any state including CLOSED
- **GIVEN** an `EscrowLedger` in `FUNDED`, `FROZEN`, or `CLOSED` state whose `applied_event_ids` contains `"e1"`
- **WHEN** `apply_escrow_event` is called with an `EscrowEvent` having `event_id="e1"`
- **THEN** the exact `ledger` is returned unchanged without error.

#### Scenario: Reject unseen event_id in CLOSED state
- **GIVEN** an `EscrowLedger` in `EscrowState.CLOSED`
- **WHEN** `apply_escrow_event` is called with an unseen `event_id`
- **THEN** a `ValueError` is raised.

#### Scenario: Batch replay of events
- **GIVEN** `principal_cents=1_000` and `events=(EscrowEvent(event_id="e1", action=ActionKind.FREEZE), EscrowEvent(event_id="e2", action=ActionKind.UNFREEZE), EscrowEvent(event_id="e1", action=ActionKind.FREEZE), EscrowEvent(event_id="e3", action=ActionKind.RELEASE, amount_cents=1_000))`
- **WHEN** `replay_escrow_batch(1_000, events)` is called
- **THEN** it returns an `EscrowLedger` with `state=EscrowState.CLOSED`, `held_cents=0`, `released_cents=1_000`, `refunded_cents=0`, and `applied_event_ids=("e1", "e2", "e3")`.
