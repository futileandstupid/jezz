# Design Document: Deterministic Escrow Finite-State Machine (`escrow_fsm`)

## 1. Architecture Overview

The `escrow_fsm` package implements a pure, immutable, deterministic finite-state machine (FSM) for escrow fund lifecycle management targeting Python 3.14. All monetary values are represented as exact integer cents (`int`) with zero floating-point arithmetic, ensuring strict conservation of principal (`principal_cents == held_cents + released_cents + refunded_cents`).

### Module Responsibilities

- **`src/escrow_fsm/contracts.py`**: Defines the domain enums (`EscrowState`, `ActionKind`) and immutable Pydantic v2 data contracts (`EscrowEvent`, `EscrowLedger`) with strict field validation and `extra="forbid"`.
- **`src/escrow_fsm/transitions.py`**: Implements `open_escrow` and `apply_escrow_event` using a dispatch lookup table keyed by `ActionKind`, enforcing idempotency, state preconditions, amount bounds, and exact cent conservation.
- **`src/escrow_fsm/reconciler.py`**: Implements `replay_escrow_batch` to deterministically reconstruct the final `EscrowLedger` from an initial principal and a sequence of `EscrowEvent` instances.
- **`tests/test_escrow_fsm.py`**: Provides `pytest` unit tests verifying all requirements (`REQ-01` through `REQ-13`), acceptance scenarios, boundary conditions, and invariants.

### State Transition Diagram

```text
                 FREEZE (amount == 0)
  +--------+  ------------------------->  +--------+
  | FUNDED |                              | FROZEN |
  +--------+  <-------------------------  +--------+
      |          UNFREEZE (amount == 0)
      |
      | RELEASE / REFUND (1 <= amount <= held_cents)
      |   - if new held_cents > 0  -> remains FUNDED
      |   - if new held_cents == 0 -> transitions to CLOSED
      v
  +--------+
  | CLOSED |  (terminal for unseen events; duplicate event_ids remain idempotent)
  +--------+
```

---

## 2. Public Types, Enums, and Function Signatures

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

## 3. Detailed Module Design & Algorithms

### 3.1 `src/escrow_fsm/contracts.py`

- **Enums (`REQ-01`)**: `EscrowState` and `ActionKind` inherit from `enum.StrEnum` so enum members serialize cleanly to lowercase strings and validate strictly against allowed values.
- **Immutable & Strict Models (`REQ-02`, `REQ-03`)**: Both `EscrowEvent` and `EscrowLedger` configure `ConfigDict(extra="forbid", frozen=True)`:
  - Unexpected fields raise `pydantic.ValidationError` (which subclasses `ValueError`).
  - Instances are immutable (`frozen=True`), preventing in-place mutation of ledger balances or event payloads.
  - `EscrowEvent.event_id` requires `min_length=1`; `amount_cents` defaults to `0` and requires `ge=0`.
  - `EscrowLedger` enforces `principal_cents > 0` (`gt=0`) and non-negative balances (`ge=0`) for `held_cents`, `released_cents`, and `refunded_cents`, with `applied_event_ids: tuple[str, ...] = ()`.

### 3.2 `src/escrow_fsm/transitions.py`

#### `open_escrow(principal_cents: int) -> EscrowLedger` (`REQ-04`, `REQ-05`)

1. Validate `principal_cents` explicitly before constructing `EscrowLedger`:
   - Because `bool` is a subclass of `int` in Python (`isinstance(True, int) is True`), check:
     ```python
     if isinstance(principal_cents, bool) or not isinstance(principal_cents, int) or principal_cents < 1:
         raise ValueError(f"principal_cents must be a positive integer >= 1, got {principal_cents!r}")
     ```
2. Return:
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

#### `apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger` (`REQ-06`–`REQ-12`)

1. **Idempotency Check (`REQ-06`)**:
   - Check `if event.event_id in ledger.applied_event_ids: return ledger`.
   - This runs **before** state checks so duplicate `event_id`s are safely ignored in `FUNDED`, `FROZEN`, and `CLOSED` states without modifying `ledger` or raising an error.
2. **Terminal State Guard (`REQ-07`)**:
   - If `ledger.state == EscrowState.CLOSED`, raise `ValueError(f"Cannot apply unseen event {event.event_id!r} to a closed escrow ledger")`.
3. **Lookup-Table Dispatch (`REQ-12`)**:
   - Define a module-level mapping:
     ```python
     TransitionHandler = Callable[[EscrowLedger, EscrowEvent], EscrowLedger]

     _TRANSITION_HANDLERS: dict[ActionKind, TransitionHandler] = {
         ActionKind.FREEZE: _handle_freeze,
         ActionKind.UNFREEZE: _handle_unfreeze,
         ActionKind.RELEASE: _handle_release,
         ActionKind.REFUND: _handle_refund,
     }
     ```
   - Look up `handler = _TRANSITION_HANDLERS.get(event.action)`. If `handler is None`, raise `ValueError(f"Unsupported escrow action: {event.action!r}")`.
   - Invoke `return handler(ledger, event)`.

