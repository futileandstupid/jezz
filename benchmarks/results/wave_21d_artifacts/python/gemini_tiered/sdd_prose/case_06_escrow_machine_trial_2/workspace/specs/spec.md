# Specification: Escrow Finite State Machine (`escrow_fsm`)

## 1. Overview

This specification defines the `escrow_fsm` package—a deterministic, idempotent, integer-exact finite state machine (FSM) for managing escrow accounts from initial funding through freezes, unfreezes, partial or full releases, refunds, and terminal closure, along with batch reconciliation replay.

### Target Files
- `src/escrow_fsm/contracts.py`
- `src/escrow_fsm/transitions.py`
- `src/escrow_fsm/reconciler.py`
- `tests/test_escrow_fsm.py`

### Architectural & Constitutional Constraints
- **Python Target**: Python 3.14 with explicit type annotations on all public and private functions/methods.
- **Data Modeling**: `enum.StrEnum` for discrete states and action kinds; `pydantic.BaseModel` for structured records with strict field containment (`extra="forbid"`, immutable/frozen models).
- **Exact Integer Arithmetic**: All monetary values are represented strictly as integer cents (`int`). Floating-point arithmetic (`float`) is strictly prohibited; `held_cents + released_cents + refunded_cents == principal_cents` must hold at every state.
- **Fault Handling**: Invalid inputs, invalid state transitions, or out-of-range amounts must raise descriptive `ValueError` exceptions without silently swallowing errors.
- **Control Flow**: Transition dispatch should use a lookup table rather than a long `if/elif` chain.

---

## 2. Public Module, Type, and Function Signatures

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

## 3. User Stories

### US-1: Open a Funded Escrow Ledger
**As a** settlement operator,  
**I want** to initialize an escrow ledger with a positive integer principal in cents,  
**so that** all funds start safely held in the `funded` state with zero released and zero refunded cents.

### US-2: Enforce Idempotent Event Processing
**As a** distributed payments engineer,  
**I want** duplicate `event_id` deliveries to be ignored in any escrow state (including `closed`),  
**so that** at-least-once message delivery never double-releases, double-refunds, or fails on retried events.

### US-3: Release and Refund Funds with Exact Cent Conservation
**As a** treasury specialist,  
**I want** to release or refund whole-cent amounts from a `funded` escrow and automatically transition to `closed` when `held_cents` reaches zero,  
**so that** partial and full settlements strictly conserve principal cents and prevent further mutations once closed.

### US-4: Freeze and Unfreeze Disputed Escrows
**As a** compliance analyst,  
**I want** to freeze a `funded` escrow and later unfreeze a `frozen` escrow using zero-cent administrative events,  
**so that** disbursements are halted during dispute review and cleanly resumed afterward.

### US-5: Reconcile Escrow State via Deterministic Batch Replay
**As a** ledger auditor,  
**I want** to replay an ordered tuple of escrow events against an initial principal,  
**so that** I can deterministically reconstruct and verify the final `EscrowLedger` state.

---

## 4. EARS Requirements

### 4.1 Contracts & Data Validation (`contracts.py`)
- **REQ-01**: THE SYSTEM SHALL define `EscrowState(StrEnum)` with members `FUNDED = "funded"`, `FROZEN = "frozen"`, and `CLOSED = "closed"`.
- **REQ-02**: THE SYSTEM SHALL define `ActionKind(StrEnum)` with members `RELEASE = "release"`, `REFUND = "refund"`, `FREEZE = "freeze"`, and `UNFREEZE = "unfreeze"`.
- **REQ-03**: THE SYSTEM SHALL define `EscrowEvent(BaseModel)` with fields `event_id: str` (non-empty), `action: ActionKind`, and `amount_cents: int = 0` (`>= 0`), rejecting unexpected extra fields (`extra="forbid"`).
- **REQ-04**: THE SYSTEM SHALL define `EscrowLedger(BaseModel)` with fields `principal_cents: int` (`> 0`), `held_cents: int` (`>= 0`), `released_cents: int` (`>= 0`), `refunded_cents: int` (`>= 0`), `state: EscrowState`, and `applied_event_ids: tuple[str, ...] = ()`, rejecting unexpected extra fields (`extra="forbid"`).
- **REQ-05**: WHEN an `EscrowLedger` is instantiated, THE SYSTEM SHALL enforce the exact integer conservation invariant `held_cents + released_cents + refunded_cents == principal_cents` and raise `ValueError` if violated.
- **REQ-06**: WHEN `EscrowEvent` or `EscrowLedger` receives a boolean or non-integer value for any monetary cent field, THE SYSTEM SHALL reject it with a validation error (no implicit float/bool coercion for cent amounts).

