# Design Document: Escrow Finite State Machine (`escrow_fsm`)

## 1. Architectural Overview

The `escrow_fsm` package implements a deterministic, immutable, and idempotent finite state machine (FSM) for escrow fund accounting in Python 3.14. It separates data contracts, pure state-transition logic, and batch reconciliation into three cohesive modules with a strict, acyclic dependency graph.

### 1.1 Module Layout

```
src/escrow_fsm/
├── __init__.py       # Public package re-exports
├── contracts.py      # Enums, immutable Pydantic v2 models, and structural invariants
├── transitions.py    # Pure FSM initialization and lookup-table transition handlers
└── reconciler.py     # Deterministic sequential batch replay
tests/
└── test_escrow_fsm.py # Comprehensive pytest suite covering REQ-01 through REQ-17
```

### 1.2 Dependency Flow

```mermaid
flowchart LR
    reconciler["reconciler.py"] --> transitions["transitions.py"]
    reconciler --> contracts["contracts.py"]
    transitions --> contracts
    tests["tests/test_escrow_fsm.py"] --> reconciler
    tests --> transitions
    tests --> contracts
```

### 1.3 Constitutional Alignment

- **Specification Primacy (Article I)**: All module paths, enum names/values, Pydantic model fields, and function signatures match `spec.md` verbatim.
- **Type Safety & Data Modeling (Article II)**: Targets Python 3.14 with full type annotations, `enum.StrEnum`, and immutable `pydantic.BaseModel` records (`frozen=True`, `extra="forbid"`).
- **Exact Integer Arithmetic (Article III)**: All monetary fields use exact `int` (`StrictInt` in Pydantic models, rejecting `bool` and `float`). All arithmetic is integer addition and subtraction.
- **Input Containment (Article IV)**: `ConfigDict(extra="forbid", frozen=True)` rejects unexpected payload fields on all models; `open_escrow` validates exact `int` (excluding `bool`) inputs.
- **Fault Handling & Bounded Execution (Article V)**: Invalid transitions and inputs raise descriptive `ValueError` exceptions (including Pydantic `ValidationError`, which subclasses `ValueError`). No exceptions are swallowed, and `replay_escrow_batch` iterates finitely over `events`.
- **Cohesion & Clean Control Flow (Article VI)**: Action dispatch in `transitions.py` uses a `dict[ActionKind, TransitionHandler]` lookup table rather than `if/elif` chains.

---

## 2. Module Designs & Public Definitions

### 2.1 `src/escrow_fsm/contracts.py`

Responsible exclusively for domain enums, immutable data transfer models, and structural invariants.

```python
from enum import StrEnum
from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator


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
    amount_cents: StrictInt = Field(default=0, ge=0)


class EscrowLedger(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    principal_cents: StrictInt = Field(gt=0)
    held_cents: StrictInt = Field(ge=0)
    released_cents: StrictInt = Field(ge=0)
    refunded_cents: StrictInt = Field(ge=0)
    state: EscrowState
    applied_event_ids: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _validate_conservation_of_funds(self) -> "EscrowLedger":
        total_cents = self.held_cents + self.released_cents + self.refunded_cents
        if total_cents != self.principal_cents:
            raise ValueError(
                f"Conservation of funds violated: held ({self.held_cents}) + "
                f"released ({self.released_cents}) + refunded ({self.refunded_cents}) "
                f"= {total_cents} != principal ({self.principal_cents})."
            )
        return self
```

