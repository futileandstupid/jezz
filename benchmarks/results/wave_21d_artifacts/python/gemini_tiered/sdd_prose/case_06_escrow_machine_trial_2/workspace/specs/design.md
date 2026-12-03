# Design Document: Escrow Finite State Machine (`escrow_fsm`)

## 1. Architecture & Module Layout

The `escrow_fsm` package is structured as a strictly layered, acyclic Python 3.14 library with immutable data models, pure state transition functions, and deterministic batch replay.

### Package Structure

```
src/
  escrow_fsm/
    __init__.py        # Package exports
    contracts.py       # Domain enums and frozen Pydantic v2 models
    transitions.py     # Escrow initialization and table-driven FSM transitions
    reconciler.py      # Deterministic batch event replay
tests/
  test_escrow_fsm.py   # Pytest unit and scenario test suite
```

### Dependency Direction

```text
reconciler.py ──▶ transitions.py ──▶ contracts.py
```

- **`contracts.py`**: Zero internal dependencies. Defines `EscrowState`, `ActionKind`, `EscrowEvent`, and `EscrowLedger`, enforcing structural typing, strict integer semantics, `extra="forbid"`, immutability (`frozen=True`), and the exact integer cent-conservation invariant.
- **`transitions.py`**: Depends only on `contracts.py`. Provides `open_escrow` and `apply_escrow_event` using a `(EscrowState, ActionKind)` lookup table rather than an `if/elif` chain.
- **`reconciler.py`**: Depends on `contracts.py` and `transitions.py`. Provides `replay_escrow_batch` to fold a finite tuple of events over an initial ledger.

---

## 2. Exact Public Types, Enums, and Function Signatures

### 2.1 `src/escrow_fsm/contracts.py`

```python
from __future__ import annotations

from enum import StrEnum
from pydantic import BaseModel, ConfigDict, Field, model_validator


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
    amount_cents: int = Field(default=0, ge=0, strict=True)


class EscrowLedger(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    principal_cents: int = Field(gt=0, strict=True)
    held_cents: int = Field(ge=0, strict=True)
    released_cents: int = Field(ge=0, strict=True)
    refunded_cents: int = Field(ge=0, strict=True)
    state: EscrowState
    applied_event_ids: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _validate_conservation_invariant(self) -> EscrowLedger:
        total_cents = self.held_cents + self.released_cents + self.refunded_cents
        if total_cents != self.principal_cents:
            raise ValueError(
                f"Cent conservation invariant violated: "
                f"held ({self.held_cents}) + released ({self.released_cents}) + "
                f"refunded ({self.refunded_cents}) = {total_cents} != "
                f"principal ({self.principal_cents})"
            )
        return self
```

#### Key Design Decisions (`contracts.py`)
- **Strict Integer Monetary Fields (REQ-06, Article III)**: Setting `strict=True` on every `int` cent `Field` causes Pydantic v2 to reject `bool` (`True`/`False`), `float` (`100.0`), and numeric strings (`"100"`) with a `ValidationError` (which subclasses `ValueError`), preventing implicit coercion while preserving the exact `int` annotation.
- **Conservation Invariant (REQ-05, Article III)**: Enforced on every `EscrowLedger` construction via `@model_validator(mode="after")` using pure integer addition (`held_cents + released_cents + refunded_cents == principal_cents`).
- **Input Containment & Immutability (REQ-03, REQ-04, REQ-15, Article IV)**: `ConfigDict(extra="forbid", frozen=True)` rejects unexpected fields and guarantees ledger/event instances cannot be mutated in place.

### 2.2 `src/escrow_fsm/transitions.py`

