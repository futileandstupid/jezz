# Specification: Deterministic Escrow Finite-State Machine (`escrow_fsm`)

## 1. Overview & Governance

This specification defines the `escrow_fsm` Python 3.14 package for managing deterministic, idempotent, integer-exact escrow ledger lifecycles and batch reconciliation.

### Target Files
- `src/escrow_fsm/contracts.py`
- `src/escrow_fsm/transitions.py`
- `src/escrow_fsm/reconciler.py`
- `tests/test_escrow_fsm.py`

### Constitutional Alignment
- **Article I (Specification Primacy):** All module paths, class/enum names, field names, defaults, and function signatures in Section 3 are authoritative.
- **Article II (Type Safety & Data Modeling):** Python 3.14 explicit type annotations; `pydantic.BaseModel` for structured records and `enum.StrEnum` for closed enumerations.
- **Article III (Exact Financial & Integer Arithmetic):** All monetary quantities are represented strictly as integer cents (`int`); floating-point arithmetic (`float`) is prohibited, and `held_cents + released_cents + refunded_cents == principal_cents` is strictly conserved across every state transition.
- **Article IV (Security & Input Containment):** Models reject unexpected/extra fields (`extra="forbid"`) and invalid/malformed field values; non-integer or boolean monetary values are rejected.
- **Article V (Fault Handling & Bounded Execution):** Invalid inputs and illegal state transitions raise descriptive `ValueError` exceptions without swallowing errors; batch replay iterates linearly over a bounded tuple of events.
- **Article VI (Cohesion & Clean Control Flow):** Contracts, state transitions, and batch reconciliation are separated into dedicated modules; transition dispatch prefers lookup tables over long `if/elif` chains.
- **Article VII (Verification & Task Completion):** Comprehensive `pytest` coverage in `tests/test_escrow_fsm.py` verifies all normal flows, idempotency, invariants, and error edge cases.

---

## 2. Persona User Stories

### US-1: Open a Funded Escrow Account
**As a** Payments Platform Engineer,
**I want** to initialize an escrow ledger from a positive integer principal in cents,
**so that** every escrow starts in a valid `FUNDED` state with exact cent accounting and zero prior applied events.

### US-2: Execute Validated Escrow Lifecycle Transitions
**As a** Settlement Service,
**I want** to apply `RELEASE`, `REFUND`, `FREEZE`, and `UNFREEZE` events to an escrow ledger with strict state and amount rules,
**so that** funds cannot be overdrawn, frozen funds cannot move, and the escrow automatically transitions to `CLOSED` once `held_cents` reaches `0`.

### US-3: Guarantee Idempotent Event Processing
**As a** Distributed Queue Consumer,
**I want** duplicate `event_id` deliveries in any escrow state (`FUNDED`, `FROZEN`, or `CLOSED`) to return the ledger unchanged,
**so that** at-least-once message delivery never double-releases, double-refunds, or fails replays.

### US-4: Reconcile Escrow Event Batches Deterministically
**As a** Financial Reconciliation Auditor,
**I want** to replay an ordered tuple of `EscrowEvent` records against an initial principal,
**so that** I can deterministically reconstruct the authoritative final `EscrowLedger` and verify exact cent conservation.

---

## 3. Public Module, Type, and Function Signatures

### 3.1 `src/escrow_fsm/contracts.py`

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

**Contract Invariants:**
- `EscrowEvent.amount_cents` MUST be an exact `int` `>= 0` (rejecting `bool`, `float`, and negative integers).
- `EscrowLedger.principal_cents` MUST be an exact `int` `> 0`.
- `EscrowLedger.held_cents`, `released_cents`, and `refunded_cents` MUST be exact `int` `>= 0`.
- Conservation invariant: `held_cents + released_cents + refunded_cents == principal_cents`.
- Terminal state invariant: `state == EscrowState.CLOSED` if and only if `held_cents == 0`.
- Both `EscrowEvent` and `EscrowLedger` are immutable (`frozen=True`) and reject unknown fields (`extra="forbid"`).

### 3.2 `src/escrow_fsm/transitions.py`

```python
def open_escrow(principal_cents: int) -> EscrowLedger: ...

def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger: ...
```

### 3.3 `src/escrow_fsm/reconciler.py`

```python
def replay_escrow_batch(
    principal_cents: int,
    events: tuple[EscrowEvent, ...],
) -> EscrowLedger: ...
```

---

## 4. EARS Requirements

### 4.1 Contracts & Data Validation
- **REQ-01 (Event Validation):** WHEN an `EscrowEvent` is constructed with an empty `event_id`, an unknown `action`, a negative `amount_cents`, a non-integer/boolean `amount_cents`, or unexpected extra fields, THE SYSTEM SHALL reject construction with a validation error (`ValueError` / `pydantic.ValidationError`).
- **REQ-02 (Ledger Conservation):** WHEN an `EscrowLedger` is constructed, THE SYSTEM SHALL enforce that `principal_cents > 0`, `held_cents >= 0`, `released_cents >= 0`, `refunded_cents >= 0`, `held_cents + released_cents + refunded_cents == principal_cents`, and `state == EscrowState.CLOSED` if and only if `held_cents == 0`.