#### Transition Handlers

- **`_handle_freeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger` (`REQ-08`)**:
  - Require `ledger.state == EscrowState.FUNDED`; otherwise raise `ValueError`.
  - Require `event.amount_cents == 0`; otherwise raise `ValueError`.
  - Return `ledger.model_copy(update={"state": EscrowState.FROZEN, "applied_event_ids": ledger.applied_event_ids + (event.event_id,)})`.
- **`_handle_unfreeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger` (`REQ-09`)**:
  - Require `ledger.state == EscrowState.FROZEN`; otherwise raise `ValueError`.
  - Require `event.amount_cents == 0`; otherwise raise `ValueError`.
  - Return `ledger.model_copy(update={"state": EscrowState.FUNDED, "applied_event_ids": ledger.applied_event_ids + (event.event_id,)})`.
- **Shared Disbursement Helper `_apply_disbursement(ledger: EscrowLedger, event: EscrowEvent, *, target_field: Literal["released_cents", "refunded_cents"]) -> EscrowLedger` (`REQ-10`, `REQ-11`, `REQ-12`)**:
  - Avoids duplicating logic between `_handle_release` and `_handle_refund`.
  - Require `ledger.state == EscrowState.FUNDED`; otherwise raise `ValueError`.
  - Require `1 <= event.amount_cents <= ledger.held_cents`; otherwise raise `ValueError`.
  - Compute exact integer values:
    - `new_held = ledger.held_cents - event.amount_cents`
    - `new_disbursed = getattr(ledger, target_field) + event.amount_cents`
    - `new_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED`
  - Return `ledger.model_copy(update={"held_cents": new_held, target_field: new_disbursed, "state": new_state, "applied_event_ids": ledger.applied_event_ids + (event.event_id,)})`.
  - `_handle_release` delegates with `target_field="released_cents"`; `_handle_refund` delegates with `target_field="refunded_cents"`.

### 3.3 `src/escrow_fsm/reconciler.py`

#### `replay_escrow_batch(principal_cents: int, events: tuple[EscrowEvent, ...]) -> EscrowLedger` (`REQ-13`)

1. Initialize `ledger = open_escrow(principal_cents)`.
2. Sequentially fold events:
   ```python
   for event in events:
       ledger = apply_escrow_event(ledger, event)
   return ledger
   ```
3. Any `ValueError` raised by `open_escrow` or `apply_escrow_event` propagates directly to the caller without catching or swallowing exceptions.

---

## 4. Error Handling & Invariants

- **No Silent Error Swallowing**: All legacy `except Exception: pass` blocks are eliminated. Invalid inputs, malformed payloads, and illegal state transitions raise descriptive `ValueError` (or `pydantic.ValidationError`, which is a `ValueError` subclass).
- **Cent Conservation Invariant**: Every transition either leaves all balances unchanged (`FREEZE`, `UNFREEZE`, idempotent replay) or moves an exact positive integer `amount_cents` from `held_cents` to `released_cents` or `refunded_cents`. Therefore, `ledger.principal_cents == ledger.held_cents + ledger.released_cents + ledger.refunded_cents` holds inductively across all reachable states.
- **Immutability**: `EscrowLedger` and `EscrowEvent` are frozen Pydantic models; `applied_event_ids` is an immutable `tuple[str, ...]`, guaranteeing pure transitions with no aliasing or side effects.

---

## 5. Verification Plan (`tests/test_escrow_fsm.py`)

Unit tests in `tests/test_escrow_fsm.py` will cover:
1. **Contract Validation (`REQ-01`–`REQ-03`)**: Enum values, `extra="forbid"` rejection, `frozen=True` immutability, empty `event_id` rejection, negative `amount_cents` rejection, non-positive `principal_cents` rejection.
2. **Escrow Opening (`REQ-04`–`REQ-05`)**: Valid positive `principal_cents`, and rejection of `0`, `-500`, `True`, `False`, `10.5`, and `"100"`.
3. **Lifecycle & Conservation (`REQ-08`–`REQ-12`)**: Partial release + full refund closing the escrow, full release closing immediately, full refund closing immediately, freeze/unfreeze round-trip, and cent conservation assertion after every step.
4. **Illegal Transitions (`REQ-07`–`REQ-11`)**: Release/refund while `FROZEN`, freeze while already `FROZEN`, unfreeze while `FUNDED`, non-zero amount on `FREEZE`/`UNFREEZE`, zero amount on `RELEASE`/`REFUND`, over-release/over-refund (`amount_cents > held_cents`), and unseen event in `CLOSED` state.
5. **Idempotency (`REQ-06`)**: Re-applying an existing `event_id` in `FUNDED`, `FROZEN`, and `CLOSED` states returns the exact ledger unchanged.
6. **Batch Replay (`REQ-13`)**: `replay_escrow_batch` with empty events, mixed valid + duplicate events, and propagation of `ValueError` on invalid principal or invalid unseen event.
