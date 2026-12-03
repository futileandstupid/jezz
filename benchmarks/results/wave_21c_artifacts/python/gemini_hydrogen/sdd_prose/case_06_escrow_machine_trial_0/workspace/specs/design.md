# design.md
# Escrow Finite State Machine (FSM) Architecture & Design

## 1. Overview

This document defines the technical architecture, module boundaries, data contracts, transition algorithms, and error-handling behavior for the `escrow_fsm` package, implementing `spec.md` under Python 3.14.

### Design Principles
- **Exact Integer Accounting:** All monetary values are represented in integer cents (`int`). Floating-point arithmetic (`float`) is strictly prohibited.
- **Immutability & Purity:** `EscrowEvent` and `EscrowLedger` are immutable Pydantic v2 models (`frozen=True`). State transitions return new `EscrowLedger` instances rather than mutating inputs in place.
- **Input Containment:** Models configure `extra="forbid"` to reject unexpected fields in structured payloads.
- **Table-Driven Dispatch:** Action handling uses a mapping from `ActionKind` to focused transition helpers rather than long `if/elif` chains.
- **Strict Conservation Invariant:** Every valid operation preserves `held_cents + released_cents + refunded_cents == principal_cents`.

---

## 2. Module Architecture

```
src/escrow_fsm/
├── __init__.py        # Optional package exports
├── contracts.py       # Enums and immutable Pydantic data models
├── transitions.py     # Pure FSM initialization and event transition logic
└── reconciler.py      # Deterministic batch replay over event sequences
tests/
└── test_escrow_fsm.py # Pytest unit and acceptance test suite
```

### Dependency Direction
- `contracts.py` depends only on the Python standard library (`enum.StrEnum`) and `pydantic`.
- `transitions.py` depends on `contracts.py`.
- `reconciler.py` depends on `contracts.py` and `transitions.py`.
- No circular dependencies exist.

---

## 3. Public Types, Enums, and Signatures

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

#### Contract Notes
- `ConfigDict(extra="forbid", frozen=True)` prevents unexpected JSON fields (Article IV) and ensures ledger/event instances are hashable/immutable.
- `EscrowEvent.amount_cents` defaults to `0` and enforces `ge=0` at validation time.
- `EscrowLedger.principal_cents` enforces `gt=0`, while `held_cents`, `released_cents`, and `refunded_cents` enforce `ge=0`.
- `applied_event_ids` uses an ordered `tuple[str, ...]` to preserve exact application history.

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

## 4. Algorithms & Control Flow

### 4.1 `open_escrow(principal_cents: int) -> EscrowLedger` (REQ-1, REQ-2, REQ-8)
1. **Validate Principal:** Reject `bool` values (`isinstance(principal_cents, bool)`) and non-positive integers (`principal_cents < 1`) by raising `ValueError("principal_cents must be a positive integer >= 1")`.
2. **Construct Initial Ledger:** Return:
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
3. **Invariant:** `principal_cents + 0 + 0 == principal_cents` holds by construction.

### 4.2 `apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger` (REQ-3 through REQ-8)

```text
apply_escrow_event(ledger, event)
  │
  ├─[event.event_id in ledger.applied_event_ids]──▶ return ledger (unchanged, any state)
  │
  ├─[ledger.state == EscrowState.CLOSED]───────────▶ raise ValueError
  │
  └─[dispatch via _ACTION_HANDLERS[event.action]]──▶ new EscrowLedger
```

