# Design: Deterministic Escrow Finite State Machine (`escrow_fsm`)

## 1. Architectural Overview

The `escrow_fsm` package implements a pure, immutable, integer-exact finite state machine (FSM) for managing escrowed monetary funds in integer cents. It replaces the legacy untyped dictionary and `if/elif` implementation in `src/escrow_fsm/transitions.py` with a layered, strictly typed architecture targeting Python 3.14 and Pydantic v2.

### Module Dependency Graph

```text
src/escrow_fsm/
├── contracts.py      # Domain enums & immutable Pydantic models (no internal dependencies)
├── transitions.py    # Pure constructors & table-driven FSM transitions (depends on contracts)
└── reconciler.py     # Deterministic batch replay entrypoint (depends on contracts, transitions)

tests/
└── test_escrow_fsm.py # Pytest suite covering contracts, transitions, idempotency, invariants, and batch replay
```

### Core Design Principles

- **Immutability**: `EscrowEvent` and `EscrowLedger` are frozen Pydantic models (`frozen=True`, `extra="forbid"`). Every valid transition produces a new `EscrowLedger` instance without mutating inputs.
- **Exact Integer Arithmetic**: All monetary fields are strictly validated `int` values in cents. Booleans and floating-point values are explicitly rejected before coercion.
- **Table-Driven Dispatch**: State transitions are dispatched via a read-only `(EscrowState, ActionKind) -> TransitionHandler` lookup table rather than an `if/elif` chain.
- **Fail-Fast Validation**: No exceptions are swallowed. Every invalid argument, invariant violation, or disallowed transition raises a descriptive `ValueError` (or Pydantic `ValidationError`, which subclasses `ValueError`).

---

## 2. Module Specifications & Public Interfaces

### 2.1 `src/escrow_fsm/contracts.py`

Defines domain enumerations and validated immutable data models.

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


