# Specification: Escrow Finite State Machine (`escrow_fsm`)

## 1. Overview

The `escrow_fsm` package implements a deterministic, integer-exact finite state machine (FSM) and batch reconciler for financial escrow accounts in Python 3.14. It enforces strict conservation of funds (`held_cents + released_cents + refunded_cents == principal_cents`), idempotent event application by `event_id`, strict schema validation via Pydantic `BaseModel` and `enum.StrEnum`, and descriptive `ValueError` fault handling.

### Target Files
- `src/escrow_fsm/contracts.py` — Domain enums (`EscrowState`, `ActionKind`) and Pydantic models (`EscrowEvent`, `EscrowLedger`).
- `src/escrow_fsm/transitions.py` — Escrow initialization (`open_escrow`) and single-event FSM transition engine (`apply_escrow_event`).
- `src/escrow_fsm/reconciler.py` — Deterministic batch replay (`replay_escrow_batch`).
- `tests/test_escrow_fsm.py` — Comprehensive `pytest` unit test suite.

---

## 2. Persona User Stories

### US-1: Escrow Opening
**As a** settlement engineer,
**I want** to open an escrow ledger with a strictly positive integer principal in cents,
**so that** the ledger starts in the `FUNDED` state with all funds accounted for in `held_cents` and zero floating-point drift.

### US-2: Fund Release and Refund
**As a** marketplace payment processor,
**I want** to release or refund exact integer cent amounts from a `FUNDED` escrow ledger,
**so that** funds move accurately to `released_cents` or `refunded_cents` and the escrow automatically transitions to `CLOSED` when `held_cents` reaches zero.

### US-3: Dispute Freeze and Unfreeze
**As a** compliance and risk operator,
**I want** to freeze a `FUNDED` escrow ledger and later unfreeze a `FROZEN` ledger with zero-amount control events,
**so that** fund disbursements are blocked during dispute investigation and resumed cleanly once resolved.

### US-4: Idempotent Event Replay and Batch Reconciliation
**As a** ledger reconciliation service,
**I want** duplicate `event_id` events to be ignored across all states (including `CLOSED`) and batches of events to be replayed deterministically from the initial principal,
**so that** at-least-once event delivery never double-spends funds or corrupts ledger state.

### US-5: Strict Schema & Invariant Enforcement
**As a** security and reliability auditor,
**I want** malformed payloads, unexpected JSON fields, negative amounts, and illegal state transitions to be rejected immediately with clear `ValueError` / Pydantic validation errors,
**so that** invalid inputs never silently corrupt financial records.

---

## 3. EARS Requirements

### 3.1 Contracts & Data Modeling (`src/escrow_fsm/contracts.py`)
- **REQ-01:** THE SYSTEM SHALL define `EscrowState(StrEnum)` with members `FUNDED = "funded"`, `FROZEN = "frozen"`, and `CLOSED = "closed"`.
- **REQ-02:** THE SYSTEM SHALL define `ActionKind(StrEnum)` with members `RELEASE = "release"`, `REFUND = "refund"`, `FREEZE = "freeze"`, and `UNFREEZE = "unfreeze"`.
- **REQ-03:** THE SYSTEM SHALL define `EscrowEvent(BaseModel)` with fields `event_id: str`, `action: ActionKind`, and `amount_cents: int = 0` constrained to `amount_cents >= 0`, rejecting unexpected extra fields (`extra="forbid"`).
- **REQ-04:** THE SYSTEM SHALL define `EscrowLedger(BaseModel)` with fields `principal_cents: int` (`> 0`), `held_cents: int` (`>= 0`), `released_cents: int` (`>= 0`), `refunded_cents: int` (`>= 0`), `state: EscrowState`, and `applied_event_ids: tuple[str, ...] = ()`, rejecting unexpected extra fields (`extra="forbid"`).
- **REQ-05:** THE SYSTEM SHALL enforce exact integer arithmetic (`int`, never `float`) for all monetary cent fields and enforce the conservation invariant `held_cents + released_cents + refunded_cents == principal_cents` on `EscrowLedger`.

