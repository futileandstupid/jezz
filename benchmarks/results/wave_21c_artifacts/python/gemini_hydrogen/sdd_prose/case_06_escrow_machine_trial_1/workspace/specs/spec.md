# Specification: Escrow Finite-State Machine (`escrow_fsm`)

## 1. Overview

The `escrow_fsm` package implements an immutable, deterministic, integer-cent finite-state machine (FSM) for managing escrow lifecycles. It enforces strict cent conservation (`held_cents + released_cents + refunded_cents == principal_cents`), idempotent event application by `event_id`, and fail-fast validation via `ValueError` on invalid state transitions or amounts.

### Target Files
- `src/escrow_fsm/contracts.py`
- `src/escrow_fsm/transitions.py`
- `src/escrow_fsm/reconciler.py`
- `tests/test_escrow_fsm.py`

---

## 2. User Stories

### US-1: Escrow Initialization
As a **payments engineer**, I want to open an escrow ledger with a positive integer `principal_cents`, so that funds are initially held in the `FUNDED` state with exact cent accounting.

### US-2: Idempotent Event Application
As a **distributed systems operator**, I want duplicate `event_id` submissions to return the existing `EscrowLedger` unchanged regardless of current state, so that at-least-once message delivery never double-applies releases, refunds, or state transitions.

### US-3: Dispute Freeze & Unfreeze
As a **compliance reviewer**, I want to freeze a `FUNDED` escrow (`FROZEN`) and later unfreeze it back to `FUNDED` with zero-cent events, so that payouts and refunds are paused during dispute investigation.

### US-4: Partial and Full Settlement (Release / Refund)
As a **settlement service**, I want to release or refund positive integer cent amounts up to `held_cents` while the escrow is `FUNDED`, automatically transitioning to `CLOSED` when `held_cents` reaches `0`, so that principal conservation is strictly preserved.

### US-5: Batch Replay & Reconciliation
As a **reconciliation job**, I want to replay an ordered tuple of `EscrowEvent` records from an initial `principal_cents` into a final `EscrowLedger`, so that historical event logs can be deterministically audited.

---

## 3. Public Module, Type, and Function Signatures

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
    event_id: str = Field(min_length=1)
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
def open_escrow(principal_cents: int) -> EscrowLedger:
    ...

def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    ...
```

### `src/escrow_fsm/reconciler.py`
```python
def replay_escrow_batch(
    principal_cents: int,
    events: tuple[EscrowEvent, ...],
) -> EscrowLedger:
    ...
```

---

## 4. EARS Requirements

- **REQ-1 (Initialization)**: WHEN `open_escrow(principal_cents)` is called with `principal_cents >= 1`, THE SYSTEM SHALL return an `EscrowLedger` with `principal_cents == principal_cents`, `held_cents == principal_cents`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState.FUNDED`, and `applied_event_ids == ()`.
- **REQ-2 (Invalid Initialization)**: WHEN `open_escrow(principal_cents)` is called with `principal_cents < 1` (or non-integer/boolean), THE SYSTEM SHALL raise `ValueError`.
- **REQ-3 (Strict Schema Containment)**: WHEN `EscrowEvent` or `EscrowLedger` receives unexpected/extra JSON fields or invalid field constraints (`amount_cents < 0`, `principal_cents <= 0`, empty `event_id`), THE SYSTEM SHALL reject the input with a validation error.
- **REQ-4 (Idempotency Across All States)**: WHEN `apply_escrow_event(ledger, event)` is called and `event.event_id` is already present in `ledger.applied_event_ids`, THE SYSTEM SHALL return `ledger` unchanged regardless of `ledger.state` (`FUNDED`, `FROZEN`, or `CLOSED`).
- **REQ-5 (Closed Terminal State)**: WHEN `apply_escrow_event(ledger, event)` is called with an unseen `event.event_id` while `ledger.state == EscrowState.CLOSED`, THE SYSTEM SHALL raise `ValueError`.
- **REQ-6 (Freeze Transition)**: WHEN `apply_escrow_event(ledger, event)` is called with an unseen `event_id`, `event.action == ActionKind.FREEZE`, `ledger.state == EscrowState.FUNDED`, and `event.amount_cents == 0`, THE SYSTEM SHALL return a new `EscrowLedger` with `state == EscrowState.FROZEN` and `event.event_id` appended to `applied_event_ids`.
- **REQ-7 (Invalid Freeze)**: WHEN `apply_escrow_event(ledger, event)` is called with an unseen `event_id` and `event.action == ActionKind.FREEZE` while `ledger.state != EscrowState.FUNDED` or `event.amount_cents != 0`, THE SYSTEM SHALL raise `ValueError`.
- **REQ-8 (Unfreeze Transition)**: WHEN `apply_escrow_event(ledger, event)` is called with an unseen `event_id`, `event.action == ActionKind.UNFREEZE`, `ledger.state == EscrowState.FROZEN`, and `event.amount_cents == 0`, THE SYSTEM SHALL return a new `EscrowLedger` with `state == EscrowState.FUNDED` and `event.event_id` appended to `applied_event_ids`.
- **REQ-9 (Invalid Unfreeze)**: WHEN `apply_escrow_event(ledger, event)` is called with an unseen `event_id` and `event.action == ActionKind.UNFREEZE` while `ledger.state != EscrowState.FROZEN` or `event.amount_cents != 0`, THE SYSTEM SHALL raise `ValueError`.
- **REQ-10 (Release & Refund Transitions)**: WHEN `apply_escrow_event(ledger, event)` is called with an unseen `event_id`, `event.action` in `{ActionKind.RELEASE, ActionKind.REFUND}`, `ledger.state == EscrowState.FUNDED`, and `1 <= event.amount_cents <= ledger.held_cents`, THE SYSTEM SHALL subtract `event.amount_cents` from `held_cents`, add `event.amount_cents` to `released_cents` (for `RELEASE`) or `refunded_cents` (for `REFUND`), append `event.event_id` to `applied_event_ids`, and set `state` to `EscrowState.CLOSED` if and only if the resulting `held_cents == 0` (otherwise keeping `EscrowState.FUNDED`).
- **REQ-11 (Invalid Release / Refund)**: WHEN `apply_escrow_event(ledger, event)` is called with an unseen `event_id` and `event.action` in `{ActionKind.RELEASE, ActionKind.REFUND}` while `ledger.state != EscrowState.FUNDED`, `event.amount_cents < 1`, or `event.amount_cents > ledger.held_cents`, THE SYSTEM SHALL raise `ValueError`.
- **REQ-12 (Exact Integer Conservation)**: THE SYSTEM SHALL use exact integer arithmetic (`int`) for all cent balances and maintain the invariant `held_cents + released_cents + refunded_cents == principal_cents` across all valid transitions.
- **REQ-13 (Batch Replay)**: WHEN `replay_escrow_batch(principal_cents, events)` is called, THE SYSTEM SHALL initialize the ledger via `open_escrow(principal_cents)` and sequentially apply each `EscrowEvent` in `events` via `apply_escrow_event`, returning the final `EscrowLedger`.

