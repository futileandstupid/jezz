# Design Document: Escrow Finite-State Machine (`escrow_fsm`)

## 1. Architecture Overview

`escrow_fsm` is structured as a three-module Python 3.14 package with strict unidirectional dependencies, immutable Pydantic data contracts, exact integer-cent arithmetic, and table-driven FSM transition dispatch.

### Package Layout & Dependency Graph

```
src/escrow_fsm/
├── __init__.py       # Optional package re-exports (no circular imports)
├── contracts.py      # StrEnums & immutable Pydantic models (no internal deps)
├── transitions.py    # Pure FSM opening & event-application logic (depends on contracts)
└── reconciler.py     # Deterministic batch replay (depends on contracts, transitions)
tests/
└── test_escrow_fsm.py # Pytest unit & scenario test suite
```

Dependency direction is strictly acyclic:

`reconciler.py` -> `transitions.py` -> `contracts.py`

### Design Principles
- **Immutability:** `EscrowEvent` and `EscrowLedger` use `ConfigDict(frozen=True, extra="forbid")`. All transitions are pure functions returning a new `EscrowLedger` (or the existing instance on idempotent no-op).
- **Exact Integer Arithmetic:** All monetary values are validated as exact Python `int` (explicitly rejecting `bool` and `float`) and manipulated strictly with integer addition/subtraction. Cent conservation (`held_cents + released_cents + refunded_cents == principal_cents`) is enforced on every `EscrowLedger` construction.
- **Table-Driven Dispatch:** `apply_escrow_event` dispatches `ActionKind` handlers via an immutable lookup table (`dict[ActionKind, _TransitionHandler]`) rather than an `if/elif` chain (Article VI, REQ-18).
- **Fail-Fast Error Handling:** Invalid inputs or disallowed state transitions raise descriptive `ValueError` (or Pydantic `ValidationError`, which subclasses `ValueError`) without swallowing exceptions.

---

## 2. Module Specifications & Public API

### 2.1 `src/escrow_fsm/contracts.py`

Defines the domain enumerations and validated immutable models.

```python
from enum import StrEnum
from typing import Any
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


def _require_exact_int(value: Any) -> int:
    """Reject booleans, floats, and non-integer types before Pydantic coercion."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"Expected exact int, got {type(value).__name__}")
    return value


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

    @field_validator("amount_cents", mode="before")
    @classmethod
    def _validate_amount_exact_int(cls, value: Any) -> int:
        return _require_exact_int(value)


class EscrowLedger(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    principal_cents: int = Field(gt=0)
    held_cents: int = Field(ge=0)
    released_cents: int = Field(ge=0)
    refunded_cents: int = Field(ge=0)
    state: EscrowState
    applied_event_ids: tuple[str, ...] = ()

    @field_validator(
        "principal_cents",
        "held_cents",
        "released_cents",
        "refunded_cents",
        mode="before",
    )
    @classmethod
    def _validate_cents_exact_int(cls, value: Any) -> int:
        return _require_exact_int(value)

    @model_validator(mode="after")
    def _validate_cent_conservation(self) -> "EscrowLedger":
        total_cents = self.held_cents + self.released_cents + self.refunded_cents
        if total_cents != self.principal_cents:
            raise ValueError(
                "Cent conservation violated: "
                f"held({self.held_cents}) + released({self.released_cents}) "
                f"+ refunded({self.refunded_cents}) = {total_cents} "
                f"!= principal({self.principal_cents})"
            )
        return self
```

#### Key Contract Decisions
- Using `@field_validator(..., mode="before")` with `_require_exact_int` prevents Pydantic v2 from silently coercing `bool` (`True` -> `1`), `float` (`100.0` -> `100`), or numeric strings (`"100"` -> `100`), satisfying REQ-2, REQ-3, and REQ-5 while preserving the exact field annotations from `spec.md`.
- `ConfigDict(frozen=True, extra="forbid")` guarantees immutability (REQ-4) and rejects undeclared fields (REQ-2, REQ-3).
- `_validate_cent_conservation` enforces `held_cents + released_cents + refunded_cents == principal_cents` on every ledger instantiation (REQ-3).

---

### 2.2 `src/escrow_fsm/transitions.py`

Implements escrow creation and deterministic FSM transition logic.

#### Public Signatures

```python
from collections.abc import Callable
from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState

type _TransitionHandler = Callable[[EscrowLedger, EscrowEvent], EscrowLedger]

def open_escrow(principal_cents: int) -> EscrowLedger: ...
def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger: ...
```

#### Algorithm: `open_escrow(principal_cents: int) -> EscrowLedger`
1. Validate `principal_cents` is an exact `int` (`not isinstance(principal_cents, bool) and isinstance(principal_cents, int)`) and `principal_cents >= 1`. Otherwise raise a descriptive `ValueError` (REQ-7).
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
   (REQ-6).

