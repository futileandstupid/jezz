# Design Document: Escrow Finite-State Machine (`escrow_fsm`)

## 1. Architecture Overview

`escrow_fsm` is a pure, deterministic, integer-exact Python 3.14 package organized into three cohesive modules plus a unit test suite:

```
src/escrow_fsm/
├── __init__.py       # Package exports
├── contracts.py      # Enums (EscrowState, ActionKind) and immutable Pydantic v2 models
├── transitions.py    # Pure FSM constructors and lookup-table transition engine
└── reconciler.py     # Deterministic batch replay entry point
tests/
└── test_escrow_fsm.py # pytest unit test suite covering all requirements and scenarios
```

### Module Dependency Graph

```text
reconciler.py ──▶ transitions.py ──▶ contracts.py
                       ▲                  ▲
                       └── test_escrow_fsm.py
```

- **`contracts.py`** has no internal dependencies (only `enum.StrEnum` and `pydantic`). It owns all domain types, strict integer validation, and ledger-level invariants.
- **`transitions.py`** depends only on `contracts.py`. It implements `open_escrow` and `apply_escrow_event` as pure functions that never mutate input ledgers.
- **`reconciler.py`** depends on `contracts.py` and `transitions.py`. It folds an ordered `tuple[EscrowEvent, ...]` over an initial escrow ledger.

### Core Architectural Principles
1. **Exact Integer Arithmetic**: Every monetary quantity is represented as `int` cents. No `float` values are accepted or produced anywhere in the package.
2. **Immutability**: Both `EscrowEvent` and `EscrowLedger` use `ConfigDict(extra="forbid", frozen=True)`, and `applied_event_ids` is a `tuple[str, ...]`. Transitions construct and return new `EscrowLedger` instances.
3. **Lookup-Table Dispatch**: `apply_escrow_event` routes actions through a `dict[ActionKind, _TransitionHandler]` dispatch table rather than a chained `if/elif` block.
4. **Fail-Fast Validation**: All invalid types, out-of-range amounts, illegal state transitions, and unexpected fields raise descriptive `ValueError` (or Pydantic `ValidationError`, which subclasses `ValueError`). No exceptions are swallowed.

---

## 2. Public Module, Type, and Function Definitions

### 2.1 `src/escrow_fsm/contracts.py`

```python
from enum import StrEnum
from typing import Any
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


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

#### Contract Validation Rules

1. **Strict Integer Guard (`_validate_strict_int`)**:
   - Applied as `@field_validator(..., mode="before")` to `EscrowEvent.amount_cents` and `EscrowLedger` fields `principal_cents`, `held_cents`, `released_cents`, and `refunded_cents`.
   - Explicitly rejects `bool` (`isinstance(value, bool)`) and any non-`int` value (`not isinstance(value, int)`), including `float` and numeric `str`, raising `ValueError("Monetary cent fields must be exact integers, not bool or float")`.
   - Preserves the exact public field annotations (`int`) and Pydantic numeric bounds (`gt=0`, `ge=0`).
2. **Event Identifier Guard (`_validate_event_id`)**:
   - Applied as `@field_validator("event_id", mode="before")` on `EscrowEvent`.
   - Rejects non-`str` values and empty or whitespace-only strings (`not value.strip()`), raising `ValueError("event_id must be a non-empty string")`.
3. **Ledger Invariants (`_validate_ledger_invariants`)**:
   - Applied as `@model_validator(mode="after")` on `EscrowLedger`.
   - **Cent Conservation**: Checks `self.held_cents + self.released_cents + self.refunded_cents == self.principal_cents`. If violated, raises `ValueError` detailing the mismatch.
   - **State Consistency**: Checks:
     - If `self.state == EscrowState.CLOSED` and `self.held_cents != 0`: raises `ValueError("CLOSED escrow must have held_cents == 0")`.
     - If `self.state != EscrowState.CLOSED` and `self.held_cents == 0`: raises `ValueError("Escrow with held_cents == 0 must be in CLOSED state")`.
4. **Extra Fields**:
   - `ConfigDict(extra="forbid", frozen=True)` rejects any unexpected keys during instantiation or `model_validate` / `model_validate_json` with Pydantic `ValidationError`.

---

### 2.2 `src/escrow_fsm/transitions.py`

```python
from collections.abc import Callable
from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState

type _TransitionHandler = Callable[[EscrowLedger, EscrowEvent], EscrowLedger]

def open_escrow(principal_cents: int) -> EscrowLedger: ...