```python
from collections.abc import Callable

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState

TransitionHandler = Callable[[EscrowLedger, EscrowEvent], EscrowLedger]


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

## 3. State Machine & Algorithms

### 3.1 State Transition Matrix

| Current State | Action | Precondition (Unseen `event_id`) | Next State | Balance Effect |
|---|---|---|---|---|
| Any (`FUNDED`, `FROZEN`, `CLOSED`) | Any | `event.event_id in ledger.applied_event_ids` | Unchanged | No-op; returns `ledger` unchanged |
| `FUNDED` | `FREEZE` | `event.amount_cents == 0` | `FROZEN` | Balances unchanged |
| `FROZEN` | `UNFREEZE` | `event.amount_cents == 0` | `FUNDED` | Balances unchanged |
| `FUNDED` | `RELEASE` | `1 <= event.amount_cents <= ledger.held_cents` | `CLOSED` if `new_held == 0` else `FUNDED` | `held -= amt`, `released += amt` |
| `FUNDED` | `REFUND` | `1 <= event.amount_cents <= ledger.held_cents` | `CLOSED` if `new_held == 0` else `FUNDED` | `held -= amt`, `refunded += amt` |
| Any other `(state, action)` pair | — | Unseen `event_id` | Error | Raises `ValueError` |

### 3.2 `open_escrow(principal_cents: int) -> EscrowLedger`

1. Validate `principal_cents`: if `isinstance(principal_cents, bool) or not isinstance(principal_cents, int) or principal_cents < 1`, raise `ValueError("principal_cents must be a positive integer >= 1")`.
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

### 3.3 `apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger`

1. **Idempotency Short-Circuit (REQ-09)**:
   - Check `if event.event_id in ledger.applied_event_ids: return ledger`.
   - Executed before any state or action check so duplicate deliveries are safely ignored in `FUNDED`, `FROZEN`, and `CLOSED` states.
2. **Table-Driven Dispatch (Article VI, REQ-10 to REQ-14)**:
   - Look up `handler = _TRANSITION_TABLE.get((ledger.state, event.action))` where:
     ```python
     _TRANSITION_TABLE: dict[tuple[EscrowState, ActionKind], TransitionHandler] = {
         (EscrowState.FUNDED, ActionKind.FREEZE): _handle_freeze,
         (EscrowState.FROZEN, ActionKind.UNFREEZE): _handle_unfreeze,
         (EscrowState.FUNDED, ActionKind.RELEASE): _handle_release,
         (EscrowState.FUNDED, ActionKind.REFUND): _handle_refund,
     }
     ```
   - If `handler is None`, raise `ValueError(f"Transition ({ledger.state.value}, {event.action.value}) is not permitted")`.
   - Invoke and return `handler(ledger, event)`.
3. **Transition Handlers**:
   - `_require_zero_amount(event: EscrowEvent) -> None`: raises `ValueError` if `event.amount_cents != 0`.
   - `_require_disbursement_amount(ledger: EscrowLedger, event: EscrowEvent) -> None`: raises `ValueError` if `event.amount_cents < 1` or `event.amount_cents > ledger.held_cents`.
   - `_handle_freeze(ledger, event)`: calls `_require_zero_amount(event)`, returns a new `EscrowLedger` with `state=EscrowState.FROZEN` and `applied_event_ids=(*ledger.applied_event_ids, event.event_id)`.
   - `_handle_unfreeze(ledger, event)`: calls `_require_zero_amount(event)`, returns a new `EscrowLedger` with `state=EscrowState.FUNDED` and `applied_event_ids=(*ledger.applied_event_ids, event.event_id)`.
   - `_handle_release(ledger, event)`: calls `_require_disbursement_amount(ledger, event)`, computes `new_held = ledger.held_cents - event.amount_cents`, `new_released = ledger.released_cents + event.amount_cents`, `new_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED`, and returns a new `EscrowLedger` with `event.event_id` appended.
   - `_handle_refund(ledger, event)`: calls `_require_disbursement_amount(ledger, event)`, computes `new_held = ledger.held_cents - event.amount_cents`, `new_refunded = ledger.refunded_cents + event.amount_cents`, `new_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED`, and returns a new `EscrowLedger` with `event.event_id` appended.

### 3.4 `replay_escrow_batch(principal_cents: int, events: tuple[EscrowEvent, ...]) -> EscrowLedger`

1. Initialize `ledger = open_escrow(principal_cents)`.
2. Iterate sequentially over the finite tuple `events`:
   ```python
   for event in events:
       ledger = apply_escrow_event(ledger, event)
   return ledger
   ```
3. Complexity: `O(N * M)` where `N = len(events)` and `M <= N` is the number of unique applied events checked in `applied_event_ids`. Strictly bounded by `len(events)` with no cycles or retries.
4. If `events` is empty (`()`), the loop does not execute and the freshly opened `FUNDED` ledger is returned immediately.

---

## 4. Error Handling Behavior

All invalid inputs and forbidden transitions raise `ValueError` (or Pydantic's `ValidationError`, which is a subclass of `ValueError`). No exceptions are swallowed.

| Failure Condition | Location | Exception | Requirements |
|---|---|---|---|
| Unknown/extra field on `EscrowEvent` or `EscrowLedger` | `contracts.py` | `ValidationError` (`ValueError`) | REQ-03, REQ-04 |
| Empty `event_id` (`""`) | `contracts.py` | `ValidationError` (`ValueError`) | REQ-03 |
| Negative `amount_cents`, `held_cents`, `released_cents`, or `refunded_cents` | `contracts.py` | `ValidationError` (`ValueError`) | REQ-03, REQ-04 |
| Non-positive `principal_cents` (`<= 0`) | `contracts.py`, `transitions.open_escrow` | `ValidationError` / `ValueError` | REQ-04, REQ-08 |
| `bool`, `float`, or non-`int` monetary cent value | `contracts.py`, `transitions.open_escrow` | `ValidationError` / `ValueError` | REQ-06, REQ-08 |
| `held + released + refunded != principal` | `contracts.EscrowLedger` | `ValidationError` (`ValueError`) | REQ-05 |
| Unseen `event_id` while `state == CLOSED` | `transitions.apply_escrow_event` | `ValueError` | REQ-10 |
| `FREEZE` while `FROZEN` or `UNFREEZE` while `FUNDED` | `transitions.apply_escrow_event` | `ValueError` | REQ-11, REQ-12 |
| `RELEASE` or `REFUND` while `FROZEN` | `transitions.apply_escrow_event` | `ValueError` | REQ-13, REQ-14 |
| `FREEZE` or `UNFREEZE` with `amount_cents > 0` | `transitions._require_zero_amount` | `ValueError` | REQ-11, REQ-12 |
| `RELEASE` or `REFUND` with `amount_cents == 0` or `> held_cents` | `transitions._require_disbursement_amount` | `ValueError` | REQ-13, REQ-14 |
| Invalid event encountered mid-batch in `replay_escrow_batch` | `reconciler.replay_escrow_batch` | Propagates `ValueError` immediately | REQ-18 |

---

## 5. Verification Plan (`tests/test_escrow_fsm.py`)

Unit tests in `tests/test_escrow_fsm.py` will verify all requirements and acceptance scenarios:

1. **Contract Validation (REQ-01..06)**:
   - Enum string values for `EscrowState` and `ActionKind`.
   - Rejection of extra fields (`extra="forbid"`), empty `event_id`, negative amounts, `bool` (`True`/`False`), and `float` values for cent fields.
   - Conservation invariant enforcement on `EscrowLedger` construction.
   - Immutability (`frozen=True`) preventing attribute assignment.
2. **Escrow Initialization (REQ-07..08)**:
   - Valid positive `principal_cents` opens in `FUNDED` state with full `held_cents` and empty `applied_event_ids`.
   - Rejection of `0`, negative ints, `bool`, and `float` with `ValueError`.
3. **Transitions & Idempotency (REQ-09..15)**:
   - Partial release, full release, partial refund, and full refund transitions including automatic `FUNDED -> CLOSED` when `held_cents == 0`.
   - `FUNDED -> FROZEN -> FUNDED` cycle with zero-cent events.
   - Duplicate `event_id` returns the exact ledger unchanged in `FUNDED`, `FROZEN`, and `CLOSED` states.
   - Unseen `event_id` rejected in `CLOSED` state for all `ActionKind` values.
   - Invalid state/action pairs and out-of-range amounts (`0` for release/refund, `> held_cents`, `> 0` for freeze/unfreeze) raise `ValueError`.
   - Original `EscrowLedger` instance remains unchanged after every transition.
4. **Batch Reconciliation (REQ-16..18)**:
   - Empty `events=()` returns the initial `FUNDED` ledger.
   - Mixed sequence with duplicates (`FREEZE`, duplicate `FREEZE`, `UNFREEZE`, `RELEASE`, duplicate `RELEASE`, `REFUND`, duplicate `REFUND`) reconciles deterministically to `CLOSED`.
   - Invalid event mid-batch propagates `ValueError` immediately.