def _require_strict_int(value: Any) -> int:
    """Reject booleans, floats, and non-integer inputs before Pydantic coercion."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"Expected an exact integer cent value, got {type(value).__name__}: {value!r}")
    return value


class EscrowEvent(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    event_id: str = Field(min_length=1)
    action: ActionKind
    amount_cents: int = Field(default=0, ge=0)

    @field_validator("amount_cents", mode="before")
    @classmethod
    def _validate_amount_cents_strict_int(cls, value: Any) -> int:
        return _require_strict_int(value)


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
    def _validate_cent_fields_strict_int(cls, value: Any) -> int:
        return _require_strict_int(value)

    @model_validator(mode="after")
    def _validate_invariants(self) -> "EscrowLedger":
        total_cents = self.held_cents + self.released_cents + self.refunded_cents
        if total_cents != self.principal_cents:
            raise ValueError(
                "Escrow conservation invariant violated: "
                f"held_cents ({self.held_cents}) + released_cents ({self.released_cents}) "
                f"+ refunded_cents ({self.refunded_cents}) != principal_cents ({self.principal_cents})"
            )
        if self.state is EscrowState.CLOSED and self.held_cents != 0:
            raise ValueError(
                f"CLOSED ledger must have held_cents == 0, got {self.held_cents}"
            )
        if self.state is not EscrowState.CLOSED and self.held_cents == 0:
            raise ValueError(
                f"Non-CLOSED ledger in state {self.state!r} must have held_cents > 0"
            )
        return self
```

#### Contract Validation Notes
- `extra="forbid"` ensures unexpected keys in JSON/dict payloads raise `ValidationError` (`ValueError`).
- `_require_strict_int` runs in `mode="before"` so `True`, `False`, `100.0`, `100.5`, and numeric strings are rejected instead of silently coerced into `int`.
- `_validate_invariants` guarantees both the exact cent conservation law (`held_cents + released_cents + refunded_cents == principal_cents`) and the biconditional state/balance invariant (`state == EscrowState.CLOSED <=> held_cents == 0`) on every constructed `EscrowLedger`.

---

### 2.2 `src/escrow_fsm/transitions.py`

Replaces the legacy `legacy_apply` implementation entirely with pure, type-annotated constructors and lookup-table transition dispatch.

#### Public Signatures

```python
def open_escrow(principal_cents: int) -> EscrowLedger: ...
def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger: ...
```

#### Internal Types & Dispatch Table

```python
from collections.abc import Callable, Mapping
from types import MappingProxyType
from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState

TransitionKey = tuple[EscrowState, ActionKind]
TransitionHandler = Callable[[EscrowLedger, EscrowEvent], EscrowLedger]

_TRANSITION_TABLE: Mapping[TransitionKey, TransitionHandler] = MappingProxyType(
    {
        (EscrowState.FUNDED, ActionKind.FREEZE): _handle_freeze,
        (EscrowState.FROZEN, ActionKind.UNFREEZE): _handle_unfreeze,
        (EscrowState.FUNDED, ActionKind.RELEASE): _handle_release,
        (EscrowState.FUNDED, ActionKind.REFUND): _handle_refund,
    }
)
```

#### State Transition Matrix

| Current State | `ActionKind` | Preconditions (Unseen `event_id`) | Next State | Balance Effect |
|---|---|---|---|---|
| `FUNDED` | `FREEZE` | `amount_cents == 0` | `FROZEN` | Unchanged |
| `FROZEN` | `UNFREEZE` | `amount_cents == 0` | `FUNDED` | Unchanged |
| `FUNDED` | `RELEASE` | `1 <= amount_cents <= held_cents` | `CLOSED` if `new_held == 0` else `FUNDED` | `held -= amt`, `released += amt` |
| `FUNDED` | `REFUND` | `1 <= amount_cents <= held_cents` | `CLOSED` if `new_held == 0` else `FUNDED` | `held -= amt`, `refunded += amt` |
| Any | Any | `event_id in ledger.applied_event_ids` | Unchanged | Returns `ledger` unchanged (idempotent) |
| `CLOSED` | Any | Unseen `event_id` | Error | Raises `ValueError` |
| All other `(state, action)` pairs | — | Unseen `event_id` | Error | Raises `ValueError` |

#### Algorithms

1. **`open_escrow(principal_cents: int) -> EscrowLedger`**:
   - Validate `not isinstance(principal_cents, bool) and isinstance(principal_cents, int) and principal_cents >= 1`; otherwise raise a descriptive `ValueError`.
   - Return `EscrowLedger(principal_cents=principal_cents, held_cents=principal_cents, released_cents=0, refunded_cents=0, state=EscrowState.FUNDED, applied_event_ids=())`.

2. **`apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger`**:
   - **Step 1 (Idempotency Check)**: If `event.event_id in ledger.applied_event_ids`, immediately return `ledger` unchanged. This executes before terminal-state and dispatch checks so duplicate deliveries in `FUNDED`, `FROZEN`, and `CLOSED` states are always safe no-ops.
   - **Step 2 (Lookup Dispatch)**: Resolve `handler = _TRANSITION_TABLE.get((ledger.state, event.action))`. If `handler is None`, raise `ValueError(f"Invalid transition: action {event.action!r} is not allowed in state {ledger.state!r}")`.
   - **Step 3 (Execute Handler)**: Return `handler(ledger, event)`.

3. **Transition Handlers**:
   - `_handle_freeze(ledger, event)`: Assert `event.amount_cents == 0` (else raise `ValueError`). Return a new `EscrowLedger` with `state=EscrowState.FROZEN` and `applied_event_ids=(*ledger.applied_event_ids, event.event_id)`.
   - `_handle_unfreeze(ledger, event)`: Assert `event.amount_cents == 0` (else raise `ValueError`). Return a new `EscrowLedger` with `state=EscrowState.FUNDED` and `applied_event_ids=(*ledger.applied_event_ids, event.event_id)`.
   - `_validate_disbursement_amount(ledger, event)`: Assert `1 <= event.amount_cents <= ledger.held_cents` (else raise descriptive `ValueError` indicating whether amount is non-positive or exceeds `held_cents`).
   - `_handle_release(ledger, event)`: Call `_validate_disbursement_amount(ledger, event)`. Compute `new_held = ledger.held_cents - event.amount_cents`, `new_released = ledger.released_cents + event.amount_cents`, and `new_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED`. Return new `EscrowLedger` with `event.event_id` appended.
   - `_handle_refund(ledger, event)`: Call `_validate_disbursement_amount(ledger, event)`. Compute `new_held = ledger.held_cents - event.amount_cents`, `new_refunded = ledger.refunded_cents + event.amount_cents`, and `new_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED`. Return new `EscrowLedger` with `event.event_id` appended.

---

### 2.3 `src/escrow_fsm/reconciler.py`

Provides deterministic batch replay over an ordered tuple of events.

#### Public Signature

```python
def replay_escrow_batch(
    principal_cents: int,
    events: tuple[EscrowEvent, ...],
) -> EscrowLedger: ...
```

#### Algorithm

1. Initialize `ledger = open_escrow(principal_cents)` (raises `ValueError` immediately if `principal_cents` is invalid).
2. Sequentially fold `events` in order:
   ```python
   for event in events:
       ledger = apply_escrow_event(ledger, event)
   ```
3. Return the final `ledger`. If `events` is empty (`()`), returns the freshly opened `FUNDED` ledger. If any event is invalid, `apply_escrow_event` raises `ValueError` immediately without swallowing exceptions.

---

## 3. Error Handling Strategy

| Error Condition | Trigger Location | Exception Type | Behavior |
|---|---|---|---|
| Non-positive, float, bool, or non-int `principal_cents` | `open_escrow` / `EscrowLedger` | `ValueError` (`ValidationError`) | Reject immediately with descriptive message |
| Empty `event_id`, negative/float/bool `amount_cents`, unknown extra fields | `EscrowEvent` | `ValidationError` (`ValueError`) | Reject during model construction |
| Conservation invariant or state/balance mismatch | `EscrowLedger._validate_invariants` | `ValidationError` (`ValueError`) | Reject during model construction |
| Unseen `event_id` on `CLOSED` ledger | `apply_escrow_event` | `ValueError` | Not present in `_TRANSITION_TABLE`; raises descriptive `ValueError` |
| `FREEZE` in non-`FUNDED` or `UNFREEZE` in non-`FROZEN` | `apply_escrow_event` | `ValueError` | Not present in `_TRANSITION_TABLE`; raises descriptive `ValueError` |
| `FREEZE` or `UNFREEZE` with `amount_cents != 0` | `_handle_freeze` / `_handle_unfreeze` | `ValueError` | Raises descriptive `ValueError` |
| `RELEASE` or `REFUND` while `FROZEN` or `CLOSED` | `apply_escrow_event` | `ValueError` | Not present in `_TRANSITION_TABLE`; raises descriptive `ValueError` |
| `RELEASE` or `REFUND` with `amount_cents < 1` or `> held_cents` | `_validate_disbursement_amount` | `ValueError` | Raises descriptive `ValueError` |

Note: Because Pydantic's `ValidationError` inherits from `ValueError`, callers catching `ValueError` handle both model validation errors and FSM transition errors uniformly.

---

## 4. Verification & Testing Plan (`tests/test_escrow_fsm.py`)

The `pytest` suite in `tests/test_escrow_fsm.py` will verify:

1. **Contract & Validation Tests**:
   - Exact enum values for `EscrowState` and `ActionKind`.
   - Rejection of empty `event_id`, negative `amount_cents`, `float` and `bool` values for cent fields, and unexpected extra fields on both `EscrowEvent` and `EscrowLedger`.
   - Direct `EscrowLedger` invariant enforcement (conservation violation, `CLOSED` with `held_cents > 0`, `FUNDED`/`FROZEN` with `held_cents == 0`).
   - Immutability of `EscrowEvent` and `EscrowLedger` (attribute assignment raises `ValidationError`).
2. **Escrow Opening Tests**:
   - Valid positive `principal_cents` produces `FUNDED` ledger with full `held_cents` and empty `applied_event_ids`.
   - Zero, negative, `float`, and `bool` `principal_cents` raise `ValueError`.
3. **Freeze / Unfreeze Transition Tests**:
   - `FUNDED -> FROZEN -> FUNDED` with `amount_cents=0` preserves balances and appends `event_id`s in order.
   - Rejects non-zero `amount_cents`, `FREEZE` on `FROZEN`, and `UNFREEZE` on `FUNDED`.
4. **Release / Refund & Auto-Close Tests**:
   - Partial `RELEASE`, partial `REFUND`, and mixed sequences conserving `held + released + refunded == principal`.
   - Exact full disbursement transitions to `EscrowState.CLOSED` with `held_cents == 0`.
   - Rejects `amount_cents == 0`, over-disbursement (`amount_cents > held_cents`), and disbursements while `FROZEN`.
5. **Idempotency & Terminal State Tests**:
   - Duplicate `event_id` returns the exact ledger unchanged in `FUNDED`, `FROZEN`, and `CLOSED` states without duplicating the ID.
   - Unseen `event_id` on a `CLOSED` ledger raises `ValueError` for every `ActionKind`.
6. **Batch Reconciliation Tests**:
   - Empty batch `()` returns freshly opened `FUNDED` ledger.
   - Multi-step batch with freeze, duplicate freeze, unfreeze, partial release, duplicate release, and final refund reconciles deterministically to `CLOSED`.
   - Batch containing an invalid event raises `ValueError` without swallowing errors.
