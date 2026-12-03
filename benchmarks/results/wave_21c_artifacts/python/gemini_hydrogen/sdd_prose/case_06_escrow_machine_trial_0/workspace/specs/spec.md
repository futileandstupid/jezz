# Escrow Finite State Machine (FSM) Specification

## 1. Overview

This specification defines the deterministic Escrow Finite State Machine (`escrow_fsm`) for managing escrow funds in exact integer cents across `FUNDED`, `FROZEN`, and `CLOSED` states. All monetary accounting uses exact integer arithmetic to guarantee strict cent conservation (`held_cents + released_cents + refunded_cents == principal_cents`), idempotent event application via `applied_event_ids`, and explicit validation errors (`ValueError`) on invalid transitions or inputs.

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

## 3. Persona User Stories

- **US-1 (Escrow Account Operator):** As an escrow account operator, I want to initialize an escrow ledger with a strictly positive integer principal in cents, so that all held funds start accurately in the `FUNDED` state.
- **US-2 (Dispute & Compliance Officer):** As a dispute and compliance officer, I want to freeze a `FUNDED` escrow and later unfreeze a `FROZEN` escrow using zero-amount control events, so that disbursements or refunds are blocked during investigations.
- **US-3 (Settlement Engine):** As a settlement engine, I want to apply partial or full `RELEASE` and `REFUND` events in exact integer cents to a `FUNDED` escrow, so that funds are conserved and the ledger automatically transitions to `CLOSED` when `held_cents` reaches zero.
- **US-4 (Payment Reconciler):** As a payment reconciler, I want duplicate `event_id` deliveries to be idempotent across any ledger state and unseen events on a `CLOSED` ledger to be rejected, so that batch replays produce a deterministic final ledger state without double-spending.

---

## 4. EARS Requirements

- **REQ-1 (Initialization):** WHEN `open_escrow(principal_cents)` is called with `principal_cents >= 1`, THE SYSTEM SHALL return an `EscrowLedger` with `principal_cents` set to the input, `held_cents == principal_cents`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState.FUNDED`, and `applied_event_ids == ()`.
- **REQ-2 (Invalid Principal):** WHEN `open_escrow(principal_cents)` is called with `principal_cents < 1`, THE SYSTEM SHALL raise a `ValueError`.
- **REQ-3 (Idempotent Duplicate Event):** WHEN `apply_escrow_event(ledger, event)` is called and `event.event_id` is already present in `ledger.applied_event_ids` in any `EscrowState` (`FUNDED`, `FROZEN`, or `CLOSED`), THE SYSTEM SHALL return `ledger` unchanged without mutating balances, state, or `applied_event_ids`.
- **REQ-4 (Closed Ledger Rejection):** WHEN `apply_escrow_event(ledger, event)` is called on a ledger with `ledger.state == EscrowState.CLOSED` and an unseen `event.event_id`, THE SYSTEM SHALL raise a `ValueError`.
- **REQ-5 (Freeze Transition):** WHEN `apply_escrow_event(ledger, event)` is called with `event.action == ActionKind.FREEZE` on an unseen `event.event_id`, THE SYSTEM SHALL require `ledger.state == EscrowState.FUNDED` and `event.amount_cents == 0`, transition `state` to `EscrowState.FROZEN`, and append `event.event_id` to `applied_event_ids`; otherwise THE SYSTEM SHALL raise a `ValueError`.
- **REQ-6 (Unfreeze Transition):** WHEN `apply_escrow_event(ledger, event)` is called with `event.action == ActionKind.UNFREEZE` on an unseen `event.event_id`, THE SYSTEM SHALL require `ledger.state == EscrowState.FROZEN` and `event.amount_cents == 0`, transition `state` to `EscrowState.FUNDED`, and append `event.event_id` to `applied_event_ids`; otherwise THE SYSTEM SHALL raise a `ValueError`.
- **REQ-7 (Release and Refund Transitions):** WHEN `apply_escrow_event(ledger, event)` is called with `event.action` in `{ActionKind.RELEASE, ActionKind.REFUND}` on an unseen `event.event_id`, THE SYSTEM SHALL require `ledger.state == EscrowState.FUNDED` and `1 <= event.amount_cents <= ledger.held_cents`, subtract `event.amount_cents` from `held_cents`, add `event.amount_cents` to `released_cents` (for `RELEASE`) or `refunded_cents` (for `REFUND`), append `event.event_id` to `applied_event_ids`, and set `state` to `EscrowState.CLOSED` if and only if the resulting `held_cents == 0` (otherwise keeping `EscrowState.FUNDED`); otherwise THE SYSTEM SHALL raise a `ValueError`.
- **REQ-8 (Cent Conservation Invariant):** WHEN any valid `open_escrow`, `apply_escrow_event`, or `replay_escrow_batch` operation completes, THE SYSTEM SHALL preserve `held_cents + released_cents + refunded_cents == principal_cents` using exact integer arithmetic.
- **REQ-9 (Batch Replay):** WHEN `replay_escrow_batch(principal_cents, events)` is called, THE SYSTEM SHALL initialize a ledger via `open_escrow(principal_cents)` and sequentially apply each `EscrowEvent` in `events` via `apply_escrow_event`, returning the final `EscrowLedger`.

---

## 5. Acceptance Scenarios

#### Scenario: Open escrow with valid principal
- **GIVEN** a positive integer `principal_cents = 10_000`
- **WHEN** `open_escrow(10_000)` is called
- **THEN** the returned `EscrowLedger` has `principal_cents == 10_000`, `held_cents == 10_000`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState.FUNDED`, and `applied_event_ids == ()`.