### 4.2 Opening an Escrow (`open_escrow`)
- **REQ-03 (Valid Opening):** WHEN `open_escrow(principal_cents)` is called with an integer `principal_cents >= 1`, THE SYSTEM SHALL return an `EscrowLedger` with `principal_cents=principal_cents`, `held_cents=principal_cents`, `released_cents=0`, `refunded_cents=0`, `state=EscrowState.FUNDED`, and `applied_event_ids=()`.
- **REQ-04 (Invalid Principal):** IF `principal_cents < 1` or `principal_cents` is not a strict integer (including `bool` or `float`), WHEN `open_escrow(principal_cents)` is called, THE SYSTEM SHALL raise `ValueError`.

### 4.3 Event Application (`apply_escrow_event`)
- **REQ-05 (Idempotent Duplicate Handling):** WHEN `apply_escrow_event(ledger, event)` is called and `event.event_id` is already present in `ledger.applied_event_ids` in any state (`FUNDED`, `FROZEN`, or `CLOSED`), THE SYSTEM SHALL return `ledger` unchanged without mutating balances, state, or `applied_event_ids`.
- **REQ-06 (Closed State Rejection):** WHILE `ledger.state == EscrowState.CLOSED`, WHEN an unseen `event` (whose `event_id` is not in `ledger.applied_event_ids`) is passed to `apply_escrow_event`, THE SYSTEM SHALL raise `ValueError`.
- **REQ-07 (Freeze Transition):** WHILE `ledger.state == EscrowState.FUNDED`, WHEN an unseen `FREEZE` event with `amount_cents == 0` is applied, THE SYSTEM SHALL return a new `EscrowLedger` with `state=EscrowState.FROZEN`, unchanged cent balances, and `event.event_id` appended to `applied_event_ids`.
- **REQ-08 (Invalid Freeze):** IF `ledger.state != EscrowState.FUNDED` OR `event.amount_cents != 0`, WHEN an unseen `FREEZE` event is applied, THE SYSTEM SHALL raise `ValueError`.
- **REQ-09 (Unfreeze Transition):** WHILE `ledger.state == EscrowState.FROZEN`, WHEN an unseen `UNFREEZE` event with `amount_cents == 0` is applied, THE SYSTEM SHALL return a new `EscrowLedger` with `state=EscrowState.FUNDED`, unchanged cent balances, and `event.event_id` appended to `applied_event_ids`.
- **REQ-10 (Invalid Unfreeze):** IF `ledger.state != EscrowState.FROZEN` OR `event.amount_cents != 0`, WHEN an unseen `UNFREEZE` event is applied, THE SYSTEM SHALL raise `ValueError`.
- **REQ-11 (Release Transition):** WHILE `ledger.state == EscrowState.FUNDED`, WHEN an unseen `RELEASE` event with `1 <= event.amount_cents <= ledger.held_cents` is applied, THE SYSTEM SHALL return a new `EscrowLedger` with `held_cents = ledger.held_cents - event.amount_cents`, `released_cents = ledger.released_cents + event.amount_cents`, `refunded_cents = ledger.refunded_cents`, `state = EscrowState.CLOSED` if the new `held_cents == 0` else `EscrowState.FUNDED`, and `event.event_id` appended to `applied_event_ids`.
- **REQ-12 (Refund Transition):** WHILE `ledger.state == EscrowState.FUNDED`, WHEN an unseen `REFUND` event with `1 <= event.amount_cents <= ledger.held_cents` is applied, THE SYSTEM SHALL return a new `EscrowLedger` with `held_cents = ledger.held_cents - event.amount_cents`, `released_cents = ledger.released_cents`, `refunded_cents = ledger.refunded_cents + event.amount_cents`, `state = EscrowState.CLOSED` if the new `held_cents == 0` else `EscrowState.FUNDED`, and `event.event_id` appended to `applied_event_ids`.
- **REQ-13 (Invalid Release or Refund):** IF `ledger.state != EscrowState.FUNDED` OR `event.amount_cents < 1` OR `event.amount_cents > ledger.held_cents`, WHEN an unseen `RELEASE` or `REFUND` event is applied, THE SYSTEM SHALL raise `ValueError`.
- **REQ-14 (Exact Integer Arithmetic & Immutability):** THE SYSTEM SHALL perform all balance updates using exact Python integer arithmetic and return a new `EscrowLedger` instance without mutating the input `ledger`.