### 4.2 Opening an Escrow (`transitions.open_escrow`)
- **REQ-07**: WHEN `open_escrow(principal_cents)` is called with an integer `principal_cents >= 1`, THE SYSTEM SHALL return an `EscrowLedger` with `principal_cents=principal_cents`, `held_cents=principal_cents`, `released_cents=0`, `refunded_cents=0`, `state=EscrowState.FUNDED`, and `applied_event_ids=()`.
- **REQ-08**: WHEN `open_escrow(principal_cents)` is called with `principal_cents < 1`, a boolean, or a non-integer value, THE SYSTEM SHALL raise `ValueError`.

### 4.3 Event Application & State Transitions (`transitions.apply_escrow_event`)
- **REQ-09**: WHEN `apply_escrow_event(ledger, event)` is called and `event.event_id` is already present in `ledger.applied_event_ids` (regardless of whether `ledger.state` is `FUNDED`, `FROZEN`, or `CLOSED`), THE SYSTEM SHALL return `ledger` unchanged without raising an error.
- **REQ-10**: WHILE `ledger.state` is `EscrowState.CLOSED`, WHEN an unseen `event` (`event.event_id` not in `ledger.applied_event_ids`) is applied, THE SYSTEM SHALL raise `ValueError`.
- **REQ-11**: WHEN `event.action` is `ActionKind.FREEZE` for an unseen `event_id`, IF `ledger.state` is `EscrowState.FUNDED` and `event.amount_cents == 0`, THEN THE SYSTEM SHALL return a new `EscrowLedger` with `state=EscrowState.FROZEN`, unchanged balances, and `event.event_id` appended to `applied_event_ids`; OTHERWISE THE SYSTEM SHALL raise `ValueError`.
- **REQ-12**: WHEN `event.action` is `ActionKind.UNFREEZE` for an unseen `event_id`, IF `ledger.state` is `EscrowState.FROZEN` and `event.amount_cents == 0`, THEN THE SYSTEM SHALL return a new `EscrowLedger` with `state=EscrowState.FUNDED`, unchanged balances, and `event.event_id` appended to `applied_event_ids`; OTHERWISE THE SYSTEM SHALL raise `ValueError`.
- **REQ-13**: WHEN `event.action` is `ActionKind.RELEASE` for an unseen `event_id`, IF `ledger.state` is `EscrowState.FUNDED` and `1 <= event.amount_cents <= ledger.held_cents`, THEN THE SYSTEM SHALL return a new `EscrowLedger` with `held_cents = ledger.held_cents - event.amount_cents`, `released_cents = ledger.released_cents + event.amount_cents`, `state = EscrowState.CLOSED` if the new `held_cents == 0` else `EscrowState.FUNDED`, and `event.event_id` appended to `applied_event_ids`; OTHERWISE THE SYSTEM SHALL raise `ValueError`.
- **REQ-14**: WHEN `event.action` is `ActionKind.REFUND` for an unseen `event_id`, IF `ledger.state` is `EscrowState.FUNDED` and `1 <= event.amount_cents <= ledger.held_cents`, THEN THE SYSTEM SHALL return a new `EscrowLedger` with `held_cents = ledger.held_cents - event.amount_cents`, `refunded_cents = ledger.refunded_cents + event.amount_cents`, `state = EscrowState.CLOSED` if the new `held_cents == 0` else `EscrowState.FUNDED`, and `event.event_id` appended to `applied_event_ids`; OTHERWISE THE SYSTEM SHALL raise `ValueError`.
- **REQ-15**: THE SYSTEM SHALL NOT mutate the input `ledger` instance in place; every accepted transition shall produce a new `EscrowLedger`.

### 4.4 Batch Reconciliation (`reconciler.replay_escrow_batch`)
- **REQ-16**: WHEN `replay_escrow_batch(principal_cents, events)` is called, THE SYSTEM SHALL initialize the ledger via `open_escrow(principal_cents)` and sequentially apply each `EscrowEvent` in `events` using `apply_escrow_event`, returning the resulting `EscrowLedger`.
- **REQ-17**: WHEN `events` is empty (`()`), THE SYSTEM SHALL return the freshly opened `FUNDED` `EscrowLedger`.
- **REQ-18**: WHEN any event in `events` is invalid for the current ledger state, THE SYSTEM SHALL propagate `ValueError` immediately without swallowing the exception.

---

