# Design Document: Escrow Finite State Machine (`escrow_fsm`)

## 1. Architecture & Module Layout

The `escrow_fsm` package is structured as a three-module, purely functional, immutable state machine targeting Python 3.14 and Pydantic v2. All state transitions return new validated `EscrowLedger` instances, guaranteeing exact integer-cent conservation and deterministic replay.

```
src/escrow_fsm/
├── __init__.py       # Optional package marker / re-exports
├── contracts.py      # Enums (EscrowState, ActionKind) and immutable Pydantic models (EscrowEvent, EscrowLedger)
├── transitions.py    # open_escrow, apply_escrow_event, and table-driven (state, action) transition dispatch
└── reconciler.py     # replay_escrow_batch sequential fold over ordered EscrowEvent tuples
tests/
└── test_escrow_fsm.py # pytest unit test suite covering all requirements and edge cases
```

### Dependency Direction

`reconciler.py` -> `transitions.py` -> `contracts.py`

- `contracts.py` has no internal package dependencies; it depends only on `enum.StrEnum` and `pydantic`.
- `transitions.py` imports contracts and encapsulates all FSM transition rules using a lookup table.
- `reconciler.py` composes `open_escrow` and `apply_escrow_event` to replay event batches deterministically.

---

## 2. Exact Public Types, Enums & Function Definitions

### 2.1 `src/escrow_fsm/contracts.py`

```python
from enum import StrEnum
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


class EscrowState(StrEnum):
    FUNDED = 'funded'
    FROZEN = 'frozen'
    CLOSED = 'closed'


class ActionKind(StrEnum):
    RELEASE = 'release'
    REFUND = 'refund'
    FREEZE = 'freeze'
    UNFREEZE = 'unfreeze'


class EscrowEvent(BaseModel):
    model_config = ConfigDict(frozen=True, extra='forbid')

    event_id: str = Field(min_length=1)
    action: ActionKind
    amount_cents: int = Field(default=0, ge=0, strict=True)


class EscrowLedger(BaseModel):
    model_config = ConfigDict(frozen=True, extra='forbid')

    principal_cents: int = Field(gt=0, strict=True)
    held_cents: int = Field(ge=0, strict=True)
    released_cents: int = Field(ge=0, strict=True)
    refunded_cents: int = Field(ge=0, strict=True)
    state: EscrowState
    applied_event_ids: tuple[str, ...] = ()

    @model_validator(mode='after')
    def _validate_invariants(self) -> Self:
        total_cents = self.held_cents + self.released_cents + self.refunded_cents
        if total_cents != self.principal_cents:
            raise ValueError(
                f'Cent conservation violated: held ({self.held_cents}) + '
                f'released ({self.released_cents}) + refunded ({self.refunded_cents}) '
                f'!= principal ({self.principal_cents})'
            )
        if self.state is EscrowState.CLOSED and self.held_cents != 0:
            raise ValueError(
                f'CLOSED ledger must have held_cents == 0, got {self.held_cents}'
            )
        if self.state is not EscrowState.CLOSED and self.held_cents == 0:
            raise ValueError(
                f'Non-CLOSED ledger ({self.state.value}) must have held_cents > 0'
            )
        return self
```

#### Design Notes for `contracts.py`
- **Strict Integer Monetary Fields (`strict=True`):** Setting `strict=True` on `amount_cents`, `principal_cents`, `held_cents`, `released_cents`, and `refunded_cents` prevents Pydantic from coercing `bool` (`True`/`False`), `float` (`100.0`), or numeric strings (`'100'`) into `int`, satisfying Article III and REQ-02/REQ-03/REQ-06 while still allowing `ActionKind` and `EscrowState` to accept valid string values from JSON/dict payloads via `model_validate`.
- **Immutable & Closed Schemas:** `ConfigDict(frozen=True, extra='forbid')` ensures both models are immutable value objects and reject unknown fields with `ValidationError` (a subclass of `ValueError`).
- **Exact Invariant Enforcement:** `_validate_invariants` runs on every `EscrowLedger` instantiation, guaranteeing conservation (`held_cents + released_cents + refunded_cents == principal_cents`) and state-balance consistency (`CLOSED` iff `held_cents == 0`).

---