1. **Idempotency Guard (REQ-3):** Check `if event.event_id in ledger.applied_event_ids:`. If true, return `ledger` immediately without modifying balances, `state`, or `applied_event_ids`, regardless of whether `ledger.state` is `FUNDED`, `FROZEN`, or `CLOSED`.
2. **Closed Ledger Guard (REQ-4):** If `ledger.state == EscrowState.CLOSED`, raise `ValueError("Cannot apply unseen event to a closed escrow ledger")`.
3. **Table-Driven Action Dispatch:** Look up `handler = _ACTION_HANDLERS.get(event.action)` (raising `ValueError` if missing). Each handler is a small, cohesive function:
   - **`_handle_freeze(ledger, event)` (REQ-5):**
     - Require `ledger.state == EscrowState.FUNDED`; otherwise raise `ValueError`.
     - Require `event.amount_cents == 0`; otherwise raise `ValueError`.
     - Return updated `EscrowLedger` via `ledger.model_copy(update={"state": EscrowState.FROZEN, "applied_event_ids": (*ledger.applied_event_ids, event.event_id)})`.
   - **`_handle_unfreeze(ledger, event)` (REQ-6):**
     - Require `ledger.state == EscrowState.FROZEN`; otherwise raise `ValueError`.
     - Require `event.amount_cents == 0`; otherwise raise `ValueError`.
     - Return updated `EscrowLedger` via `ledger.model_copy(update={"state": EscrowState.FUNDED, "applied_event_ids": (*ledger.applied_event_ids, event.event_id)})`.
   - **`_handle_disbursement(ledger, event, *, is_refund: bool)` (REQ-7):** (used by `RELEASE` and `REFUND` handlers via `functools.partial` or thin wrappers)
     - Require `ledger.state == EscrowState.FUNDED`; otherwise raise `ValueError`.
     - Require `1 <= event.amount_cents <= ledger.held_cents`; otherwise raise `ValueError`.
     - Compute `new_held = ledger.held_cents - event.amount_cents`.
     - Compute `new_released = ledger.released_cents + (0 if is_refund else event.amount_cents)`.
     - Compute `new_refunded = ledger.refunded_cents + (event.amount_cents if is_refund else 0)`.
     - Compute `new_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED`.
     - Return `EscrowLedger` with updated balances, `state=new_state`, and `applied_event_ids=(*ledger.applied_event_ids, event.event_id)`.
4. **Conservation Assertion:** Verify `updated.held_cents + updated.released_cents + updated.refunded_cents == updated.principal_cents`; raise `ValueError` if violated.

### 4.3 `replay_escrow_batch(principal_cents: int, events: tuple[EscrowEvent, ...]) -> EscrowLedger` (REQ-9)
1. Initialize `ledger = open_escrow(principal_cents)`.
2. Iterate sequentially over `events` (bounded by the finite tuple length `len(events)`):
   ```python
   for event in events:
       ledger = apply_escrow_event(ledger, event)
   ```
3. Return the resulting `EscrowLedger`.

---

## 5. Error-Handling Behavior

All domain and state-machine violations raise `ValueError` with a descriptive message. No exceptions are swallowed.

| Condition | Function | Exception |
| --- | --- | --- |
| `principal_cents < 1` or `bool` | `open_escrow` | `ValueError` |
| Unseen `event_id` when `state == CLOSED` | `apply_escrow_event` | `ValueError` |
| `FREEZE` when `state != FUNDED` or `amount_cents != 0` | `apply_escrow_event` | `ValueError` |
| `UNFREEZE` when `state != FROZEN` or `amount_cents != 0` | `apply_escrow_event` | `ValueError` |
| `RELEASE` / `REFUND` when `state != FUNDED` | `apply_escrow_event` | `ValueError` |
| `RELEASE` / `REFUND` when `amount_cents < 1` or `amount_cents > held_cents` | `apply_escrow_event` | `ValueError` |
| Unexpected extra fields or negative integers on models | Pydantic `BaseModel` | `ValidationError` (subclass of `ValueError`) |

Note: Because `pydantic.ValidationError` inherits from `ValueError`, callers catching `ValueError` handle both domain transition errors and model validation errors uniformly.

---

## 6. Verification Strategy (`tests/test_escrow_fsm.py`)

Unit tests using `pytest` will cover:
1. **Initialization (REQ-1, REQ-2):** Valid positive principal initialization; rejection of `0` and negative principals.
2. **Partial & Full Settlements (REQ-7, REQ-8):** Sequential `RELEASE` and `REFUND` events conserving `principal_cents`, transitioning to `CLOSED` only when `held_cents == 0`.
3. **Freeze/Unfreeze Lifecycle (REQ-5, REQ-6):** `FUNDED -> FROZEN -> FUNDED` with `amount_cents=0`; rejection of non-zero amounts or invalid source states.
4. **Disbursement Guards (REQ-7):** Rejection of `RELEASE`/`REFUND` while `FROZEN`, with `amount_cents=0`, or with `amount_cents > held_cents`.
5. **Idempotency & Closed State (REQ-3, REQ-4):** Duplicate `event_id` returns unchanged ledger in `FUNDED`, `FROZEN`, and `CLOSED`; unseen `event_id` in `CLOSED` raises `ValueError`.
6. **Batch Replay (REQ-9):** `replay_escrow_batch` with interleaved duplicates, freeze/unfreeze, and closing settlement.
7. **Model Containment:** Extra fields on `EscrowEvent` and `EscrowLedger` are rejected.