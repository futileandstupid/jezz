# Design Document: Escrow Finite State Machine (`escrow_fsm`)

## 1. Architecture Overview

The `escrow_fsm` package implements a deterministic, idempotent, integer-cent Escrow Finite State Machine (FSM) targeting Python 3.14. The architecture separates data contracts, pure state-transition logic, and batch reconciliation into three cohesive modules:

- `src/escrow_fsm/contracts.py`: Immutable Pydantic v2 models (`EscrowEvent`, `EscrowLedger`) and `StrEnum` definitions (`EscrowState`, `ActionKind`) with strict field validation (`extra="forbid"`).
- `src/escrow_fsm/transitions.py`: Pure FSM transition functions (`open_escrow`, `apply_escrow_event`) backed by a dispatch table keyed by `ActionKind` to avoid long `if/elif` chains and eliminate duplicated fund-movement logic.
- `src/escrow_fsm/reconciler.py`: Deterministic batch replay (`replay_escrow_batch`) composing `open_escrow` and `apply_escrow_event`.
- `tests/test_escrow_fsm.py`: Comprehensive `pytest` suite covering all EARS requirements (REQ-01 through REQ-17) and acceptance scenarios.

### Module Dependency Graph

```text
contracts.py  <--  transitions.py  <--  reconciler.py
     ^                   ^                    ^
     |                   |                    |
     +-------------------+--------------------+--- tests/test_escrow_fsm.py
```

All state transitions are pure functions: they never mutate an input `EscrowLedger` or `EscrowEvent` in place, returning a new `EscrowLedger` instance on state change or the existing `ledger` unchanged on idempotent replay.

---

## 2. Module Specifications & Public Interfaces

### 2.1 `src/escrow_fsm/contracts.py`

Defines the domain enums and validated data models.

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

#### Design Notes (`contracts.py`)
- **REQ-01, REQ-02**: `EscrowState` and `ActionKind` inherit from `enum.StrEnum` with exact lowercase string values.
- **REQ-03**: `EscrowEvent` enforces `extra="forbid"` to reject unexpected JSON/dict fields, constrains `amount_cents >= 0` with default `0`, and validates `event_id` as a non-empty `str` and `action` as `ActionKind`.
- **REQ-04**: `EscrowLedger` enforces `extra="forbid"`, `principal_cents > 0`, non-negative balances (`held_cents`, `released_cents`, `refunded_cents >= 0`), `state: EscrowState`, and `applied_event_ids: tuple[str, ...] = ()`.
- **Immutability**: `frozen=True` guarantees `EscrowEvent` and `EscrowLedger` instances cannot be mutated after creation.
- **No Floating Point**: All monetary fields are strictly `int`.

---

### 2.2 `src/escrow_fsm/transitions.py`

Implements escrow creation and deterministic FSM event application.

#### Public Signatures

```python
def open_escrow(principal_cents: int) -> EscrowLedger:
    ...

def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    ...
```

#### `open_escrow(principal_cents: int) -> EscrowLedger`
- Validates `isinstance(principal_cents, int) and not isinstance(principal_cents, bool)` and `principal_cents >= 1`; otherwise raises a descriptive `ValueError` (REQ-06).
- Returns `EscrowLedger(principal_cents=principal_cents, held_cents=principal_cents, released_cents=0, refunded_cents=0, state=EscrowState.FUNDED, applied_event_ids=())` (REQ-05).

#### `apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger`
1. **Idempotency Check (REQ-07)**:
   - If `event.event_id in ledger.applied_event_ids`, immediately return `ledger` unchanged. This applies in **all** states (`FUNDED`, `FROZEN`, and `CLOSED`), ensuring retried events never fail or double-apply.
2. **Closed State Guard (REQ-08)**:
   - If `ledger.state == EscrowState.CLOSED` (and `event_id` was not seen), raise `ValueError(f"Cannot apply unseen event '{event.event_id}' to a closed escrow.")`.
