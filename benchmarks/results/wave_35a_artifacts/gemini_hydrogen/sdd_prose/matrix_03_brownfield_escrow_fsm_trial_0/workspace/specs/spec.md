# Specification: Deterministic Escrow Finite-State Machine (`escrow_fsm`)

## Overview

Renovate the legacy untyped escrow transition logic into a strongly typed, deterministic, idempotent, and conservation-safe finite-state machine (FSM) targeting Python 3.14. All monetary values are represented as exact integer cents (`int`), all state transitions are pure and immutable, and all invalid inputs or illegal transitions raise descriptive `ValueError` exceptions without silent exception swallowing.

### Target Files

- `src/escrow_fsm/contracts.py`
- `src/escrow_fsm/transitions.py`
- `src/escrow_fsm/reconciler.py`
- `tests/test_escrow_fsm.py`

---

## Persona User Stories

1. **As a Payments Platform Engineer**, I want strongly typed Pydantic v2 contracts (`EscrowState`, `ActionKind`, `EscrowEvent`, `EscrowLedger`) using `StrEnum` and integer-cent constraints, so that malformed payloads and floating-point rounding errors are rejected at the boundary.
2. **As a Settlement Operator**, I want `open_escrow` and `apply_escrow_event` to enforce strict state-transition rules and exact cent conservation (`principal_cents == held_cents + released_cents + refunded_cents`), so that funds can never be over-released, over-refunded, or mutated in a closed or frozen state.
3. **As an Idempotency & Reconciliation Service**, I want duplicate `event_id`s to be safely ignored in any state and `replay_escrow_batch` to deterministically reconstruct the final `EscrowLedger` from an initial principal and a tuple of `EscrowEvent`s, so that retried webhooks and batch replays yield identical ledger states.
4. **As a QA & Compliance Reviewer**, I want a comprehensive `pytest` suite in `tests/test_escrow_fsm.py` covering normal lifecycles, idempotency, boundary amounts, and invalid transitions, so that every invariant is continuously verified.

---

## Public Module, Type, and Function Signatures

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
from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState

def open_escrow(principal_cents: int) -> EscrowLedger: ...
def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger: ...
```

### `src/escrow_fsm/reconciler.py`

```python
from escrow_fsm.contracts import EscrowEvent, EscrowLedger