## 5. Acceptance Scenarios

#### Scenario: Open escrow with valid principal
- **GIVEN** a positive integer `principal_cents = 10_000`
- **WHEN** `open_escrow(10_000)` is called
- **THEN** it returns an `EscrowLedger` with `principal_cents == 10_000`, `held_cents == 10_000`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState.FUNDED`, and `applied_event_ids == ()`.

#### Scenario: Reject non-positive principal when opening escrow
- **GIVEN** `principal_cents = 0` or `principal_cents = -500`
- **WHEN** `open_escrow(principal_cents)` is called
- **THEN** the system raises `ValueError`.

#### Scenario: Partial release keeps escrow funded and conserves cents
- **GIVEN** a `FUNDED` ledger with `principal_cents = 10_000` and `held_cents = 10_000`
- **WHEN** `apply_escrow_event` receives `EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=4_000)`
- **THEN** the returned ledger has `held_cents == 6_000`, `released_cents == 4_000`, `refunded_cents == 0`, `state == EscrowState.FUNDED`, and `applied_event_ids == ("e1",)`.

#### Scenario: Final refund draining held balance transitions to closed
- **GIVEN** a `FUNDED` ledger with `principal_cents = 10_000`, `held_cents = 6_000`, `released_cents = 4_000`, and `applied_event_ids = ("e1",)`
- **WHEN** `apply_escrow_event` receives `EscrowEvent(event_id="e2", action=ActionKind.REFUND, amount_cents=6_000)`
- **THEN** the returned ledger has `held_cents == 0`, `released_cents == 4_000`, `refunded_cents == 6_000`, `state == EscrowState.CLOSED`, and `applied_event_ids == ("e1", "e2")`.

#### Scenario: Freeze and unfreeze cycle with zero-cent events
- **GIVEN** a `FUNDED` ledger with `held_cents = 5_000`
- **WHEN** `FREEZE` (`event_id="f1", amount_cents=0`) is applied followed by `UNFREEZE` (`event_id="u1", amount_cents=0`)
- **THEN** the ledger transitions `FUNDED -> FROZEN -> FUNDED`, preserves `held_cents == 5_000`, and records `applied_event_ids == ("f1", "u1")`.

#### Scenario: Duplicate event_id is idempotent in any state including CLOSED
- **GIVEN** a `CLOSED` ledger with `applied_event_ids = ("e1", "e2")`
- **WHEN** `apply_escrow_event` is called again with an event whose `event_id == "e2"`
- **THEN** the system returns the ledger unchanged without raising `ValueError`.

#### Scenario: Unseen event rejected on CLOSED ledger
- **GIVEN** a `CLOSED` ledger with `applied_event_ids = ("e1",)`
- **WHEN** `apply_escrow_event` is called with an unseen `event_id = "e2"` (for any `ActionKind`)
- **THEN** the system raises `ValueError`.

#### Scenario: Invalid transitions and invalid amounts are rejected
- **GIVEN** a `FROZEN` ledger or a `FUNDED` ledger with `held_cents = 1_000`
- **WHEN** any of the following is attempted with an unseen `event_id`:
  - `RELEASE` or `REFUND` while `FROZEN`
  - `FREEZE` while `FROZEN`, or `UNFREEZE` while `FUNDED`
  - `FREEZE` or `UNFREEZE` with `amount_cents > 0`
  - `RELEASE` or `REFUND` with `amount_cents == 0` or `amount_cents > held_cents`
- **THEN** the system raises `ValueError`.

#### Scenario: Batch replay reconciles mixed events and duplicates deterministically
- **GIVEN** `principal_cents = 10_000` and a tuple of events: `[FREEZE("e1", 0), FREEZE("e1", 0), UNFREEZE("e2", 0), RELEASE("e3", 3_000), RELEASE("e3", 3_000), REFUND("e4", 7_000), REFUND("e4", 7_000)]`
- **WHEN** `replay_escrow_batch(10_000, events)` is called
- **THEN** it returns a `CLOSED` `EscrowLedger` with `held_cents == 0`, `released_cents == 3_000`, `refunded_cents == 7_000`, and `applied_event_ids == ("e1", "e2", "e3", "e4")`.

#### Scenario: Contract models reject unexpected extra fields
- **GIVEN** raw input containing an unknown field `{"event_id": "e1", "action": "freeze", "amount_cents": 0, "unexpected": 1}`
- **WHEN** validating `EscrowEvent.model_validate(...)`
- **THEN** Pydantic raises a `ValidationError` (subclass of `ValueError`).
