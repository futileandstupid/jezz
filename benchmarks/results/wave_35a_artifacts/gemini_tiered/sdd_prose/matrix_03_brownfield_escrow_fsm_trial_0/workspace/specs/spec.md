# Specification: Deterministic Escrow Finite State Machine (`escrow_fsm`)

## 1. Overview & Scope

This specification defines a type-safe, deterministic, integer-exact Escrow Finite State Machine (FSM) and batch reconciler for managing escrowed funds in integer cents. It replaces the unrenovated legacy implementation in `src/escrow_fsm/transitions.py` (which relied on untyped dictionaries, an `if/elif` ladder, and `except Exception: pass`) with immutable Pydantic v2 models, `StrEnum` states/actions, lookup-table transition dispatch, strict cent conservation, and idempotent event application.

### Target Files
- `src/escrow_fsm/contracts.py` — Domain enums (`EscrowState`, `ActionKind`) and validated immutable models (`EscrowEvent`, `EscrowLedger`).
- `src/escrow_fsm/transitions.py` — Pure state-machine constructors and transition logic (`open_escrow`, `apply_escrow_event`) using dispatch tables.
- `src/escrow_fsm/reconciler.py` — Deterministic batch replay entrypoint (`replay_escrow_batch`).
- `tests/test_escrow_fsm.py` — Comprehensive `pytest` test suite covering normal flows, idempotency, invariants, and error cases.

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
    model_config = ConfigDict(frozen=True, extra="forbid")
    event_id: str = Field(min_length=1)
    action: ActionKind
    amount_cents: int = Field(default=0, ge=0)