3. **Action Dispatch Table (Article VI)**:
   - Look up `handler = _ACTION_HANDLERS.get(event.action)` in a module-level `dict[ActionKind, Callable[[EscrowLedger, EscrowEvent], EscrowLedger]]`.
   - If `handler is None`, raise `ValueError(f"Unsupported escrow action: {event.action!r}")`.
   - Return `handler(ledger, event)`.

#### Internal Transition Handlers

To avoid duplicated logic between `RELEASE` and `REFUND` and between `FREEZE` and `UNFREEZE`, `transitions.py` uses two parameterized private helpers:

1. **`_apply_status_toggle(ledger: EscrowLedger, event: EscrowEvent, expected_state: EscrowState, target_state: EscrowState) -> EscrowLedger`**
   - Used for `FREEZE` (`FUNDED -> FROZEN`) and `UNFREEZE` (`FROZEN -> FUNDED`).
   - Guards:
     - If `ledger.state != expected_state`, raise `ValueError` describing the invalid state for `event.action` (REQ-10, REQ-12).
     - If `event.amount_cents != 0`, raise `ValueError` requiring `amount_cents == 0` for `FREEZE`/`UNFREEZE` (REQ-10, REQ-12).
   - Returns `ledger.model_copy(update={"state": target_state, "applied_event_ids": (*ledger.applied_event_ids, event.event_id)})` (REQ-09, REQ-11).

2. **`_apply_fund_movement(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger`**
   - Shared handler for `ActionKind.RELEASE` and `ActionKind.REFUND`.
   - Guards (REQ-15):
     - If `ledger.state != EscrowState.FUNDED`, raise `ValueError(f"Cannot {event.action.value} funds when escrow is in state '{ledger.state.value}'.")`.
     - If `event.amount_cents < 1`, raise `ValueError(f"{event.action.value} amount_cents must be >= 1, got {event.amount_cents}.")`.
     - If `event.amount_cents > ledger.held_cents`, raise `ValueError(f"Insufficient held_cents ({ledger.held_cents}) for {event.action.value} of {event.amount_cents}.")`.
   - Exact Integer Arithmetic (REQ-13, REQ-14, REQ-17):
     - `new_held = ledger.held_cents - event.amount_cents`
     - `new_released = ledger.released_cents + (event.amount_cents if event.action == ActionKind.RELEASE else 0)`
     - `new_refunded = ledger.refunded_cents + (event.amount_cents if event.action == ActionKind.REFUND else 0)`
     - `new_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED`
     - Returns `ledger.model_copy(update={"held_cents": new_held, "released_cents": new_released, "refunded_cents": new_refunded, "state": new_state, "applied_event_ids": (*ledger.applied_event_ids, event.event_id)})`.

```python
_ACTION_HANDLERS: dict[ActionKind, Callable[[EscrowLedger, EscrowEvent], EscrowLedger]] = {
    ActionKind.FREEZE: lambda ledger, event: _apply_status_toggle(
        ledger, event, expected_state=EscrowState.FUNDED, target_state=EscrowState.FROZEN
    ),
    ActionKind.UNFREEZE: lambda ledger, event: _apply_status_toggle(
        ledger, event, expected_state=EscrowState.FROZEN, target_state=EscrowState.FUNDED
    ),
    ActionKind.RELEASE: _apply_fund_movement,
    ActionKind.REFUND: _apply_fund_movement,
}
```

---

### 2.3 `src/escrow_fsm/reconciler.py`

Implements deterministic batch replay of an ordered event log.

#### Public Signature

```python
def replay_escrow_batch(
    principal_cents: int,
    events: tuple[EscrowEvent, ...],
) -> EscrowLedger:
    ...
```

#### Algorithm (REQ-16)
1. Initialize `ledger = open_escrow(principal_cents)`.
2. Iterate `for event in events:` in order (bounded by `len(events)`):
   - `ledger = apply_escrow_event(ledger, event)`
3. Return `ledger`.

Any invalid `principal_cents` or invalid non-duplicate transition within `events` propagates the descriptive `ValueError` from `open_escrow` or `apply_escrow_event` without swallowing errors.

---

## 3. State Transition Matrix

