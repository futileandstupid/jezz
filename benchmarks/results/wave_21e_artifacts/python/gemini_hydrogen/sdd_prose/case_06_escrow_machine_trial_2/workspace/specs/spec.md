# Specification: Escrow Finite State Machine (`escrow_fsm`)

## 1. Overview

This specification defines a deterministic, idempotent Escrow Finite State Machine (`escrow_fsm`) for managing held principal funds in exact integer cents across `FUNDED`, `FROZEN`, and `CLOSED` lifecycle states. All monetary accounting uses exact integer arithmetic (`int`) so that `held_cents + released_cents + refunded_cents == principal_cents` is strictly conserved across every valid transition and batch replay.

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
from pydantic import BaseModel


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
    amount_cents: int = 0  # >= 0


class EscrowLedger(BaseModel):
    principal_cents: int  # > 0
    held_cents: int  # >= 0
    released_cents: int  # >= 0
    refunded_cents: int  # >= 0
    state: EscrowState
    applied_event_ids: tuple[str, ...] = ()
```

### `src/escrow_fsm/transitions.py`

```python
from escrow_fsm.contracts import EscrowEvent, EscrowLedger


def open_escrow(principal_cents: int) -> EscrowLedger:
    """Initialize a FUNDED escrow ledger with principal_cents >= 1."""
    ...