#### Algorithm: `apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger`
1. **Global Idempotency Check (REQ-8):**
   If `event.event_id in ledger.applied_event_ids`, immediately return `ledger` unchanged. This check runs **before** state or amount checks so duplicate deliveries are always safe in `FUNDED`, `FROZEN`, and `CLOSED` states.
2. **Terminal State Guard (REQ-9):**
   If `ledger.state == EscrowState.CLOSED`, raise `ValueError(f"Cannot apply unseen event '{event.event_id}' to a closed escrow ledger")`.
3. **Lookup-Table Dispatch (REQ-18):**
   Look up `handler = _ACTION_HANDLERS.get(event.action)`. If `handler is None`, raise `ValueError(f"Unsupported escrow action: {event.action!r}")`. Return `handler(ledger, event)`.

#### Action Handler Table (`_ACTION_HANDLERS`)

```python
_ACTION_HANDLERS: dict[ActionKind, _TransitionHandler] = {
    ActionKind.FREEZE: _handle_freeze,
    ActionKind.UNFREEZE: _handle_unfreeze,
    ActionKind.RELEASE: _handle_release,
    ActionKind.REFUND: _handle_refund,
}
```

#### State Transition Matrix (Unseen `event_id`)

| Current State | Action | Amount Constraint | Next State | Balance Updates | On Violation |
| --- | --- | --- | --- | --- | --- |
| `FUNDED` | `FREEZE` | `amount_cents == 0` | `FROZEN` | Unchanged | `ValueError` |
| `FROZEN` | `UNFREEZE` | `amount_cents == 0` | `FUNDED` | Unchanged | `ValueError` |
| `FUNDED` | `RELEASE` | `1 <= amount_cents <= held_cents` | `CLOSED` if `new_held == 0` else `FUNDED` | `held -= amt`, `released += amt` | `ValueError` |
| `FUNDED` | `REFUND` | `1 <= amount_cents <= held_cents` | `CLOSED` if `new_held == 0` else `FUNDED` | `held -= amt`, `refunded += amt` | `ValueError` |
| `FROZEN` | `FREEZE`, `RELEASE`, `REFUND` | Any | — | — | `ValueError` |
| `FUNDED` | `UNFREEZE` | Any | — | — | `ValueError` |
| `CLOSED` | Any | Any | — | — | `ValueError` |

#### Handler Details
- `_handle_freeze(ledger, event)` (REQ-10, REQ-11):
  - Require `ledger.state == EscrowState.FUNDED` and `event.amount_cents == 0`; else raise `ValueError`.
  - Return new `EscrowLedger` with `state=EscrowState.FROZEN` and `applied_event_ids=(*ledger.applied_event_ids, event.event_id)`.
- `_handle_unfreeze(ledger, event)` (REQ-12, REQ-13):
  - Require `ledger.state == EscrowState.FROZEN` and `event.amount_cents == 0`; else raise `ValueError`.
  - Return new `EscrowLedger` with `state=EscrowState.FUNDED` and `applied_event_ids=(*ledger.applied_event_ids, event.event_id)`.
- `_handle_release(ledger, event)` (REQ-14, REQ-15):
  - Require `ledger.state == EscrowState.FUNDED` and `1 <= event.amount_cents <= ledger.held_cents`; else raise `ValueError`.
  - Compute `new_held = ledger.held_cents - event.amount_cents` and `new_released = ledger.released_cents + event.amount_cents`.
  - Set `next_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED`.
  - Return new `EscrowLedger` with updated balances, `state=next_state`, and `applied_event_ids=(*ledger.applied_event_ids, event.event_id)`.
- `_handle_refund(ledger, event)` (REQ-16, REQ-17):
  - Require `ledger.state == EscrowState.FUNDED` and `1 <= event.amount_cents <= ledger.held_cents`; else raise `ValueError`.
  - Compute `new_held = ledger.held_cents - event.amount_cents` and `new_refunded = ledger.refunded_cents + event.amount_cents`.
  - Set `next_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED`.
  - Return new `EscrowLedger` with updated balances, `state=next_state`, and `applied_event_ids=(*ledger.applied_event_ids, event.event_id)`.

*(Note: `_handle_release` and `_handle_refund` may delegate their shared state/bounds validation to a small private helper `_validate_funded_monetary_event(ledger, event)` to avoid duplication while keeping each handler concise and readable.)*

---

### 2.3 `src/escrow_fsm/reconciler.py`

Implements deterministic, bounded batch event replay.

#### Public Signature