def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger: ...
```

#### `open_escrow(principal_cents: int) -> EscrowLedger`
1. Validate `not isinstance(principal_cents, bool) and isinstance(principal_cents, int)`. If false, raise `ValueError("principal_cents must be an exact integer")`.
2. Validate `principal_cents >= 1`. If false, raise `ValueError(f"principal_cents must be >= 1, got {principal_cents}")`.
3. Return:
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

#### `apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger`

Execution order is strictly defined to guarantee idempotency across all states, including `CLOSED`:

1. **Idempotency Check (REQ-008)**:
   - If `event.event_id in ledger.applied_event_ids`, immediately return `ledger` unchanged.
   - This runs *before* the `CLOSED` state guard and *before* action dispatch, ensuring duplicate deliveries are always safe no-ops in `FUNDED`, `FROZEN`, and `CLOSED`.
2. **Terminal State Guard (REQ-009)**:
   - If `ledger.state == EscrowState.CLOSED`, raise `ValueError(f"Cannot apply unseen event '{event.event_id}' to a CLOSED escrow ledger")`.
3. **Lookup-Table Dispatch (REQ-017)**:
   - Look up `handler = _ACTION_HANDLERS.get(event.action)`.
   - If `handler is None`, raise `ValueError(f"Unsupported escrow action: {event.action!r}")`.
   - Return `handler(ledger, event)`.

#### State Transition Table & Handlers

| Current State | Action | Preconditions | Next State | Balance Updates | `applied_event_ids` |
|---|---|---|---|---|---|
| Any (`FUNDED`/`FROZEN`/`CLOSED`) | Any | `event_id` already in `applied_event_ids` | Unchanged | Unchanged | Unchanged |
| `CLOSED` | Any | Unseen `event_id` | Error (`ValueError`) | — | — |
| `FUNDED` | `FREEZE` | `amount_cents == 0` | `FROZEN` | Unchanged | Append `event_id` |
| `FROZEN` | `UNFREEZE` | `amount_cents == 0` | `FUNDED` | Unchanged | Append `event_id` |
| `FUNDED` | `RELEASE` | `1 <= amount_cents <= held_cents` | `CLOSED` if `new_held == 0` else `FUNDED` | `held -= amt`, `released += amt` | Append `event_id` |
| `FUNDED` | `REFUND` | `1 <= amount_cents <= held_cents` | `CLOSED` if `new_held == 0` else `FUNDED` | `held -= amt`, `refunded += amt` | Append `event_id` |
| Any other combination | — | — | Error (`ValueError`) | — | — |

Private handler functions registered in `_ACTION_HANDLERS: dict[ActionKind, _TransitionHandler]`:

- **`_handle_freeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger`**:
  - Require `ledger.state == EscrowState.FUNDED`; else raise `ValueError`.
  - Require `event.amount_cents == 0`; else raise `ValueError`.
  - Return `ledger.model_copy(update={"state": EscrowState.FROZEN, "applied_event_ids": (*ledger.applied_event_ids, event.event_id)})` (or construct a validated `EscrowLedger` directly so all invariants re-verify on every transition).
- **`_handle_unfreeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger`**:
  - Require `ledger.state == EscrowState.FROZEN`; else raise `ValueError`.
  - Require `event.amount_cents == 0`; else raise `ValueError`.
  - Construct and return new `EscrowLedger` with `state=EscrowState.FUNDED` and `event.event_id` appended.
- **`_validate_funded_transfer(ledger: EscrowLedger, event: EscrowEvent) -> None`**:
  - Shared helper for `RELEASE` and `REFUND`.
  - Require `ledger.state == EscrowState.FUNDED`; else raise `ValueError`.
  - Require `1 <= event.amount_cents <= ledger.held_cents`; else raise `ValueError`.
- **`_handle_release(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger`**:
  - Call `_validate_funded_transfer(ledger, event)`.
  - Compute `new_held = ledger.held_cents - event.amount_cents` and `new_released = ledger.released_cents + event.amount_cents`.
  - Compute `new_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED`.
  - Construct and return new `EscrowLedger` with updated `held_cents`, `released_cents`, `state`, and `applied_event_ids`.
- **`_handle_refund(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger`**:
  - Call `_validate_funded_transfer(ledger, event)`.
  - Compute `new_held = ledger.held_cents - event.amount_cents` and `new_refunded = ledger.refunded_cents + event.amount_cents`.
  - Compute `new_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED`.
  - Construct and return new `EscrowLedger` with updated `held_cents`, `refunded_cents`, `state`, and `applied_event_ids`.

Constructing a fresh `EscrowLedger(...)` (rather than bypassing validation via `model_copy`) guarantees that the cent-conservation and state-consistency invariants are checked at runtime on every single transition.

---

### 2.3 `src/escrow_fsm/reconciler.py`

```python
from escrow_fsm.contracts import EscrowEvent, EscrowLedger
from escrow_fsm.transitions import apply_escrow_event, open_escrow

def replay_escrow_batch(
    principal_cents: int,
    events: tuple[EscrowEvent, ...],
) -> EscrowLedger: ...
```

#### Algorithm
1. Initialize `ledger = open_escrow(principal_cents)`.
2. Iterate strictly in sequence over `events` (bounded by `len(events)`):
   ```python
   for event in events:
       ledger = apply_escrow_event(ledger, event)
   ```
3. Return `ledger`.

#### Complexity & Determinism
- Time complexity: $O(N \cdot K)$ where $N = |\text{events}|$ and $K \le N$ is the number of unique applied events checked via tuple membership. Because `applied_event_ids` is an immutable tuple preserving insertion order and `events` is a finite tuple, execution is strictly bounded and deterministic.
- No internal state is mutated or cached across calls.

---

## 3. Error-Handling Matrix

| Condition | Function / Model | Exception Raised |
|---|---|---|
| Unexpected extra field in payload | `EscrowEvent`, `EscrowLedger` | `pydantic.ValidationError` |
| `bool`, `float`, or `str` passed for cent field | `EscrowEvent`, `EscrowLedger`, `open_escrow` | `ValidationError` / `ValueError` |
| Empty or whitespace-only `event_id` | `EscrowEvent` | `ValidationError` |
| `amount_cents < 0` | `EscrowEvent` | `ValidationError` |
| `principal_cents < 1` | `EscrowLedger`, `open_escrow`, `replay_escrow_batch` | `ValidationError` / `ValueError` |
| `held + released + refunded != principal` | `EscrowLedger` | `ValidationError` |
| `state == CLOSED` with `held_cents > 0`, or `state != CLOSED` with `held_cents == 0` | `EscrowLedger` | `ValidationError` |
| Unseen event applied to `CLOSED` ledger | `apply_escrow_event`, `replay_escrow_batch` | `ValueError` |
| `FREEZE` when `state != FUNDED` or `amount_cents != 0` | `apply_escrow_event`, `replay_escrow_batch` | `ValueError` |
| `UNFREEZE` when `state != FROZEN` or `amount_cents != 0` | `apply_escrow_event`, `replay_escrow_batch` | `ValueError` |
| `RELEASE` / `REFUND` when `state != FUNDED` | `apply_escrow_event`, `replay_escrow_batch` | `ValueError` |
| `RELEASE` / `REFUND` with `amount_cents < 1` or `amount_cents > held_cents` | `apply_escrow_event`, `replay_escrow_batch` | `ValueError` |

Note: `pydantic.ValidationError` inherits from `ValueError`, so callers catching `ValueError` consistently handle both model validation and transition guard failures.

---

## 4. Verification & Test Plan (`tests/test_escrow_fsm.py`)

Unit tests will verify every requirement (`REQ-001`–`REQ-019`) and acceptance scenario:

1. **Contracts & Invariants (`REQ-001`–`REQ-005`)**:
   - Enum string values for `EscrowState` and `ActionKind`.
   - `EscrowEvent` defaults (`amount_cents == 0`), rejection of negative amounts, `bool`/`float` amounts, empty/whitespace `event_id`, and extra fields.
   - `EscrowLedger` rejection of extra fields, non-int cent fields, cent-conservation violations, and `CLOSED`/`held_cents == 0` state mismatches.
   - Immutability (`frozen=True`) verified by asserting `ValidationError` on attribute assignment.
2. **Opening Escrows (`REQ-006`–`REQ-007`)**:
   - Valid opening (`principal_cents=10000`, `1`).
   - Rejection of `0`, `-500`, `True`, `False`, `10.0`, and `"100"` with `ValueError`.
3. **State Transitions (`REQ-010`–`REQ-017`)**:
   - Partial `RELEASE`, full `RELEASE` closing escrow, partial `REFUND`, full `REFUND` closing escrow, mixed `RELEASE` + `REFUND` closing escrow.
   - `FREEZE` and `UNFREEZE` round-trip preserving balances and appending `event_id`s.
   - Invalid transitions: `FREEZE` with `amount_cents > 0`, `FREEZE` while `FROZEN`, `UNFREEZE` while `FUNDED`, `UNFREEZE` with `amount_cents > 0`, `RELEASE`/`REFUND` while `FROZEN`, `RELEASE`/`REFUND` with `amount_cents == 0` or `amount_cents > held_cents`.
   - Original input `EscrowLedger` remains unmodified after every transition.
4. **Idempotency & Terminal State (`REQ-008`–`REQ-009`)**:
   - Duplicate `event_id` returns ledger unchanged in `FUNDED`, `FROZEN`, and `CLOSED` states.
   - Unseen `event_id` in `CLOSED` state raises `ValueError` for all four `ActionKind` values.
5. **Batch Reconciliation (`REQ-018`–`REQ-019`)**:
   - Empty event tuple returns freshly opened `FUNDED` ledger.
   - Mixed batch with duplicate `FREEZE`, `UNFREEZE`, `RELEASE`, and `REFUND` events converges to exact `CLOSED` ledger.
   - Error propagation when `principal_cents` is invalid or any mid-batch event fails validation.