### 4.4 Batch Reconciliation (`replay_escrow_batch`)
- **REQ-15 (Batch Replay):** WHEN `replay_escrow_batch(principal_cents, events)` is called, THE SYSTEM SHALL initialize a ledger via `open_escrow(principal_cents)` and sequentially apply each `EscrowEvent` in `events` via `apply_escrow_event`, returning the resulting `EscrowLedger`.
- **REQ-16 (Empty Batch):** WHEN `replay_escrow_batch(principal_cents, ())` is called with an empty `events` tuple, THE SYSTEM SHALL return the newly opened `FUNDED` `EscrowLedger`.
- **REQ-17 (Fail-Fast Batch Validation):** IF `principal_cents` is invalid OR any unseen event in `events` violates transition rules, WHEN `replay_escrow_batch` executes, THE SYSTEM SHALL raise `ValueError` immediately.

---

## 5. Acceptance Scenarios

#### Scenario: Open a valid escrow ledger
- **GIVEN** a principal amount of `10000` cents
- **WHEN** `open_escrow(10000)` is called
- **THEN** an `EscrowLedger` is returned with `principal_cents=10000`, `held_cents=10000`, `released_cents=0`, `refunded_cents=0`, `state=EscrowState.FUNDED`, and `applied_event_ids=()`

#### Scenario: Reject non-positive principal on open
- **GIVEN** a principal amount of `0` or `-500`
- **WHEN** `open_escrow(principal_cents)` is called
- **THEN** a `ValueError` is raised

#### Scenario: Partial release followed by remaining refund closes the escrow
- **GIVEN** a `FUNDED` ledger opened with `principal_cents=1000`
- **WHEN** `RELEASE(event_id="e1", amount_cents=600)` is applied, followed by `REFUND(event_id="e2", amount_cents=400)`
- **THEN** after `e1`, `held_cents=400`, `released_cents=600`, `refunded_cents=0`, `state=EscrowState.FUNDED`, `applied_event_ids=("e1",)`
- **AND** after `e2`, `held_cents=0`, `released_cents=600`, `refunded_cents=400`, `state=EscrowState.CLOSED`, `applied_event_ids=("e1", "e2")`

#### Scenario: Freeze and unfreeze a funded escrow
- **GIVEN** a `FUNDED` ledger with `held_cents=500`
- **WHEN** `FREEZE(event_id="f1", amount_cents=0)` is applied, followed by `UNFREEZE(event_id="u1", amount_cents=0)`
- **THEN** after `f1`, `state=EscrowState.FROZEN` and `held_cents=500`
- **AND** after `u1`, `state=EscrowState.FUNDED`, `held_cents=500`, and `applied_event_ids=("f1", "u1")`

#### Scenario: Duplicate event_id is idempotent in FUNDED, FROZEN, and CLOSED states
- **GIVEN** a ledger that has already applied `event_id="e1"`
- **WHEN** an event with `event_id="e1"` is re-applied while the ledger is in `FUNDED`, `FROZEN`, or `CLOSED` state
- **THEN** `apply_escrow_event` returns the exact same `ledger` unchanged without raising `ValueError` or duplicating `"e1"` in `applied_event_ids`

#### Scenario: Unseen event rejected when escrow is CLOSED
- **GIVEN** a `CLOSED` ledger with `applied_event_ids=("e1",)`
- **WHEN** an unseen event (`event_id="e2"`) of any `ActionKind` (`RELEASE`, `REFUND`, `FREEZE`, `UNFREEZE`) is applied
- **THEN** a `ValueError` is raised

#### Scenario: Invalid freeze or unfreeze arguments and states are rejected
- **GIVEN** a `FUNDED` ledger
- **WHEN** `FREEZE` is applied with `amount_cents=100`, OR `UNFREEZE` is applied while `FUNDED`
- **THEN** a `ValueError` is raised
- **AND** GIVEN a `FROZEN` ledger
- **WHEN** `FREEZE` is applied again, OR `UNFREEZE` is applied with `amount_cents=50`, OR `RELEASE`/`REFUND` is applied while `FROZEN`
- **THEN** a `ValueError` is raised

#### Scenario: Invalid release or refund amounts are rejected
- **GIVEN** a `FUNDED` ledger with `held_cents=500`
- **WHEN** `RELEASE` or `REFUND` is applied with `amount_cents=0` or `amount_cents=501`
- **THEN** a `ValueError` is raised

#### Scenario: Batch replay reconciles mixed events including duplicates
- **GIVEN** `principal_cents=2500` and `events=(FREEZE(f1), FREEZE(f1), UNFREEZE(u1), RELEASE(r1, 1000), RELEASE(r1, 1000), REFUND(rf1, 1500), REFUND(rf1, 1500))`
- **WHEN** `replay_escrow_batch(2500, events)` is called
- **THEN** the returned `EscrowLedger` has `principal_cents=2500`, `held_cents=0`, `released_cents=1000`, `refunded_cents=1500`, `state=EscrowState.CLOSED`, and `applied_event_ids=("f1", "u1", "r1", "rf1")`

#### Scenario: Unexpected fields are rejected by Pydantic models
- **GIVEN** a payload with an unknown attribute `unexpected_field=123`
- **WHEN** constructing `EscrowEvent` or `EscrowLedger`
- **THEN** validation fails with `ValidationError` (a subclass of `ValueError`)