| Current State | Seen `event_id`? | Action | Amount Constraint | Next State | Balance Effect |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `FUNDED` / `FROZEN` / `CLOSED` | Yes | Any | Any | Unchanged | No-op (idempotent) |
| `CLOSED` | No | Any | Any | Error (`ValueError`) | Unchanged |
| `FUNDED` | No | `FREEZE` | `amount_cents == 0` | `FROZEN` | Unchanged |
| `FUNDED` | No | `FREEZE` | `amount_cents != 0` | Error (`ValueError`) | Unchanged |
| `FROZEN` | No | `UNFREEZE` | `amount_cents == 0` | `FUNDED` | Unchanged |
| `FUNDED` / `FROZEN` | No | Wrong toggle state | Any | Error (`ValueError`) | Unchanged |
| `FUNDED` | No | `RELEASE` | `1 <= amount_cents < held_cents` | `FUNDED` | `held -= amt`, `released += amt` |
| `FUNDED` | No | `RELEASE` | `amount_cents == held_cents` | `CLOSED` | `held = 0`, `released += amt` |
| `FUNDED` | No | `REFUND` | `1 <= amount_cents < held_cents` | `FUNDED` | `held -= amt`, `refunded += amt` |
| `FUNDED` | No | `REFUND` | `amount_cents == held_cents` | `CLOSED` | `held = 0`, `refunded += amt` |
| `FUNDED` | No | `RELEASE` / `REFUND` | `amount_cents < 1` or `> held_cents` | Error (`ValueError`) | Unchanged |
| `FROZEN` | No | `RELEASE` / `REFUND` | Any | Error (`ValueError`) | Unchanged |

---

## 4. Invariants & Error-Handling Behavior

1. **Conservation of Cents (REQ-17)**:
   - `open_escrow` initializes `held_cents = principal_cents`, `released_cents = 0`, `refunded_cents = 0`.
   - `FREEZE` and `UNFREEZE` do not modify balances.
   - `RELEASE` and `REFUND` subtract `amount_cents` from `held_cents` and add `amount_cents` to `released_cents` or `refunded_cents` respectively.
   - Therefore, `held_cents + released_cents + refunded_cents == principal_cents` holds by induction across all transitions.
2. **Strict Input Rejection**:
   - Pydantic `ValidationError` (which is a subclass of `ValueError` in Pydantic v2) is raised on invalid types, negative amounts, `principal_cents <= 0`, invalid enum values, or unexpected extra fields.
   - Explicit `ValueError` is raised for all domain rule violations (`open_escrow` with `principal_cents < 1`, unseen events on `CLOSED`, wrong state, out-of-bounds amounts, non-zero freeze/unfreeze amounts).
3. **No Silent Failures**:
   - No `try/except Exception: pass` blocks anywhere in the package.

---

## 5. Verification Plan (`tests/test_escrow_fsm.py`)

Unit tests using `pytest` will verify:
- **Contracts (REQ-01..04)**: Enum values, defaults, `extra="forbid"` rejection of unknown fields, `ValidationError` on negative `amount_cents` or non-positive `principal_cents`.
- **Opening (REQ-05..06)**: Valid principal initialization and `ValueError` for `0` and negative values.
- **Idempotency & Closed State (REQ-07..08)**: Duplicate `event_id` returns identical ledger in `FUNDED`, `FROZEN`, and `CLOSED`; unseen `event_id` in `CLOSED` raises `ValueError`.
- **Freeze/Unfreeze (REQ-09..12)**: `FUNDED -> FROZEN -> FUNDED` preserves balances and records IDs; non-zero `amount_cents` or wrong state raises `ValueError`.
- **Release/Refund (REQ-13..15)**: Partial release/refund keeps `FUNDED`; exact remaining balance transitions to `CLOSED`; `amount_cents == 0`, `amount_cents > held_cents`, or `FROZEN` state raises `ValueError`.
- **Batch Reconciler (REQ-16..17)**: `replay_escrow_batch` with duplicates, freeze/unfreeze, partial release, and final refund produces `CLOSED` ledger conserving `principal_cents == released_cents + refunded_cents` with deduplicated `applied_event_ids`; invalid event in batch propagates `ValueError`.