```python
from escrow_fsm.contracts import EscrowEvent, EscrowLedger
from escrow_fsm.transitions import apply_escrow_event, open_escrow

def replay_escrow_batch(
    principal_cents: int,
    events: tuple[EscrowEvent, ...],
) -> EscrowLedger: ...
```

#### Algorithm: `replay_escrow_batch`
1. Initialize `ledger = open_escrow(principal_cents)` (raises `ValueError` if `principal_cents` is invalid; REQ-19, REQ-21).
2. Iterate strictly once over `events` in tuple order (bounded by `len(events)`, guaranteeing termination with no cycles):
   ```python
   for event in events:
       ledger = apply_escrow_event(ledger, event)
   ```
3. Return `ledger`.
   - If `events` is empty `()`, returns the initial `FUNDED` ledger with `applied_event_ids == ()` (REQ-20).
   - Any `ValueError` raised by `open_escrow` or `apply_escrow_event` propagates directly to the caller without being caught or swallowed (REQ-21).

---

## 3. Error-Handling Behavior

| Failure Condition | Module | Exception Type | Message Guidance |
| --- | --- | --- | --- | --- |
| Extra undeclared field on `EscrowEvent` / `EscrowLedger` | `contracts.py` | `pydantic.ValidationError` | Standard Pydantic `extra_forbidden` error |
| Empty `event_id` (`""`) | `contracts.py` | `pydantic.ValidationError` | Standard Pydantic `string_too_short` error |
| Negative `amount_cents` or negative balance / `principal_cents <= 0` | `contracts.py` | `pydantic.ValidationError` | Standard Pydantic range constraint error |
| `bool` or `float` passed for any cent field | `contracts.py` | `pydantic.ValidationError` | `"Expected exact int, got <type>"` |
| `held + released + refunded != principal` on `EscrowLedger` | `contracts.py` | `pydantic.ValidationError` | Includes all four cent values showing mismatch |
| `open_escrow` with `principal_cents < 1`, `bool`, or `float` | `transitions.py` | `ValueError` | Describes exact positive integer requirement |
| Unseen event applied when `state == CLOSED` | `transitions.py` | `ValueError` | Includes `event_id` and `CLOSED` state |
| `FREEZE` when `state != FUNDED` or `amount_cents != 0` | `transitions.py` | `ValueError` | States required `FUNDED` state or zero-amount rule |
| `UNFREEZE` when `state != FROZEN` or `amount_cents != 0` | `transitions.py` | `ValueError` | States required `FROZEN` state or zero-amount rule |
| `RELEASE`/`REFUND` when `state != FUNDED` or `amount_cents < 1` or `amount_cents > held_cents` | `transitions.py` | `ValueError` | Includes action, current state, requested amount, and `held_cents` |
| Invalid principal or invalid event in batch | `reconciler.py` | `ValueError` | Propagated directly from `open_escrow` / `apply_escrow_event` |

---

## 4. Verification Strategy (`tests/test_escrow_fsm.py`)

The `pytest` suite will cover all 21 requirements and every acceptance scenario:
1. **Contracts (`REQ-1`–`REQ-5`):**
   - Enum string values for `EscrowState` and `ActionKind`.
   - Immutability (`ValidationError` on attribute assignment).
   - Rejection of extra fields (`extra="forbid"`), empty `event_id`, negative amounts, `bool` (`True`/`False`), and `float` (`100.0`).
   - Cent conservation check on direct `EscrowLedger` construction.
2. **Opening (`REQ-6`–`REQ-7`):**
   - Valid positive integer principal.
   - Rejection of `0`, negative integers, `bool`, and `float` with `ValueError`.
3. **Transitions & Idempotency (`REQ-8`–`REQ-18`):**
   - Partial `RELEASE`, partial `REFUND`, and exact exhaustion transitioning to `CLOSED`.
   - `FREEZE` -> `UNFREEZE` round-trip preserving balances.
   - Rejection of `RELEASE`/`REFUND`/`FREEZE` while `FROZEN`, `UNFREEZE` while `FUNDED`, non-zero amounts on `FREEZE`/`UNFREEZE`, and `0` or `> held_cents` amounts on `RELEASE`/`REFUND`.
   - Duplicate `event_id` no-op in `FUNDED`, `FROZEN`, and `CLOSED` states (returning equal/unchanged ledger without altering `applied_event_ids`).
   - Rejection of any unseen `event_id` in `CLOSED` state.
   - Prior ledger instances remain unmutated after transitions.
4. **Batch Reconciliation (`REQ-19`–`REQ-21`):**
   - Empty batch `()` returns initial `FUNDED` ledger.
   - Mixed batch with `FREEZE`, `UNFREEZE`, `RELEASE`, `REFUND`, and interleaved duplicate events ends in `CLOSED` with exact cent conservation.
   - Invalid principal or mid-batch invalid event raises `ValueError` without swallowing.