def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Apply a single EscrowEvent to an EscrowLedger, enforcing FSM rules and idempotency."""
    ...
```

### `src/escrow_fsm/reconciler.py`

```python
from escrow_fsm.contracts import EscrowEvent, EscrowLedger


def replay_escrow_batch(
    principal_cents: int,
    events: tuple[EscrowEvent, ...],
) -> EscrowLedger:
    """Open an escrow with principal_cents and replay a tuple of EscrowEvent records in order."""
    ...
```

---

## 3. User Stories

- **US-1 (Escrow Initialization)**: As a **payment platform operator**, I want to open an escrow account with a positive integer principal in cents, so that funds are tracked accurately without floating-point rounding errors.
- **US-2 (Idempotent Event Processing)**: As a **distributed ledger consumer**, I want duplicate `event_id` submissions to return the existing ledger unchanged in any state, so that at-least-once message delivery never double-spends or corrupts state.
- **US-3 (Dispute Freeze & Unfreeze)**: As a **compliance officer**, I want to freeze a `FUNDED` escrow and later unfreeze a `FROZEN` escrow, so that releases and refunds are halted during a dispute investigation.
- **US-4 (Partial and Full Payouts)**: As a **settlement engine**, I want to release or refund integer cent amounts from a `FUNDED` escrow up to `held_cents`, automatically closing the escrow when `held_cents` reaches `0`, so that funds are strictly conserved and settled accounts cannot accept further unseen events.
- **US-5 (Batch Reconciliation)**: As a **reconciliation service**, I want to replay an ordered tuple of escrow events against an initial principal, so that I can deterministically reconstruct the final `EscrowLedger` state.

---

## 4. EARS Requirements

### Data Contracts & Input Validation
- **REQ-01**: WHEN constructing an `EscrowEvent`, THE SYSTEM SHALL require `event_id: str` (non-empty), `action: ActionKind`, and `amount_cents: int >= 0` (defaulting to `0`), and SHALL reject unexpected/extra fields or non-integer amounts.
- **REQ-02**: WHEN constructing an `EscrowLedger`, THE SYSTEM SHALL require `principal_cents: int > 0`, `held_cents: int >= 0`, `released_cents: int >= 0`, `refunded_cents: int >= 0`, `state: EscrowState`, and `applied_event_ids: tuple[str, ...] = ()`, and SHALL reject unexpected/extra fields.

### Escrow Opening (`open_escrow`)
- **REQ-03**: WHEN `open_escrow(principal_cents)` is called with `principal_cents >= 1`, THE SYSTEM SHALL return an `EscrowLedger` with `held_cents == principal_cents`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState.FUNDED`, and `applied_event_ids == ()`.
- **REQ-04**: WHEN `open_escrow(principal_cents)` is called with `principal_cents < 1`, THE SYSTEM SHALL raise a descriptive `ValueError`.

### Idempotency & Closed State Guards (`apply_escrow_event`)
- **REQ-05**: WHEN `apply_escrow_event(ledger, event)` is called with an `event.event_id` already present in `ledger.applied_event_ids`, THE SYSTEM SHALL return `ledger` unchanged regardless of `ledger.state` (including `FUNDED`, `FROZEN`, and `CLOSED`).
- **REQ-06**: WHEN `apply_escrow_event(ledger, event)` is called while `ledger.state == EscrowState.CLOSED` with an unseen `event.event_id`, THE SYSTEM SHALL raise a descriptive `ValueError`.

### Freeze & Unfreeze Transitions (`apply_escrow_event`)
- **REQ-07**: WHEN `event.action == ActionKind.FREEZE`, `ledger.state == EscrowState.FUNDED`, and `event.amount_cents == 0`, THE SYSTEM SHALL return a new `EscrowLedger` with `state == EscrowState.FROZEN` and `event.event_id` appended to `applied_event_ids`.
- **REQ-08**: WHEN `event.action == ActionKind.FREEZE` and either `ledger.state != EscrowState.FUNDED` or `event.amount_cents != 0`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-09**: WHEN `event.action == ActionKind.UNFREEZE`, `ledger.state == EscrowState.FROZEN`, and `event.amount_cents == 0`, THE SYSTEM SHALL return a new `EscrowLedger` with `state == EscrowState.FUNDED` and `event.event_id` appended to `applied_event_ids`.
- **REQ-10**: WHEN `event.action == ActionKind.UNFREEZE` and either `ledger.state != EscrowState.FROZEN` or `event.amount_cents != 0`, THE SYSTEM SHALL raise a descriptive `ValueError`.

### Release & Refund Transitions (`apply_escrow_event`)
- **REQ-11**: WHEN `event.action` is `ActionKind.RELEASE` or `ActionKind.REFUND`, `ledger.state == EscrowState.FUNDED`, and `1 <= event.amount_cents <= ledger.held_cents`, THE SYSTEM SHALL subtract `event.amount_cents` from `held_cents`, add `event.amount_cents` to `released_cents` (for `RELEASE`) or `refunded_cents` (for `REFUND`), append `event.event_id` to `applied_event_ids`, and set `state = EscrowState.CLOSED` if and only if the resulting `held_cents == 0` (otherwise keeping `state = EscrowState.FUNDED`).
- **REQ-12**: WHEN `event.action` is `ActionKind.RELEASE` or `ActionKind.REFUND` and `ledger.state != EscrowState.FUNDED` or `event.amount_cents < 1` or `event.amount_cents > ledger.held_cents`, THE SYSTEM SHALL raise a descriptive `ValueError`.

### Batch Replay (`replay_escrow_batch`)
- **REQ-13**: WHEN `replay_escrow_batch(principal_cents, events)` is called, THE SYSTEM SHALL initialize the ledger via `open_escrow(principal_cents)` and sequentially apply every event in `events` via `apply_escrow_event`, returning the resulting `EscrowLedger` with exact cent conservation (`held_cents + released_cents + refunded_cents == principal_cents`).

---

## 5. Acceptance Scenarios

#### Scenario: Open valid escrow ledger
- **GIVEN** a positive integer `principal_cents = 10_000`
- **WHEN** `open_escrow(10_000)` is called
- **THEN** the returned `EscrowLedger` has `principal_cents == 10_000`, `held_cents == 10_000`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState.FUNDED`, and `applied_event_ids == ()`

#### Scenario: Reject non-positive principal on open
- **GIVEN** a non-positive integer `principal_cents = 0` (or `-500`)
- **WHEN** `open_escrow(principal_cents)` is called
- **THEN** a `ValueError` is raised

#### Scenario: Partial release followed by full refund closes escrow
- **GIVEN** a `FUNDED` ledger with `principal_cents = 10_000` and `held_cents = 10_000`
- **WHEN** `RELEASE` of `4_000` (`evt-1`) is applied, followed by `REFUND` of `6_000` (`evt-2`)
- **THEN** after `evt-1`, `held_cents == 6_000`, `released_cents == 4_000`, `refunded_cents == 0`, and `state == EscrowState.FUNDED`
- **AND** after `evt-2`, `held_cents == 0`, `released_cents == 4_000`, `refunded_cents == 6_000`, `state == EscrowState.CLOSED`, and `applied_event_ids == ("evt-1", "evt-2")`

#### Scenario: Duplicate event_id is idempotent in any state
- **GIVEN** a ledger (whether `FUNDED`, `FROZEN`, or `CLOSED`) whose `applied_event_ids` already contains `"evt-1"`
- **WHEN** `apply_escrow_event(ledger, event)` is called with `event.event_id == "evt-1"`
- **THEN** the exact unchanged `ledger` is returned without error and without duplicating `"evt-1"` in `applied_event_ids`

#### Scenario: Unseen event rejected when CLOSED
- **GIVEN** a `CLOSED` ledger with `applied_event_ids == ("evt-1",)`
- **WHEN** `apply_escrow_event(ledger, event)` is called with an unseen `event.event_id == "evt-2"`
- **THEN** a `ValueError` is raised

#### Scenario: Freeze and unfreeze lifecycle
- **GIVEN** a `FUNDED` ledger
- **WHEN** `FREEZE` with `amount_cents == 0` (`evt-f`) is applied, then `UNFREEZE` with `amount_cents == 0` (`evt-u`) is applied
- **THEN** after `evt-f`, `state == EscrowState.FROZEN`
- **AND** after `evt-u`, `state == EscrowState.FUNDED` and `applied_event_ids == ("evt-f", "evt-u")`

#### Scenario: Freeze/Unfreeze with non-zero amount or invalid state is rejected
- **GIVEN** a `FUNDED` ledger
- **WHEN** `FREEZE` with `amount_cents == 100` is applied, OR `UNFREEZE` is applied while `FUNDED`, OR `RELEASE`/`REFUND` is applied while `FROZEN`
- **THEN** a `ValueError` is raised

#### Scenario: Over-release or zero-amount release/refund is rejected
- **GIVEN** a `FUNDED` ledger with `held_cents = 500`
- **WHEN** `RELEASE` or `REFUND` is applied with `amount_cents == 0` or `amount_cents == 501`
- **THEN** a `ValueError` is raised

#### Scenario: Batch replay reconciles events deterministically
- **GIVEN** `principal_cents = 5_000` and `events = (FREEZE(evt-1, 0), UNFREEZE(evt-2, 0), RELEASE(evt-3, 2_000), RELEASE(evt-3, 2_000), REFUND(evt-4, 3_000))`
- **WHEN** `replay_escrow_batch(principal_cents, events)` is called
- **THEN** the returned `EscrowLedger` has `held_cents == 0`, `released_cents == 2_000`, `refunded_cents == 3_000`, `state == EscrowState.CLOSED`, and `applied_event_ids == ("evt-1", "evt-2", "evt-3", "evt-4")`