def replay_escrow_batch(principal_cents: int, events: tuple[EscrowEvent, ...]) -> EscrowLedger: ...
```

---

## EARS Requirements

### Contracts & Validation (`contracts.py`)

- **REQ-01 (Enums):** THE SYSTEM SHALL define `EscrowState(StrEnum)` with members `FUNDED = "funded"`, `FROZEN = "frozen"`, `CLOSED = "closed"`, and `ActionKind(StrEnum)` with members `RELEASE = "release"`, `REFUND = "refund"`, `FREEZE = "freeze"`, `UNFREEZE = "unfreeze"`.
- **REQ-02 (Event Model):** WHEN constructing `EscrowEvent`, THE SYSTEM SHALL require `event_id: str` (non-empty), `action: ActionKind`, and `amount_cents: int = 0` with `amount_cents >= 0`, and SHALL reject unexpected fields.
- **REQ-03 (Ledger Model):** WHEN constructing `EscrowLedger`, THE SYSTEM SHALL require `principal_cents > 0`, `held_cents >= 0`, `released_cents >= 0`, `refunded_cents >= 0`, `state: EscrowState`, and `applied_event_ids: tuple[str, ...] = ()`, and SHALL reject unexpected fields.

### Escrow Opening (`transitions.py`)

- **REQ-04 (Open Escrow Valid):** WHEN `open_escrow(principal_cents)` is called with `principal_cents >= 1`, THE SYSTEM SHALL return an `EscrowLedger` with `principal_cents=principal_cents`, `held_cents=principal_cents`, `released_cents=0`, `refunded_cents=0`, `state=EscrowState.FUNDED`, and `applied_event_ids=()`.
- **REQ-05 (Open Escrow Invalid):** WHEN `open_escrow(principal_cents)` is called with `principal_cents < 1` (or non-integer/bool), THE SYSTEM SHALL raise a descriptive `ValueError`.

### Transition Rules (`transitions.py`)

- **REQ-06 (Idempotency):** WHEN `apply_escrow_event(ledger, event)` is called with an `event.event_id` already present in `ledger.applied_event_ids` in any state (`FUNDED`, `FROZEN`, or `CLOSED`), THE SYSTEM SHALL return `ledger` unchanged without raising an error or appending a duplicate ID.
- **REQ-07 (Closed State Rejection):** WHEN `apply_escrow_event(ledger, event)` is called while `ledger.state == EscrowState.CLOSED` and `event.event_id` is not in `ledger.applied_event_ids`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-08 (Freeze Transition):** WHEN `apply_escrow_event(ledger, event)` is called with `event.action == ActionKind.FREEZE`, `ledger.state == EscrowState.FUNDED`, and `event.amount_cents == 0`, THE SYSTEM SHALL return a new `EscrowLedger` with `state=EscrowState.FROZEN` and `event.event_id` appended to `applied_event_ids`; OTHERWISE (if unseen `event_id` and wrong state or `amount_cents != 0`), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-09 (Unfreeze Transition):** WHEN `apply_escrow_event(ledger, event)` is called with `event.action == ActionKind.UNFREEZE`, `ledger.state == EscrowState.FROZEN`, and `event.amount_cents == 0`, THE SYSTEM SHALL return a new `EscrowLedger` with `state=EscrowState.FUNDED` and `event.event_id` appended to `applied_event_ids`; OTHERWISE (if unseen `event_id` and wrong state or `amount_cents != 0`), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-10 (Release Transition):** WHEN `apply_escrow_event(ledger, event)` is called with `event.action == ActionKind.RELEASE`, `ledger.state == EscrowState.FUNDED`, and `1 <= event.amount_cents <= ledger.held_cents`, THE SYSTEM SHALL return a new `EscrowLedger` with `held_cents = ledger.held_cents - event.amount_cents`, `released_cents = ledger.released_cents + event.amount_cents`, `applied_event_ids = ledger.applied_event_ids + (event.event_id,)`, and `state = EscrowState.CLOSED` if and only if the new `held_cents == 0` (else `EscrowState.FUNDED`); OTHERWISE, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-11 (Refund Transition):** WHEN `apply_escrow_event(ledger, event)` is called with `event.action == ActionKind.REFUND`, `ledger.state == EscrowState.FUNDED`, and `1 <= event.amount_cents <= ledger.held_cents`, THE SYSTEM SHALL return a new `EscrowLedger` with `held_cents = ledger.held_cents - event.amount_cents`, `refunded_cents = ledger.refunded_cents + event.amount_cents`, `applied_event_ids = ledger.applied_event_ids + (event.event_id,)`, and `state = EscrowState.CLOSED` if and only if the new `held_cents == 0` (else `EscrowState.FUNDED`); OTHERWISE, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-12 (Clean Dispatch & No Silent Errors):** THE SYSTEM SHALL dispatch transitions via a lookup table keyed by `ActionKind` (avoiding long `if/elif` chains and removing `legacy_apply` / `except Exception: pass`) and SHALL preserve exact integer cent conservation (`principal_cents == held_cents + released_cents + refunded_cents`).

### Batch Reconciliation (`reconciler.py`)

- **REQ-13 (Replay Batch):** WHEN `replay_escrow_batch(principal_cents, events)` is called, THE SYSTEM SHALL initialize the ledger via `open_escrow(principal_cents)` and sequentially apply every event in `events` via `apply_escrow_event`, returning the resulting `EscrowLedger` (or propagating `ValueError` if `principal_cents` or any unseen event transition is invalid).

---

## Acceptance Scenarios

#### Scenario: Opening a valid escrow ledger
- **GIVEN** a positive integer `principal_cents = 10000`
- **WHEN** `open_escrow(10000)` is called
- **THEN** it returns an `EscrowLedger` with `principal_cents=10000`, `held_cents=10000`, `released_cents=0`, `refunded_cents=0`, `state=EscrowState.FUNDED`, and `applied_event_ids=()`.

#### Scenario: Rejecting non-positive principal on open
- **GIVEN** `principal_cents = 0` or `principal_cents = -500`
- **WHEN** `open_escrow(principal_cents)` is called
- **THEN** it raises `ValueError`.

#### Scenario: Partial release followed by full refund closes escrow
- **GIVEN** an open `EscrowLedger` with `principal_cents=1000`, `held_cents=1000`, `state=EscrowState.FUNDED`
- **WHEN** `apply_escrow_event` is called with `EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=400)` and then `EscrowEvent(event_id="e2", action=ActionKind.REFUND, amount_cents=600)`
- **THEN** after `e1`, `held_cents=600`, `released_cents=400`, `refunded_cents=0`, `state=EscrowState.FUNDED`, `applied_event_ids=("e1",)`
- **AND** after `e2`, `held_cents=0`, `released_cents=400`, `refunded_cents=600`, `state=EscrowState.CLOSED`, `applied_event_ids=("e1", "e2")`.

#### Scenario: Freeze and unfreeze lifecycle
- **GIVEN** an open `EscrowLedger` in `EscrowState.FUNDED` with `held_cents=500`
- **WHEN** `FREEZE` (`amount_cents=0`, `event_id="f1"`) is applied, followed by `UNFREEZE` (`amount_cents=0`, `event_id="u1"`)
- **THEN** after `f1`, `state=EscrowState.FROZEN` and `held_cents=500`
- **AND** after `u1`, `state=EscrowState.FUNDED` and `applied_event_ids=("f1", "u1")`.

#### Scenario: Rejecting release or refund while frozen
- **GIVEN** an `EscrowLedger` in `EscrowState.FROZEN` with `held_cents=500`
- **WHEN** an unseen `RELEASE` or `REFUND` event with `amount_cents=100` is applied
- **THEN** `apply_escrow_event` raises `ValueError`.

#### Scenario: Rejecting freeze or unfreeze with non-zero amount
- **GIVEN** an `EscrowLedger` in `EscrowState.FUNDED` (for `FREEZE`) or `EscrowState.FROZEN` (for `UNFREEZE`)
- **WHEN** an unseen `FREEZE` or `UNFREEZE` event with `amount_cents=1` is applied
- **THEN** `apply_escrow_event` raises `ValueError`.

#### Scenario: Rejecting over-release, over-refund, or zero-amount release/refund
- **GIVEN** an `EscrowLedger` in `EscrowState.FUNDED` with `held_cents=500`
- **WHEN** an unseen `RELEASE` or `REFUND` event is applied with `amount_cents=0` or `amount_cents=501`
- **THEN** `apply_escrow_event` raises `ValueError`.

#### Scenario: Idempotent handling of duplicate event_id in any state
- **GIVEN** an `EscrowLedger` in `FUNDED`, `FROZEN`, or `CLOSED` whose `applied_event_ids` already contains `"e1"`
- **WHEN** `apply_escrow_event` is called again with an `EscrowEvent` having `event_id="e1"`
- **THEN** the exact `ledger` is returned unchanged without error.

#### Scenario: Rejecting unseen events in CLOSED state
- **GIVEN** an `EscrowLedger` in `EscrowState.CLOSED`
- **WHEN** `apply_escrow_event` is called with an unseen `event_id="e99"`
- **THEN** `apply_escrow_event` raises `ValueError`.

#### Scenario: Deterministic batch replay
- **GIVEN** `principal_cents=1000` and `events=(EscrowEvent(event_id="e1", action=ActionKind.FREEZE), EscrowEvent(event_id="e2", action=ActionKind.UNFREEZE), EscrowEvent(event_id="e3", action=ActionKind.RELEASE, amount_cents=1000), EscrowEvent(event_id="e3", action=ActionKind.RELEASE, amount_cents=1000))`
- **WHEN** `replay_escrow_batch(1000, events)` is called
- **THEN** it returns an `EscrowLedger` with `held_cents=0`, `released_cents=1000`, `refunded_cents=0`, `state=EscrowState.CLOSED`, and `applied_event_ids=("e1", "e2", "e3")`.
