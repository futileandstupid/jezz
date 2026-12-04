# design.md — Escrow Finite State Machine (`escrow_fsm`) Architecture & Design

## 1. Architecture Overview

The `escrow_fsm` package implements a deterministic, immutable, integer-cent-exact Finite State Machine for escrow ledger management. All monetary values are represented strictly as integer cents (`int`), and all state transitions are pure functions returning new `EscrowLedger` instances.

### Module Layout & Dependency Graph

- `src/escrow_fsm/contracts.py` — Domain enums (`EscrowState`, `ActionKind`) and Pydantic v2 data models (`EscrowEvent`, `EscrowLedger`). Zero internal dependencies.
- `src/escrow_fsm/transitions.py` — Pure state-transition functions (`open_escrow`, `apply_escrow_event`) and action-dispatch table. Depends only on `contracts.py`.
- `src/escrow_fsm/reconciler.py` — Deterministic batch replay (`replay_escrow_batch`). Depends on `contracts.py` and `transitions.py`.
- `tests/test_escrow_fsm.py` — `pytest` unit test suite covering contracts, state transitions, idempotency, invariants, and batch reconciliation.

```text
reconciler.py ──▶ transitions.py ──▶ contracts.py
```

---

## 2. Public Contracts & Data Models (`src/escrow_fsm/contracts.py`)

All models target Python 3.14 and Pydantic v2 with `ConfigDict(extra="forbid", frozen=True)` to enforce immutability and reject unexpected or malformed fields (REQ-1, Article II, Article IV).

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

### Invariants

1. **Conservation of Funds:** `held_cents + released_cents + refunded_cents == principal_cents` holds after `open_escrow` and after every `apply_escrow_event` call.
2. **Immutability:** `frozen=True` prevents in-place mutation of `EscrowEvent` and `EscrowLedger`.
3. **Strict Input Containment:** `extra="forbid"` causes Pydantic to raise `ValidationError` (a subclass of `ValueError`) if unexpected keys are supplied.

---

## 3. State Transition Engine (`src/escrow_fsm/transitions.py`)

### Public Functions

```python
def open_escrow(principal_cents: int) -> EscrowLedger:
    ...

def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    ...
```

### Algorithm: `open_escrow(principal_cents: int) -> EscrowLedger`

1. Validate `principal_cents` is a non-boolean `int` and `principal_cents >= 1`; otherwise raise `ValueError("principal_cents must be a positive integer")` (REQ-2, REQ-3).
2. Construct and return:
   ```python
   EscrowLedger(
       principal_cents=principal_cents,
       held_cents=principal_cents,
       released_cents=0,
       refunded_cents=0,
       state=EscrowState.FUNDED,
       applied_event_ids=(),
   )
   ```

### Algorithm: `apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger`

1. **Idempotency Check (REQ-4):**
   If `event.event_id in ledger.applied_event_ids`, return `ledger` immediately without modification. This check runs *before* any state or amount validation so duplicate deliveries in `FUNDED`, `FROZEN`, or `CLOSED` states are always safe no-ops.
2. **Closed-State Guard (REQ-5):**
   If `ledger.state == EscrowState.CLOSED`, raise `ValueError("Cannot apply unseen event to a closed escrow ledger")`.
3. **Lookup-Table Dispatch (Article VI):**
   Look up `handler = _ACTION_HANDLERS.get(event.action)` where:
   ```python
   _ACTION_HANDLERS: dict[ActionKind, Callable[[EscrowLedger, EscrowEvent], EscrowLedger]] = {
       ActionKind.FREEZE: _apply_freeze,
       ActionKind.UNFREEZE: _apply_unfreeze,
       ActionKind.RELEASE: _apply_release,
       ActionKind.REFUND: _apply_refund,
   }
   ```
   If `handler is None`, raise `ValueError(f"Unsupported action: {event.action}")`.

### Action Handlers

- **`_apply_freeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger`** (REQ-6, REQ-7):
  - Require `ledger.state == EscrowState.FUNDED` and `event.amount_cents == 0`; else raise `ValueError`.
  - Return `ledger.model_copy(update={"state": EscrowState.FROZEN, "applied_event_ids": (*ledger.applied_event_ids, event.event_id)})`.