### 3.2 Escrow Opening & State Transitions (`src/escrow_fsm/transitions.py`)
- **REQ-06:** WHEN `open_escrow(principal_cents)` is called with `principal_cents >= 1`, THE SYSTEM SHALL return an `EscrowLedger` with `principal_cents=principal_cents`, `held_cents=principal_cents`, `released_cents=0`, `refunded_cents=0`, `state=EscrowState.FUNDED`, and `applied_event_ids=()`.
- **REQ-07:** IF `open_escrow(principal_cents)` is called with `principal_cents < 1` (or a non-integer/boolean value), THEN THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-08:** WHEN `apply_escrow_event(ledger, event)` is called and `event.event_id` is already present in `ledger.applied_event_ids` (regardless of whether `ledger.state` is `FUNDED`, `FROZEN`, or `CLOSED`), THE SYSTEM SHALL return `ledger` unchanged without mutating balances, state, or `applied_event_ids`.
- **REQ-09:** WHILE `ledger.state == EscrowState.CLOSED`, WHEN `apply_escrow_event(ledger, event)` receives an unseen `event.event_id`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-10:** WHEN `apply_escrow_event(ledger, event)` receives an unseen `ActionKind.FREEZE` event, IF `ledger.state == EscrowState.FUNDED` and `event.amount_cents == 0`, THEN THE SYSTEM SHALL return a new `EscrowLedger` with `state=EscrowState.FROZEN`, identical balances, and `event.event_id` appended to `applied_event_ids`; OTHERWISE THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-11:** WHEN `apply_escrow_event(ledger, event)` receives an unseen `ActionKind.UNFREEZE` event, IF `ledger.state == EscrowState.FROZEN` and `event.amount_cents == 0`, THEN THE SYSTEM SHALL return a new `EscrowLedger` with `state=EscrowState.FUNDED`, identical balances, and `event.event_id` appended to `applied_event_ids`; OTHERWISE THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-12:** WHEN `apply_escrow_event(ledger, event)` receives an unseen `ActionKind.RELEASE` event, IF `ledger.state == EscrowState.FUNDED` and `1 <= event.amount_cents <= ledger.held_cents`, THEN THE SYSTEM SHALL return a new `EscrowLedger` with `held_cents = ledger.held_cents - event.amount_cents`, `released_cents = ledger.released_cents + event.amount_cents`, `refunded_cents = ledger.refunded_cents`, `state = EscrowState.CLOSED` if the new `held_cents == 0` else `EscrowState.FUNDED`, and `event.event_id` appended to `applied_event_ids`; OTHERWISE THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-13:** WHEN `apply_escrow_event(ledger, event)` receives an unseen `ActionKind.REFUND` event, IF `ledger.state == EscrowState.FUNDED` and `1 <= event.amount_cents <= ledger.held_cents`, THEN THE SYSTEM SHALL return a new `EscrowLedger` with `held_cents = ledger.held_cents - event.amount_cents`, `released_cents = ledger.released_cents`, `refunded_cents = ledger.refunded_cents + event.amount_cents`, `state = EscrowState.CLOSED` if the new `held_cents == 0` else `EscrowState.FUNDED`, and `event.event_id` appended to `applied_event_ids`; OTHERWISE THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-14:** THE SYSTEM SHALL dispatch action handlers in `transitions.py` using a clean lookup table keyed by `ActionKind` rather than a long `if/elif` chain, and SHALL NOT mutate the input `ledger` in place.

### 3.3 Batch Reconciliation (`src/escrow_fsm/reconciler.py`)
- **REQ-15:** WHEN `replay_escrow_batch(principal_cents, events)` is called, THE SYSTEM SHALL initialize a ledger via `open_escrow(principal_cents)` and sequentially apply each `EscrowEvent` in `events` via `apply_escrow_event`, returning the resulting `EscrowLedger`.
- **REQ-16:** WHEN `replay_escrow_batch(principal_cents, ())` is called with an empty `events` tuple, THE SYSTEM SHALL return the newly opened `FUNDED` `EscrowLedger`.
- **REQ-17:** IF any event in `events` is invalid for the current ledger state during `replay_escrow_batch`, THEN THE SYSTEM SHALL propagate the descriptive `ValueError` without swallowing exceptions.

---

## 4. Exact Public Module, Type, and Function Signatures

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

### `tests/test_escrow_fsm.py`
Unit tests using `pytest` covering all contracts, state transitions, conservation invariants, idempotency, batch reconciliation, and error cases.

---

## 5. Acceptance Scenarios

#### Scenario: Open escrow with valid principal
GIVEN a positive integer `principal_cents = 10000`
WHEN `open_escrow(10000)` is called
THEN it returns an `EscrowLedger` with `principal_cents=10000`, `held_cents=10000`, `released_cents=0`, `refunded_cents=0`, `state=EscrowState.FUNDED`, and `applied_event_ids=()`.