### 2.2 `src/escrow_fsm/transitions.py`

```python
from collections.abc import Callable, Mapping

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState

type TransitionHandler = Callable[[EscrowLedger, EscrowEvent], EscrowLedger]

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

## 3. Algorithms & State Transition Design

### 3.1 `open_escrow(principal_cents: int) -> EscrowLedger`

1. Validate `principal_cents`: if `isinstance(principal_cents, bool) or not isinstance(principal_cents, int) or principal_cents < 1`, raise a descriptive `ValueError` (e.g., `f'principal_cents must be an integer >= 1, got {principal_cents!r}'`).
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

### 3.2 Transition Dispatch Table (`REQ-13` & Article VI)

Transitions are dispatched via an immutable lookup table keyed by `(EscrowState, ActionKind)`:

| Current `state` | `action` | Handler | Amount Precondition | Next `state` | Balance Update |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `FUNDED` | `FREEZE` | `_handle_freeze` | `amount_cents == 0` | `FROZEN` | Unchanged |
| `FROZEN` | `UNFREEZE` | `_handle_unfreeze` | `amount_cents == 0` | `FUNDED` | Unchanged |
| `FUNDED` | `RELEASE` | `_handle_release` | `1 <= amount_cents <= held_cents` | `CLOSED` if `new_held == 0` else `FUNDED` | `held -= amount`, `released += amount` |
| `FUNDED` | `REFUND` | `_handle_refund` | `1 <= amount_cents <= held_cents` | `CLOSED` if `new_held == 0` else `FUNDED` | `held -= amount`, `refunded += amount` |
| Any other pair | Any | *(not in table)* | N/A | N/A | Raises `ValueError` |

```python
_TRANSITION_HANDLERS: Mapping[tuple[EscrowState, ActionKind], TransitionHandler] = {
    (EscrowState.FUNDED, ActionKind.FREEZE): _handle_freeze,
    (EscrowState.FROZEN, ActionKind.UNFREEZE): _handle_unfreeze,
    (EscrowState.FUNDED, ActionKind.RELEASE): _handle_release,
    (EscrowState.FUNDED, ActionKind.REFUND): _handle_refund,
}
```

### 3.3 `apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger`

1. **Idempotency Check First (`REQ-07`):**
   Check `if event.event_id in ledger.applied_event_ids:` before inspecting `ledger.state` or dispatching. If present, return `ledger` unchanged. This guarantees duplicate events are no-ops in `FUNDED`, `FROZEN`, and `CLOSED` states alike.
2. **Table Lookup (`REQ-08`, `REQ-13`):**
   Look up `handler = _TRANSITION_HANDLERS.get((ledger.state, event.action))`. If `handler is None`, raise a descriptive `ValueError` indicating the disallowed `(ledger.state, event.action)` transition (explicitly covering unseen events on `CLOSED`, disbursements on `FROZEN`, `FREEZE` on `FROZEN`, and `UNFREEZE` on `FUNDED`).
3. **Execute Handler:**
   Invoke `return handler(ledger, event)`.
   - **`_handle_freeze` / `_handle_unfreeze`:**
     - If `event.amount_cents != 0`, raise `ValueError`.
     - Return a new `EscrowLedger` with the target state (`FROZEN` or `FUNDED`), unchanged balances, and `applied_event_ids=(*ledger.applied_event_ids, event.event_id)`.
   - **`_handle_release` / `_handle_refund`:**
     - Validate `1 <= event.amount_cents <= ledger.held_cents`; otherwise raise `ValueError`.
     - Compute exact integer balances:
       - `new_held = ledger.held_cents - event.amount_cents`
       - For `RELEASE`: `new_released = ledger.released_cents + event.amount_cents`, `new_refunded = ledger.refunded_cents`
       - For `REFUND`: `new_released = ledger.released_cents`, `new_refunded = ledger.refunded_cents + event.amount_cents`
     - Compute `new_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED`.
     - Construct and return a new `EscrowLedger(...)` (invoking full Pydantic validation rather than bypassing validators via `model_copy`) with `applied_event_ids=(*ledger.applied_event_ids, event.event_id)`.

### 3.4 `replay_escrow_batch(principal_cents: int, events: tuple[EscrowEvent, ...]) -> EscrowLedger`

1. Initialize `ledger = open_escrow(principal_cents)`.
2. Sequentially fold `events`:
   ```python
   for event in events:
       ledger = apply_escrow_event(ledger, event)
   return ledger
   ```
3. Complexity is $O(N)$ over the bounded `events` tuple (with idempotency check per step). Empty `events = ()` returns the initial `FUNDED` ledger immediately. Any `ValueError` raised by `open_escrow` or `apply_escrow_event` propagates directly to the caller without catching or suppressing.

---

## 4. Error Handling Matrix

All invalid inputs and disallowed transitions raise descriptive `ValueError` exceptions (including Pydantic `ValidationError`, which inherits from `ValueError`):

| Condition | Origin | Exception |
| :--- | :--- | :--- |
| Unknown extra field in `EscrowEvent` or `EscrowLedger` | Pydantic `extra='forbid'` | `ValidationError` (`ValueError`) |
| Empty `event_id` (`''`) or negative `amount_cents` | `EscrowEvent` field constraints | `ValidationError` (`ValueError`) |
| Non-int or `bool` monetary values (`True`, `10.0`, `'10'`) | `Field(strict=True)` / `open_escrow` | `ValidationError` / `ValueError` |
| `principal_cents < 1` | `open_escrow` / `EscrowLedger` | `ValueError` |
| `held + released + refunded != principal` | `EscrowLedger._validate_invariants` | `ValidationError` (`ValueError`) |
| `CLOSED` with `held_cents > 0`, or non-`CLOSED` with `held_cents == 0` | `EscrowLedger._validate_invariants` | `ValidationError` (`ValueError`) |
| Unseen `event_id` on `CLOSED` ledger | `_TRANSITION_HANDLERS.get(...) is None` | `ValueError` |
| Disallowed `(state, action)` (e.g., `RELEASE`/`REFUND`/`FREEZE` when `FROZEN`, `UNFREEZE` when `FUNDED`) | `_TRANSITION_HANDLERS.get(...) is None` | `ValueError` |
| `FREEZE` or `UNFREEZE` with `amount_cents != 0` | `_handle_freeze` / `_handle_unfreeze` | `ValueError` |
| `RELEASE` or `REFUND` with `amount_cents == 0` or `amount_cents > held_cents` | `_handle_release` / `_handle_refund` | `ValueError` |

---

## 5. Verification & Test Plan (`tests/test_escrow_fsm.py`)

Unit tests using `pytest` will cover:
1. **Contract Validation (`REQ-01`–`REQ-04`):** Enum values, `extra='forbid'`, empty `event_id`, negative amounts, `bool`/`float`/`str` monetary rejection, conservation invariant failures, and `CLOSED`/non-`CLOSED` `held_cents` consistency checks.
2. **Opening Escrow (`REQ-05`–`REQ-06`):** Valid positive integer `principal_cents`, rejection of `0`, negative integers, `bool`, and `float`.
3. **State Transitions (`REQ-07`–`REQ-13`):**
   - Partial `RELEASE` and `REFUND` preserving `FUNDED` and exact cent conservation.
   - Final `RELEASE` or `REFUND` reducing `held_cents` to `0` and transitioning to `CLOSED`.
   - `FREEZE` -> `UNFREEZE` cycle preserving balances.
   - Rejection of `RELEASE`/`REFUND`/`FREEZE` while `FROZEN`, and `UNFREEZE` while `FUNDED`.
   - Rejection of non-zero `amount_cents` for `FREEZE`/`UNFREEZE`, and `0` or `> held_cents` for `RELEASE`/`REFUND`.
   - Idempotency for duplicate `event_id` in `FUNDED`, `FROZEN`, and `CLOSED` states (returning the exact unchanged ledger).
   - Rejection of unseen `event_id` for every `ActionKind` on a `CLOSED` ledger.
4. **Batch Reconciliation (`REQ-14`–`REQ-16`):**
   - Empty batch returns freshly opened `FUNDED` ledger.
   - Mixed sequence with `FREEZE`, `UNFREEZE`, partial `RELEASE`, final `REFUND`, and duplicates across all states.
   - Immediate `ValueError` propagation when an invalid event occurs mid-batch.