---

## 5. Acceptance Scenarios

#### Scenario: Open escrow with valid principal
- GIVEN `principal_cents = 10000`
- WHEN `open_escrow(10000)` is called
- THEN the returned `EscrowLedger` has `principal_cents == 10000`, `held_cents == 10000`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState.FUNDED`, and `applied_event_ids == ()`.

#### Scenario: Open escrow rejects non-positive principal
- GIVEN `principal_cents = 0` (or `-50`)
- WHEN `open_escrow(principal_cents)` is called
- THEN `ValueError` is raised.

#### Scenario: Partial release keeps escrow FUNDED
- GIVEN a `FUNDED` ledger with `principal_cents = 1000` and `held_cents = 1000`
- WHEN `apply_escrow_event` is called with `EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=400)`
- THEN `held_cents == 600`, `released_cents == 400`, `refunded_cents == 0`, `state == EscrowState.FUNDED`, and `applied_event_ids == ("e1",)`.

#### Scenario: Remaining refund closes escrow
- GIVEN a `FUNDED` ledger with `principal_cents = 1000`, `held_cents = 600`, `released_cents = 400`, and `applied_event_ids = ("e1",)`
- WHEN `apply_escrow_event` is called with `EscrowEvent(event_id="e2", action=ActionKind.REFUND, amount_cents=600)`
- THEN `held_cents == 0`, `released_cents == 400`, `refunded_cents == 600`, `state == EscrowState.CLOSED`, and `applied_event_ids == ("e1", "e2")`.

#### Scenario: Freeze and unfreeze cycle
- GIVEN a `FUNDED` ledger
- WHEN `apply_escrow_event` is called with `EscrowEvent(event_id="f1", action=ActionKind.FREEZE, amount_cents=0)`
- THEN `state == EscrowState.FROZEN` and `applied_event_ids` includes `"f1"`
- WHEN `apply_escrow_event` is subsequently called with `EscrowEvent(event_id="u1", action=ActionKind.UNFREEZE, amount_cents=0)`
- THEN `state == EscrowState.FUNDED` and `applied_event_ids` includes `"u1"`.

#### Scenario: Freeze with non-zero amount is rejected
- GIVEN a `FUNDED` ledger
- WHEN `apply_escrow_event` is called with `EscrowEvent(event_id="f2", action=ActionKind.FREEZE, amount_cents=100)`
- THEN `ValueError` is raised.

#### Scenario: Release while FROZEN is rejected
- GIVEN a `FROZEN` ledger with `held_cents = 500`
- WHEN `apply_escrow_event` is called with `EscrowEvent(event_id="r1", action=ActionKind.RELEASE, amount_cents=100)`
- THEN `ValueError` is raised.

#### Scenario: Duplicate event_id is idempotent in any state including CLOSED
- GIVEN a `CLOSED` ledger with `applied_event_ids = ("e1", "e2")`
- WHEN `apply_escrow_event` is called with `EscrowEvent(event_id="e2", action=ActionKind.REFUND, amount_cents=600)`
- THEN the exact `ledger` is returned unchanged without raising `ValueError`.

#### Scenario: Unseen event in CLOSED state is rejected
- GIVEN a `CLOSED` ledger with `applied_event_ids = ("e1",)`
- WHEN `apply_escrow_event` is called with an unseen `EscrowEvent(event_id="e99", action=ActionKind.FREEZE, amount_cents=0)`
- THEN `ValueError` is raised.

#### Scenario: Over-release exceeding held_cents is rejected
- GIVEN a `FUNDED` ledger with `held_cents = 300`
- WHEN `apply_escrow_event` is called with `EscrowEvent(event_id="r2", action=ActionKind.RELEASE, amount_cents=301)`
- THEN `ValueError` is raised.

#### Scenario: Batch replay with duplicate events and final settlement
- GIVEN `principal_cents = 1000` and `events = (freeze("f1"), unfreeze("u1"), release("r1", 400), release("r1", 400), refund("rf1", 600))`
- WHEN `replay_escrow_batch(1000, events)` is called
- THEN the returned `EscrowLedger` has `state == EscrowState.CLOSED`, `held_cents == 0`, `released_cents == 400`, `refunded_cents == 600`, and `applied_event_ids == ("f1", "u1", "r1", "rf1")`.