#### Scenario: Reject non-positive principal on open
GIVEN `principal_cents = 0` or `principal_cents = -500`
WHEN `open_escrow(principal_cents)` is called
THEN it raises `ValueError`.

#### Scenario: Partial release keeps escrow funded
GIVEN a `FUNDED` ledger with `principal_cents=10000` and `held_cents=10000`
WHEN `apply_escrow_event` is called with `EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=4000)`
THEN the returned ledger has `held_cents=6000`, `released_cents=4000`, `refunded_cents=0`, `state=EscrowState.FUNDED`, and `applied_event_ids=("e1",)`.

#### Scenario: Final release or refund closes escrow
GIVEN a `FUNDED` ledger with `principal_cents=10000`, `held_cents=6000`, `released_cents=4000`, `refunded_cents=0`, and `applied_event_ids=("e1",)`
WHEN `apply_escrow_event` is called with `EscrowEvent(event_id="e2", action=ActionKind.REFUND, amount_cents=6000)`
THEN the returned ledger has `held_cents=0`, `released_cents=4000`, `refunded_cents=6000`, `state=EscrowState.CLOSED`, and `applied_event_ids=("e1", "e2")`, conserving `held_cents + released_cents + refunded_cents == 10000`.

#### Scenario: Reject release or refund with out-of-range amount
GIVEN a `FUNDED` ledger with `held_cents=5000`
WHEN `apply_escrow_event` is called with `ActionKind.RELEASE` or `ActionKind.REFUND` and `amount_cents=0` or `amount_cents=5001`
THEN it raises `ValueError`.

#### Scenario: Freeze and unfreeze transitions with zero amount
GIVEN a `FUNDED` ledger with `held_cents=5000`
WHEN `apply_escrow_event` is called with `EscrowEvent(event_id="f1", action=ActionKind.FREEZE, amount_cents=0)`
THEN the ledger transitions to `EscrowState.FROZEN` with `applied_event_ids=("f1",)` and unchanged balances;
AND WHEN `apply_escrow_event` is then called with `EscrowEvent(event_id="u1", action=ActionKind.UNFREEZE, amount_cents=0)`
THEN the ledger transitions back to `EscrowState.FUNDED` with `applied_event_ids=("f1", "u1")` and unchanged balances.

#### Scenario: Reject freeze or unfreeze with non-zero amount or invalid state
GIVEN a `FUNDED` ledger
WHEN `FREEZE` is applied with `amount_cents=100` OR `UNFREEZE` is applied while `FUNDED`
THEN `apply_escrow_event` raises `ValueError`.
GIVEN a `FROZEN` ledger
WHEN `FREEZE`, `RELEASE`, or `REFUND` is applied OR `UNFREEZE` is applied with `amount_cents=100`
THEN `apply_escrow_event` raises `ValueError`.

#### Scenario: Duplicate event_id is idempotent in any state including CLOSED
GIVEN a ledger in `FUNDED`, `FROZEN`, or `CLOSED` state whose `applied_event_ids` contains `"e1"`
WHEN `apply_escrow_event` is called again with an `EscrowEvent` having `event_id="e1"`
THEN `apply_escrow_event` returns the exact `ledger` unchanged without raising an error.

#### Scenario: Unseen event rejected in CLOSED state
GIVEN a `CLOSED` ledger with `applied_event_ids=("e1",)`
WHEN `apply_escrow_event` is called with an unseen `event_id="e2"` for any `ActionKind`
THEN it raises `ValueError`.

#### Scenario: Batch reconciliation replays events deterministically
GIVEN `principal_cents = 10000` and a tuple of events: `RELEASE 3000 (e1)`, duplicate `RELEASE 3000 (e1)`, `FREEZE 0 (e2)`, `UNFREEZE 0 (e3)`, `REFUND 7000 (e4)`, duplicate `REFUND 7000 (e4)`
WHEN `replay_escrow_batch(10000, events)` is called
THEN it returns a `CLOSED` `EscrowLedger` with `held_cents=0`, `released_cents=3000`, `refunded_cents=7000`, and `applied_event_ids=("e1", "e2", "e3", "e4")`.

#### Scenario: Strict Pydantic schema and conservation validation
GIVEN invalid inputs such as negative `amount_cents`, unexpected extra JSON keys on `EscrowEvent` or `EscrowLedger`, or an `EscrowLedger` whose `held_cents + released_cents + refunded_cents != principal_cents`
WHEN constructing the model
THEN Pydantic raises a `ValidationError` (which is a subclass of `ValueError`).