- **`_apply_unfreeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger`** (REQ-8, REQ-9):
  - Require `ledger.state == EscrowState.FROZEN` and `event.amount_cents == 0`; else raise `ValueError`.
  - Return `ledger.model_copy(update={"state": EscrowState.FUNDED, "applied_event_ids": (*ledger.applied_event_ids, event.event_id)})`.

- **`_apply_settlement(ledger: EscrowLedger, event: EscrowEvent, *, is_release: bool) -> EscrowLedger`** (shared helper for `_apply_release` and `_apply_refund`, REQ-10, REQ-11):
  - Require `ledger.state == EscrowState.FUNDED`; else raise `ValueError`.
  - Require `1 <= event.amount_cents <= ledger.held_cents`; else raise `ValueError`.
  - Compute `new_held = ledger.held_cents - event.amount_cents` using exact integer subtraction.
  - Compute `new_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED`.
  - Update `released_cents` (if `is_release`) or `refunded_cents` (if not `is_release`) by `+ event.amount_cents`.
  - Append `event.event_id` to `applied_event_ids` and return the new `EscrowLedger` via `ledger.model_copy(update=...)`.

### State Transition Table

| Current State | Action | Preconditions | Next State | Ledger Effect |
| --- | --- | --- | --- | --- |
| Any | Any | `event_id in applied_event_ids` | Unchanged | No-op (idempotent return) |
| `CLOSED` | Any | Unseen `event_id` | Error | Raises `ValueError` |
| `FUNDED` | `FREEZE` | `amount_cents == 0` | `FROZEN` | Records `event_id` |
| `FUNDED` | `UNFREEZE` | Any | Error | Raises `ValueError` |
| `FUNDED` | `RELEASE` | `1 <= amount_cents <= held_cents` | `CLOSED` if `new_held == 0` else `FUNDED` | `held -= amount`, `released += amount`, records `event_id` |
| `FUNDED` | `REFUND` | `1 <= amount_cents <= held_cents` | `CLOSED` if `new_held == 0` else `FUNDED` | `held -= amount`, `refunded += amount`, records `event_id` |
| `FROZEN` | `UNFREEZE` | `amount_cents == 0` | `FUNDED` | Records `event_id` |
| `FROZEN` | `FREEZE` / `RELEASE` / `REFUND` | Any | Error | Raises `ValueError` |

---

## 4. Batch Reconciler (`src/escrow_fsm/reconciler.py`)

### Public Function

```python
def replay_escrow_batch(principal_cents: int, events: tuple[EscrowEvent, ...]) -> EscrowLedger:
    ...
```

### Algorithm

1. Initialize `ledger = open_escrow(principal_cents)` (REQ-12).
2. Loop sequentially over `event` in `events` (bounded by `len(events)`): `ledger = apply_escrow_event(ledger, event)`.
3. Return `ledger`. Any `ValueError` raised by `open_escrow` or `apply_escrow_event` propagates directly without being swallowed (Article V).

---

## 5. Error Handling Summary

- **Invalid contract data** (negative amounts, non-positive principal, extra/unknown fields, wrong types): Pydantic `ValidationError` (subclass of `ValueError`).
- **Invalid `open_escrow` principal** (`principal_cents < 1` or `bool`): explicit `ValueError`.
- **Invalid state transitions or out-of-bounds amounts**: explicit descriptive `ValueError`.
- No bare `except Exception: pass` blocks are used anywhere.

---

## 6. Verification Strategy (`tests/test_escrow_fsm.py`)

The `pytest` suite will verify:
1. Contract validation: `EscrowEvent` and `EscrowLedger` bounds and `extra="forbid"` rejection (REQ-1).
2. `open_escrow` valid initialization and rejection of `0`, negative, and boolean principals (REQ-2, REQ-3).
3. Idempotency for duplicate `event_id` in `FUNDED`, `FROZEN`, and `CLOSED` states (REQ-4).
4. Rejection of unseen events in `CLOSED` state (REQ-5).
5. `FREEZE` and `UNFREEZE` valid transitions and rejection of wrong state or non-zero `amount_cents` (REQ-6..REQ-9).
6. Partial and full `RELEASE` / `REFUND` transitions, fund conservation (`held + released + refunded == principal`), automatic transition to `CLOSED` iff `held_cents == 0`, and rejection of out-of-bounds amounts or `FROZEN` state settlements (REQ-10, REQ-11).
7. `replay_escrow_batch` end-to-end replay including duplicate events and error propagation on invalid batches (REQ-12).