class EscrowLedger(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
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
def replay_escrow_batch(
    principal_cents: int,
    events: tuple[EscrowEvent, ...],
) -> EscrowLedger: ...
```

---

## 3. Persona User Stories

### US-1: Escrow Opening & Principal Conservation
As a **Treasury Operations Engineer**, I want to open an escrow ledger with a strictly positive integer cent principal, so that funds start in a `funded` state with zero released/refunded cents and guaranteed cent conservation.

### US-2: Dispute Hold (Freeze & Unfreeze)
As a **Risk & Compliance Analyst**, I want to freeze a `funded` escrow and later unfreeze a `frozen` escrow using zero-amount control events, so that disbursements are blocked during a dispute and safely resumed once resolved.

### US-3: Partial and Full Disbursements (Release & Refund)
As a **Settlement Service**, I want to apply exact integer-cent `release` and `refund` events against a `funded` escrow and automatically transition the ledger to `closed` when `held_cents` reaches zero, so that funds are never over-disbursed and every cent is accounted for.

### US-4: Idempotent Event Delivery
As a **Distributed Messaging Consumer**, I want duplicate `event_id` deliveries to return the existing ledger unchanged in any state (including `closed`), so that at-least-once event redelivery never double-spends or fails a reconciled ledger.

### US-5: Deterministic Batch Reconciliation
As a **Financial Reconciliation Auditor**, I want to replay an ordered tuple of `EscrowEvent` records against an initial `principal_cents` value via `replay_escrow_batch`, so that I can deterministically reproduce the exact final `EscrowLedger` state or surface invalid transitions immediately.

---

## 4. EARS Requirements

### Contracts & Validation
- **REQ-001**: THE SYSTEM SHALL define `EscrowState(StrEnum)` with members `FUNDED = "funded"`, `FROZEN = "frozen"`, and `CLOSED = "closed"` in `src/escrow_fsm/contracts.py`.
- **REQ-002**: THE SYSTEM SHALL define `ActionKind(StrEnum)` with members `RELEASE = "release"`, `REFUND = "refund"`, `FREEZE = "freeze"`, and `UNFREEZE = "unfreeze"` in `src/escrow_fsm/contracts.py`.
- **REQ-003**: THE SYSTEM SHALL define `EscrowEvent(BaseModel)` with fields `event_id: str` (non-empty), `action: ActionKind`, and `amount_cents: int = 0` (`>= 0`), forbidding unexpected extra fields and disallowing floating-point or boolean values for `amount_cents`.
- **REQ-004**: THE SYSTEM SHALL define `EscrowLedger(BaseModel)` with fields `principal_cents: int` (`> 0`), `held_cents: int` (`>= 0`), `released_cents: int` (`>= 0`), `refunded_cents: int` (`>= 0`), `state: EscrowState`, and `applied_event_ids: tuple[str, ...] = ()`, forbidding unexpected extra fields.
- **REQ-005**: WHEN an `EscrowLedger` is constructed, THE SYSTEM SHALL enforce the exact integer conservation invariant `held_cents + released_cents + refunded_cents == principal_cents` and state/balance consistency (`state == EscrowState.CLOSED` if and only if `held_cents == 0`), raising a validation error (`ValueError`) on violation.

### Opening an Escrow
- **REQ-006**: WHEN `open_escrow(principal_cents)` is called with an integer `principal_cents >= 1`, THE SYSTEM SHALL return an `EscrowLedger` with `principal_cents=principal_cents`, `held_cents=principal_cents`, `released_cents=0`, `refunded_cents=0`, `state=EscrowState.FUNDED`, and `applied_event_ids=()`.
- **REQ-007**: IF `open_escrow(principal_cents)` is called with `principal_cents < 1` or a non-integer/boolean value, THEN THE SYSTEM SHALL raise a descriptive `ValueError`.

### Idempotency & Terminal State
- **REQ-008**: WHEN `apply_escrow_event(ledger, event)` receives an `event` whose `event.event_id` is already in `ledger.applied_event_ids`, THE SYSTEM SHALL return `ledger` unchanged regardless of `ledger.state` (`FUNDED`, `FROZEN`, or `CLOSED`).
- **REQ-009**: WHEN `apply_escrow_event(ledger, event)` is called while `ledger.state == EscrowState.CLOSED` with an unseen `event.event_id`, THE SYSTEM SHALL raise a descriptive `ValueError`.

### Freeze & Unfreeze Transitions
- **REQ-010**: WHEN `apply_escrow_event(ledger, event)` receives an unseen `ActionKind.FREEZE` event while `ledger.state == EscrowState.FUNDED` and `event.amount_cents == 0`, THE SYSTEM SHALL return a new `EscrowLedger` with `state=EscrowState.FROZEN`, unchanged balances, and `event.event_id` appended to `applied_event_ids`.
- **REQ-011**: IF `apply_escrow_event(ledger, event)` receives an unseen `ActionKind.FREEZE` event while `ledger.state != EscrowState.FUNDED` or `event.amount_cents != 0`, THEN THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-012**: WHEN `apply_escrow_event(ledger, event)` receives an unseen `ActionKind.UNFREEZE` event while `ledger.state == EscrowState.FROZEN` and `event.amount_cents == 0`, THE SYSTEM SHALL return a new `EscrowLedger` with `state=EscrowState.FUNDED`, unchanged balances, and `event.event_id` appended to `applied_event_ids`.
- **REQ-013**: IF `apply_escrow_event(ledger, event)` receives an unseen `ActionKind.UNFREEZE` event while `ledger.state != EscrowState.FROZEN` or `event.amount_cents != 0`, THEN THE SYSTEM SHALL raise a descriptive `ValueError`.

### Release & Refund Transitions
- **REQ-014**: WHEN `apply_escrow_event(ledger, event)` receives an unseen `ActionKind.RELEASE` event while `ledger.state == EscrowState.FUNDED` and `1 <= event.amount_cents <= ledger.held_cents`, THE SYSTEM SHALL return a new `EscrowLedger` with `held_cents = ledger.held_cents - event.amount_cents`, `released_cents = ledger.released_cents + event.amount_cents`, `state = EscrowState.CLOSED` if the new `held_cents == 0` else `EscrowState.FUNDED`, and `event.event_id` appended to `applied_event_ids`.
- **REQ-015**: WHEN `apply_escrow_event(ledger, event)` receives an unseen `ActionKind.REFUND` event while `ledger.state == EscrowState.FUNDED` and `1 <= event.amount_cents <= ledger.held_cents`, THE SYSTEM SHALL return a new `EscrowLedger` with `held_cents = ledger.held_cents - event.amount_cents`, `refunded_cents = ledger.refunded_cents + event.amount_cents`, `state = EscrowState.CLOSED` if the new `held_cents == 0` else `EscrowState.FUNDED`, and `event.event_id` appended to `applied_event_ids`.
- **REQ-016**: IF `apply_escrow_event(ledger, event)` receives an unseen `ActionKind.RELEASE` or `ActionKind.REFUND` event while `ledger.state != EscrowState.FUNDED` or `event.amount_cents < 1` or `event.amount_cents > ledger.held_cents`, THEN THE SYSTEM SHALL raise a descriptive `ValueError`.

### Batch Reconciliation & Architecture
- **REQ-017**: WHEN `replay_escrow_batch(principal_cents, events)` is called, THE SYSTEM SHALL initialize a ledger via `open_escrow(principal_cents)` and sequentially fold every event in `events` through `apply_escrow_event`, returning the final `EscrowLedger`.
- **REQ-018**: THE SYSTEM SHALL dispatch transitions in `src/escrow_fsm/transitions.py` using a structured lookup table rather than an `if/elif` chain, SHALL NOT mutate input `EscrowLedger` instances, SHALL NOT use floating-point arithmetic, and SHALL NOT silently swallow exceptions (`except Exception: pass`).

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

#### Scenario: Freeze and unfreeze a funded escrow
- **GIVEN** a `FUNDED` ledger with `held_cents=5_000`
- **WHEN** `apply_escrow_event` applies `EscrowEvent(event_id="e1", action=ActionKind.FREEZE, amount_cents=0)` followed by `EscrowEvent(event_id="e2", action=ActionKind.UNFREEZE, amount_cents=0)`
- **THEN** after `e1` the state is `EscrowState.FROZEN` with `applied_event_ids=("e1",)`, and after `e2` the state is `EscrowState.FUNDED` with `applied_event_ids=("e1", "e2")` and `held_cents=5_000`.

#### Scenario: Reject freeze/unfreeze with non-zero amount or wrong state
- **GIVEN** a `FUNDED` ledger
- **WHEN** `FREEZE` is applied with `amount_cents=100`, OR `UNFREEZE` is applied directly to a `FUNDED` ledger, OR `FREEZE` is applied to an already `FROZEN` ledger
- **THEN** `apply_escrow_event` raises `ValueError` and the original ledger remains unchanged.

#### Scenario: Partial release and partial refund leading to automatic closure
- **GIVEN** a `FUNDED` ledger with `principal_cents=1_000`, `held_cents=1_000`
- **WHEN** `RELEASE` (`event_id="r1"`, `amount_cents=600`) is applied, followed by `REFUND` (`event_id="r2"`, `amount_cents=400`)
- **THEN** after `r1`, `held_cents=400`, `released_cents=600`, `refunded_cents=0`, `state=EscrowState.FUNDED`; after `r2`, `held_cents=0`, `released_cents=600`, `refunded_cents=400`, `state=EscrowState.CLOSED`, and `held_cents + released_cents + refunded_cents == 1_000`.

#### Scenario: Reject invalid disbursement amounts or disbursement while frozen
- **GIVEN** a `FUNDED` ledger with `held_cents=500` or a `FROZEN` ledger with `held_cents=500`
- **WHEN** `RELEASE` or `REFUND` is applied with `amount_cents=0`, or `amount_cents=501` while `FUNDED`, or `amount_cents=100` while `FROZEN`
- **THEN** `apply_escrow_event` raises `ValueError`.

#### Scenario: Idempotent duplicate event_id in FUNDED, FROZEN, and CLOSED states
- **GIVEN** a ledger that has already applied `event_id="e1"` (whether currently `FUNDED`, `FROZEN`, or `CLOSED`)
- **WHEN** `apply_escrow_event` is called again with an event carrying `event_id="e1"`
- **THEN** the exact existing ledger is returned unchanged without raising an error or duplicating `"e1"` in `applied_event_ids`.

#### Scenario: Reject unseen event on CLOSED ledger
- **GIVEN** a `CLOSED` ledger with `held_cents=0` and `applied_event_ids=("e1",)`
- **WHEN** `apply_escrow_event` is called with an unseen `event_id="e2"` (any action)
- **THEN** `apply_escrow_event` raises `ValueError`.

#### Scenario: Reject unexpected JSON/model fields
- **GIVEN** input data for `EscrowEvent` or `EscrowLedger` containing an unknown field (e.g., `"extra_field": 123`)
- **WHEN** the Pydantic model is validated
- **THEN** validation fails with a `ValidationError` (`ValueError`).

#### Scenario: Deterministic batch reconciliation with duplicates and empty batch
- **GIVEN** `principal_cents=1_000` and a batch `events` containing a `FREEZE`, a duplicate of that `FREEZE`, an `UNFREEZE`, a partial `RELEASE` of `300`, a duplicate of that `RELEASE`, and a `REFUND` of `700`
- **WHEN** `replay_escrow_batch(1_000, events)` is called
- **THEN** it returns a `CLOSED` `EscrowLedger` with `held_cents=0`, `released_cents=300`, `refunded_cents=700`, and each unique `event_id` recorded once in order; AND calling `replay_escrow_batch(1_000, ())` returns the freshly opened `FUNDED` ledger.

---

## 6. Governance & Quality Constraints

- **Python Version**: Target Python 3.14 with full static type annotations on all public and private functions.
- **Exact Arithmetic**: Integer cents (`int`) exclusively; no `float` arithmetic anywhere in escrow accounting.
- **Clean Control Flow**: Replace `legacy_apply` in `src/escrow_fsm/transitions.py` with lookup-table dispatch keyed by `ActionKind` (or `(EscrowState, ActionKind)`).
- **Fault Handling**: Never swallow exceptions; raise descriptive `ValueError` on every invalid state transition or argument.
- **Verification**: Provide unit tests in `tests/test_escrow_fsm.py` covering every requirement and acceptance scenario above.