**Design Rationale:**
- `StrictInt` (Pydantic's `Annotated[int, Strict()]`) guarantees that `float` (e.g., `100.0`), `bool` (e.g., `True`), and numeric strings are rejected for cent fields while preserving `int` static typing.
- `ConfigDict(extra="forbid", frozen=True)` rejects unexpected fields (REQ-03, REQ-04) and enforces immutability at the model layer (REQ-14), while still allowing string-to-`StrEnum` coercion (e.g., `action="freeze"` -> `ActionKind.FREEZE`).
- `event_id: str = Field(min_length=1)` ensures non-empty event identifiers.
- `_validate_conservation_of_funds` guarantees `held_cents + released_cents + refunded_cents == principal_cents` on every constructed `EscrowLedger`.

---

### 2.2 `src/escrow_fsm/transitions.py`

Responsible for opening an escrow ledger and applying pure, idempotent state transitions via a lookup table.

```python
from collections.abc import Callable

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState

type TransitionHandler = Callable[[EscrowLedger, EscrowEvent], EscrowLedger]


def open_escrow(principal_cents: int) -> EscrowLedger: ...

def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger: ...
```

#### Internal Helpers & Lookup Table

Each `ActionKind` maps to a cohesive, single-purpose pure handler function:

- `_handle_freeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger`
- `_handle_unfreeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger`
- `_handle_release(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger`
- `_handle_refund(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger`

Shared disbursement validation helper (optional private helper `_validate_disbursement(ledger: EscrowLedger, event: EscrowEvent) -> None`) avoids duplicating the `FUNDED` state check and `1 <= amount_cents <= held_cents` bounds check between `_handle_release` and `_handle_refund`.

```python
_ACTION_HANDLERS: dict[ActionKind, TransitionHandler] = {
    ActionKind.FREEZE: _handle_freeze,
    ActionKind.UNFREEZE: _handle_unfreeze,
    ActionKind.RELEASE: _handle_release,
    ActionKind.REFUND: _handle_refund,
}
```

---

### 2.3 `src/escrow_fsm/reconciler.py`

Responsible for deterministic batch replay of an ordered tuple of `EscrowEvent` records.

```python
from escrow_fsm.contracts import EscrowEvent, EscrowLedger
from escrow_fsm.transitions import apply_escrow_event, open_escrow


def replay_escrow_batch(
    principal_cents: int,
    events: tuple[EscrowEvent, ...],
) -> EscrowLedger: ...
```

---

### 2.4 `src/escrow_fsm/__init__.py`

Re-exports the public API (`ActionKind`, `EscrowEvent`, `EscrowLedger`, `EscrowState`, `apply_escrow_event`, `open_escrow`, `replay_escrow_batch`) with an explicit `__all__` list for clean package imports.

---

## 3. State Machine & Algorithms

### 3.1 State Transition Diagram

```mermaid
stateDiagram-v2
    [*] --> FUNDED : open_escrow(principal_cents >= 1)
    FUNDED --> FROZEN : FREEZE (amount_cents == 0)
    FROZEN --> FUNDED : UNFREEZE (amount_cents == 0)
    FUNDED --> FUNDED : RELEASE / REFUND (1 <= amount_cents < held_cents)
    FUNDED --> CLOSED : RELEASE / REFUND (amount_cents == held_cents)
    CLOSED --> [*]
```

*Note: Any duplicate `event_id` already present in `ledger.applied_event_ids` is a no-op self-transition in `FUNDED`, `FROZEN`, and `CLOSED`.*

### 3.2 Transition Matrix (Unseen Events)

| Current State | Action | Preconditions | Next State | Balance Updates |
| :--- | :--- | :--- | :--- | :--- |
| `FUNDED` | `FREEZE` | `amount_cents == 0` | `FROZEN` | Unchanged |
| `FUNDED` | `UNFREEZE` | *Invalid* | Raises `ValueError` | — |
| `FUNDED` | `RELEASE` | `1 <= amount_cents <= held_cents` | `CLOSED` if `new_held == 0` else `FUNDED` | `held -= amt`, `released += amt` |
| `FUNDED` | `REFUND` | `1 <= amount_cents <= held_cents` | `CLOSED` if `new_held == 0` else `FUNDED` | `held -= amt`, `refunded += amt` |
| `FROZEN` | `UNFREEZE` | `amount_cents == 0` | `FUNDED` | Unchanged |
| `FROZEN` | `FREEZE` | *Invalid* | Raises `ValueError` | — |
| `FROZEN` | `RELEASE` | *Invalid* | Raises `ValueError` | — |
| `FROZEN` | `REFUND` | *Invalid* | Raises `ValueError` | — |
| `CLOSED` | *Any* | *Invalid* | Raises `ValueError` | — |

### 3.3 Algorithm: `open_escrow(principal_cents: int) -> EscrowLedger`

1. Validate type strictly: if `isinstance(principal_cents, bool) or not isinstance(principal_cents, int)`, raise `ValueError("principal_cents must be a strictly positive integer.")`.
2. Validate lower bound: if `principal_cents < 1`, raise `ValueError(f"principal_cents must be >= 1, got {principal_cents}.")`.
3. Construct and return:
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

### 3.4 Algorithm: `apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger`

1. **Idempotency Guard (highest precedence, REQ-08)**:
   - If `event.event_id in ledger.applied_event_ids`, return `ledger` unchanged immediately. This applies in `FUNDED`, `FROZEN`, and `CLOSED` states.
2. **Closed State Guard (REQ-09)**:
   - If `ledger.state == EscrowState.CLOSED`, raise `ValueError(f"Cannot apply unseen event '{event.event_id}' to a CLOSED escrow ledger.")`.
3. **Lookup-Table Dispatch (REQ-14)**:
   - Retrieve `handler = _ACTION_HANDLERS.get(event.action)`.
   - If `handler is None`, raise `ValueError(f"Unsupported escrow action: {event.action!r}.")`.
   - Return `handler(ledger, event)`.

#### Handler Logic

- **`_handle_freeze(ledger, event)` (REQ-10)**:
  1. Require `ledger.state == EscrowState.FUNDED`; else raise `ValueError`.
  2. Require `event.amount_cents == 0`; else raise `ValueError`.
  3. Return new `EscrowLedger` with `state=EscrowState.FROZEN`, identical balances, and `applied_event_ids=(*ledger.applied_event_ids, event.event_id)`.

- **`_handle_unfreeze(ledger, event)` (REQ-11)**:
  1. Require `ledger.state == EscrowState.FROZEN`; else raise `ValueError`.
  2. Require `event.amount_cents == 0`; else raise `ValueError`.
  3. Return new `EscrowLedger` with `state=EscrowState.FUNDED`, identical balances, and `applied_event_ids=(*ledger.applied_event_ids, event.event_id)`.

- **`_handle_release(ledger, event)` (REQ-12)**:
  1. Require `ledger.state == EscrowState.FUNDED`; else raise `ValueError`.
  2. Require `1 <= event.amount_cents <= ledger.held_cents`; else raise `ValueError`.
  3. Compute `new_held = ledger.held_cents - event.amount_cents`, `new_released = ledger.released_cents + event.amount_cents`.
  4. Compute `new_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED`.
  5. Return new `EscrowLedger` with updated `held_cents`, `released_cents`, unchanged `refunded_cents`, `state=new_state`, and `applied_event_ids=(*ledger.applied_event_ids, event.event_id)`.

- **`_handle_refund(ledger, event)` (REQ-13)**:
  1. Require `ledger.state == EscrowState.FUNDED`; else raise `ValueError`.
  2. Require `1 <= event.amount_cents <= ledger.held_cents`; else raise `ValueError`.
  3. Compute `new_held = ledger.held_cents - event.amount_cents`, `new_refunded = ledger.refunded_cents + event.amount_cents`.
  4. Compute `new_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED`.
  5. Return new `EscrowLedger` with updated `held_cents`, unchanged `released_cents`, updated `refunded_cents`, `state=new_state`, and `applied_event_ids=(*ledger.applied_event_ids, event.event_id)`.

### 3.5 Algorithm: `replay_escrow_batch(principal_cents: int, events: tuple[EscrowEvent, ...]) -> EscrowLedger`

1. Initialize `ledger = open_escrow(principal_cents)` (raises `ValueError` if `principal_cents` is invalid).
2. Iterate sequentially: `for event in events: ledger = apply_escrow_event(ledger, event)`.
   - If `events` is empty `()`, the loop executes zero times and returns the initial `FUNDED` ledger (REQ-16).
   - Any `ValueError` raised by `apply_escrow_event` propagates immediately without being caught or suppressed (REQ-17).
3. Return `ledger`.

**Complexity:**
- Let $N$ be the number of events in `events`. Because `applied_event_ids` is a `tuple[str, ...]`, each `apply_escrow_event` call is $O(|\text{applied\_event\_ids}|)$ for membership lookup and tuple copy, and `replay_escrow_batch` executes in strictly bounded $O(N^2)$ worst-case time (with tiny constant factor for typical escrow lifecycles) and $O(N)$ space, with zero risk of unbounded loops or recursion.

---

## 4. Error-Handling Behavior

All invalid inputs and state-transition violations raise descriptive `ValueError` (or Pydantic `ValidationError`, which is a subclass of `ValueError`). No errors are silently swallowed.

| Condition | Triggering Function / Model | Exception Raised |
| :--- | :--- | :--- |
| Extra/unexpected fields in payload | `EscrowEvent`, `EscrowLedger` | `ValidationError` (`ValueError`) |
| Empty `event_id` (`""`) | `EscrowEvent` | `ValidationError` (`ValueError`) |
| Negative `amount_cents` or float/bool `amount_cents` | `EscrowEvent` | `ValidationError` (`ValueError`) |
| `principal_cents <= 0` or float/bool | `EscrowLedger`, `open_escrow` | `ValueError` / `ValidationError` |
| `held + released + refunded != principal` | `EscrowLedger` | `ValidationError` (`ValueError`) |
| Unseen event applied to `CLOSED` ledger | `apply_escrow_event` | `ValueError` |
| `FREEZE` when not `FUNDED` or `amount_cents != 0` | `_handle_freeze` | `ValueError` |
| `UNFREEZE` when not `FROZEN` or `amount_cents != 0` | `_handle_unfreeze` | `ValueError` |
| `RELEASE` when not `FUNDED` or `amount_cents < 1` or `> held_cents` | `_handle_release` | `ValueError` |
| `REFUND` when not `FUNDED` or `amount_cents < 1` or `> held_cents` | `_handle_refund` | `ValueError` |
| Invalid event within batch replay | `replay_escrow_batch` | Propagated `ValueError` |

---

## 5. Verification & Testing Strategy

`tests/test_escrow_fsm.py` will use `pytest` to verify every requirement (`REQ-01` through `REQ-17`) and acceptance scenario:

1. **Contract Validation Tests**:
   - Verify enum values for `EscrowState` and `ActionKind`.
   - Verify `EscrowEvent` defaults (`amount_cents=0`), rejects negative amounts, rejects `float`/`bool` amounts, rejects empty `event_id`, rejects extra fields (`extra="forbid"`), and enforces immutability (`frozen=True`).
   - Verify `EscrowLedger` enforces `principal_cents > 0`, non-negative balances, exact conservation of funds (`held + released + refunded == principal`), rejects extra fields, and enforces immutability.
2. **Escrow Initialization Tests**:
   - Valid positive integers (`1`, `10_000`) return `FUNDED` ledger with full `held_cents` and empty `applied_event_ids`.
   - Invalid values (`0`, `-1`, `-500`, `True`, `False`, `100.0`) raise `ValueError`.
3. **State Transition & Conservation Tests**:
   - Partial `RELEASE` and partial `REFUND` keep ledger `FUNDED` and conserve principal.
   - Full `RELEASE`, full `REFUND`, and mixed `RELEASE` + `REFUND` exhausting `held_cents` transition ledger to `CLOSED`.
   - `FREEZE` (`FUNDED -> FROZEN`) and `UNFREEZE` (`FROZEN -> FUNDED`) with `amount_cents == 0` preserve balances.
   - Original `EscrowLedger` instance is never mutated in place.
4. **Invalid Transition & Guard Tests**:
   - `FREEZE` or `UNFREEZE` with `amount_cents > 0` raises `ValueError`.
   - `FREEZE` on `FROZEN`, `UNFREEZE` on `FUNDED` raise `ValueError`.
   - `RELEASE` or `REFUND` on `FROZEN` raises `ValueError`.
   - `RELEASE` or `REFUND` with `amount_cents == 0` or `amount_cents > held_cents` raises `ValueError`.
   - Any unseen event on `CLOSED` raises `ValueError`.
5. **Idempotency Tests**:
   - Re-applying an already-applied `event_id` in `FUNDED`, `FROZEN`, and `CLOSED` states returns the exact unchanged ledger without raising.
6. **Batch Reconciliation Tests**:
   - Empty tuple `()` returns newly opened `FUNDED` ledger.
   - Mixed sequence with `RELEASE`, duplicate `RELEASE`, `FREEZE`, `UNFREEZE`, `REFUND`, and post-close duplicate `REFUND` produces expected `CLOSED` ledger with deduplicated `applied_event_ids`.
   - Invalid event mid-batch propagates `ValueError`.