#### Scenario: Reject non-positive principal on open
- **GIVEN** a non-positive integer `principal_cents = 0` (or `-500`)
- **WHEN** `open_escrow(principal_cents)` is called
- **THEN** the system raises `ValueError`.

#### Scenario: Partial release followed by full refund closes escrow
- **GIVEN** a `FUNDED` ledger with `principal_cents = 1_000` and `held_cents = 1_000`
- **WHEN** `RELEASE` of `400` cents (`event_id="e1"`) is applied, followed by `REFUND` of `600` cents (`event_id="e2"`)
- **THEN** after `e1`, `held_cents == 600`, `released_cents == 400`, `refunded_cents == 0`, `state == EscrowState.FUNDED`, and `applied_event_ids == ("e1",)`
- **AND** after `e2`, `held_cents == 0`, `released_cents == 400`, `refunded_cents == 600`, `state == EscrowState.CLOSED`, and `applied_event_ids == ("e1", "e2")`.

#### Scenario: Freeze and unfreeze cycle
- **GIVEN** a `FUNDED` ledger with `held_cents = 500`
- **WHEN** `FREEZE` with `amount_cents = 0` (`event_id="f1"`) is applied, and then `UNFREEZE` with `amount_cents = 0` (`event_id="u1"`) is applied
- **THEN** after `f1`, `state == EscrowState.FROZEN` and `held_cents == 500`
- **AND** after `u1`, `state == EscrowState.FUNDED` and `applied_event_ids == ("f1", "u1")`.

#### Scenario: Reject invalid freeze/unfreeze amounts or states
- **GIVEN** a `FUNDED` ledger
- **WHEN** `FREEZE` is applied with `amount_cents = 10` or `UNFREEZE` is applied while `FUNDED`
- **THEN** the system raises `ValueError`.

#### Scenario: Reject release or refund while frozen or exceeding held_cents
- **GIVEN** a `FROZEN` ledger with `held_cents = 500`, or a `FUNDED` ledger with `held_cents = 500`
- **WHEN** `RELEASE` of `100` is attempted on the `FROZEN` ledger, or `RELEASE` of `0` or `501` is attempted on the `FUNDED` ledger
- **THEN** the system raises `ValueError`.

#### Scenario: Idempotent duplicate event_id across any state
- **GIVEN** a ledger (whether `FUNDED`, `FROZEN`, or `CLOSED`) whose `applied_event_ids` already contains `"e1"`
- **WHEN** `apply_escrow_event` is called again with an `EscrowEvent` having `event_id == "e1"`
- **THEN** the system returns the exact `ledger` unchanged.

#### Scenario: Closed ledger rejects unseen event_id
- **GIVEN** a `CLOSED` ledger with `applied_event_ids == ("e1",)`
- **WHEN** `apply_escrow_event` is called with an unseen `event_id == "e2"`
- **THEN** the system raises `ValueError`.

#### Scenario: Batch replay with duplicate events
- **GIVEN** `principal_cents = 1_000` and a tuple of events `(e1_freeze, e1_freeze, e2_unfreeze, e3_release_1000)`
- **WHEN** `replay_escrow_batch(1_000, events)` is called
- **THEN** the returned `EscrowLedger` has `state == EscrowState.CLOSED`, `held_cents == 0`, `released_cents == 1_000`, `refunded_cents == 0`, and `applied_event_ids == ("e1", "e2", "e3")`.
