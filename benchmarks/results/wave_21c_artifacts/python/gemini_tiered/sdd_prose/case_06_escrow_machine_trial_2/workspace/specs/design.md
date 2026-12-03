# Design Document: Deterministic Escrow Ledger Finite State Machine (`escrow_fsm`)

## 1. Architectural Overview

`escrow_fsm` is a pure, deterministic Python 3.14 library implementing a single-principal escrow ledger as an immutable finite state machine (FSM). All monetary quantities are represented as exact integer cents (`int`), all state records are immutable Pydantic v2 models (`ConfigDict(extra="forbid", frozen=True)`), and all state transitions are dispatched via a static lookup table mapping `(EscrowState, ActionKind)` pairs to focused transition handlers.

### Design Principles
- **Immutability & Purity**: Neither `EscrowEvent` nor `EscrowLedger` is mutated in place. Every accepted transition constructs and validates a new `EscrowLedger` instance.
- **Invariant Preservation**: Conservation of funds (`held_cents + released_cents + refunded_cents == principal_cents`) and closure alignment (`(state == EscrowState.CLOSED) == (held_cents == 0)`) are enforced at the model boundary on every instantiation.
- **Idempotency First**: Duplicate `event_id` checks run prior to state-transition lookup so at-least-once retries are safe in every state, including `CLOSED`.
- **Table-Driven Dispatch**: Valid `(EscrowState, ActionKind)` transitions are registered in a dictionary lookup table (`_TRANSITION_TABLE`), avoiding `if/elif` chains and failing closed with a descriptive `ValueError` for any unregistered pair.
- **Bounded Execution**: Batch reconciliation iterates linearly over a finite `tuple[EscrowEvent, ...]` with `O(N * M)` or `O(N)` bounded steps and zero recursion or cycle risk.

### Module Dependency Graph

```text
src/escrow_fsm/
├── __init__.py       # Optional convenience re-exports of public API
├── contracts.py      # Enums & immutable Pydantic data models (no internal deps)
├── transitions.py    # FSM opening & lookup-table transition engine -> contracts
└── reconciler.py     # Deterministic batch replay -> contracts, transitions

tests/
└── test_escrow_fsm.py # pytest suite covering REQ-01..REQ-18 & edge cases
```

---

## 2. Module Specifications & Public API

### 2.1 `src/escrow_fsm/contracts.py`

Defines the domain enums and immutable Pydantic v2 models with strict validation.

#### Public Enums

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
```

#### Strict Integer Helper

Because Python treats `bool` as a subclass of `int` (`isinstance(True, int) is True`) and Pydantic's default lax mode coerces whole-number `float`s and numeric `str`s to `int`, monetary fields use a `mode="before"` validator helper to enforce exact integer types while keeping the exact public type annotations (`int`):

```python
def _require_strict_int(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"Monetary cent value must be an exact int, got {type(value).__name__}.")
    return value
```

#### `EscrowEvent`

```python
class EscrowEvent(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    event_id: str
    action: ActionKind
    amount_cents: int = Field(default=0, ge=0)

    @field_validator("event_id", mode="before")
    @classmethod
    def _validate_event_id(cls, value: Any) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ValueError("event_id must be a non-empty, non-whitespace string.")
        return value

    @field_validator("amount_cents", mode="before")
    @classmethod
    def _validate_amount_cents(cls, value: Any) -> int:
        return _require_strict_int(value)
```

**Validation Guarantees (REQ-03, REQ-04)**:
- Rejects unexpected extra fields (`extra="forbid"`).
- Rejects mutations after creation (`frozen=True`).
- Rejects empty or whitespace-only `event_id` (preserves exact non-empty string without altering characters).
- Rejects `bool`, `float`, `str`, or negative integers for `amount_cents`.
- All validation failures raise `pydantic.ValidationError` (a subclass of `ValueError`).

#### `EscrowLedger`

```python
class EscrowLedger(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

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
    def _validate_cent_fields(cls, value: Any) -> int:
        return _require_strict_int(value)

    @model_validator(mode="after")
    def _validate_invariants(self) -> "EscrowLedger":
        total_cents = self.held_cents + self.released_cents + self.refunded_cents
        if total_cents != self.principal_cents:
            raise ValueError(
                "Conservation invariant violated: "
                f"held_cents ({self.held_cents}) + released_cents ({self.released_cents}) "
                f"+ refunded_cents ({self.refunded_cents}) != principal_cents ({self.principal_cents})."
            )
        is_closed = self.state == EscrowState.CLOSED
        is_zero_held = self.held_cents == 0
        if is_closed != is_zero_held:
            raise ValueError(
                "Closure invariant violated: "
                f"state is '{self.state}' while held_cents is {self.held_cents}."
            )
        return self
```

**Validation Guarantees (REQ-05, REQ-06)**:
- Rejects unexpected extra fields (`extra="forbid"`) and mutations (`frozen=True`).
- Enforces strict exact `int` for all four cent fields.
- Enforces `principal_cents > 0`, `held_cents >= 0`, `released_cents >= 0`, `refunded_cents >= 0`.
- Enforces exact cent conservation: `held_cents + released_cents + refunded_cents == principal_cents`.
- Enforces biconditional closure invariant: `(state == EscrowState.CLOSED) == (held_cents == 0)`.

---

### 2.2 `src/escrow_fsm/transitions.py`

Implements escrow creation and table-driven FSM transitions.

#### Public Function Signatures

```python
from collections.abc import Callable
from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState

type TransitionHandler = Callable[[EscrowLedger, EscrowEvent], EscrowLedger]

def open_escrow(principal_cents: int) -> EscrowLedger: ...

def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger: ...
```

#### `open_escrow(principal_cents: int) -> EscrowLedger` (REQ-07, REQ-08)

1. Verify `not isinstance(principal_cents, bool) and isinstance(principal_cents, int)` and `principal_cents >= 1`; otherwise raise a descriptive `ValueError`.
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

#### Transition Handlers & Lookup Table (REQ-11 through REQ-15)

Four private, single-responsibility handler functions implement the valid `(EscrowState, ActionKind)` transitions:

1. **`_handle_freeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger`**:
   - Precondition: `event.amount_cents == 0`; otherwise raise `ValueError(f"FREEZE requires amount_cents == 0, got {event.amount_cents}.")`.
   - Output: New `EscrowLedger` with `state=EscrowState.FROZEN`, unchanged cent balances, and `applied_event_ids=(*ledger.applied_event_ids, event.event_id)`.

2. **`_handle_unfreeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger`**:
   - Precondition: `event.amount_cents == 0`; otherwise raise `ValueError(f"UNFREEZE requires amount_cents == 0, got {event.amount_cents}.")`.
   - Output: New `EscrowLedger` with `state=EscrowState.FUNDED`, unchanged cent balances, and `applied_event_ids=(*ledger.applied_event_ids, event.event_id)`.

3. **`_handle_release(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger`**:
   - Precondition: `1 <= event.amount_cents <= ledger.held_cents`; otherwise raise `ValueError(f"RELEASE amount_cents must be between 1 and {ledger.held_cents}, got {event.amount_cents}.")`.
   - Arithmetic (exact integer): `new_held = ledger.held_cents - event.amount_cents`, `new_released = ledger.released_cents + event.amount_cents`.
   - State transition: `new_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED`.
   - Output: New `EscrowLedger` with updated `held_cents`, `released_cents`, `state`, unchanged `principal_cents` and `refunded_cents`, and `applied_event_ids=(*ledger.applied_event_ids, event.event_id)`.

4. **`_handle_refund(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger`**:
   - Precondition: `1 <= event.amount_cents <= ledger.held_cents`; otherwise raise `ValueError(f"REFUND amount_cents must be between 1 and {ledger.held_cents}, got {event.amount_cents}.")`.
   - Arithmetic (exact integer): `new_held = ledger.held_cents - event.amount_cents`, `new_refunded = ledger.refunded_cents + event.amount_cents`.
   - State transition: `new_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED`.
   - Output: New `EscrowLedger` with updated `held_cents`, `refunded_cents`, `state`, unchanged `principal_cents` and `released_cents`, and `applied_event_ids=(*ledger.applied_event_ids, event.event_id)`.

#### Static Dispatch Table

```python
_TRANSITION_TABLE: dict[tuple[EscrowState, ActionKind], TransitionHandler] = {
    (EscrowState.FUNDED, ActionKind.FREEZE): _handle_freeze,
    (EscrowState.FROZEN, ActionKind.UNFREEZE): _handle_unfreeze,
    (EscrowState.FUNDED, ActionKind.RELEASE): _handle_release,
    (EscrowState.FUNDED, ActionKind.REFUND): _handle_refund,
}
```

#### `apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger` Algorithm

```python
def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    if event.event_id in ledger.applied_event_ids:
        return ledger

    handler = _TRANSITION_TABLE.get((ledger.state, event.action))
    if handler is None:
        raise ValueError(
            f"Cannot apply action '{event.action}' to escrow ledger in state '{ledger.state}'."
        )

    return handler(ledger, event)
```

**Key Behavioral Properties**:
- **Idempotency Precedence (REQ-09)**: Checked first, before `_TRANSITION_TABLE` lookup. Re-delivering a previously applied `event_id` in `FUNDED`, `FROZEN`, or `CLOSED` state returns `ledger` verbatim regardless of the replayed event's `action` or `amount_cents`.
- **Closed-State Protection (REQ-10)**: `EscrowState.CLOSED` has no entries in `_TRANSITION_TABLE`, so any unseen `event_id` in `CLOSED` state raises a descriptive `ValueError`.
- **No `if/elif` Chain (REQ-15)**: Dispatch is a single O(1) dictionary lookup.
- **Full Re-Validation**: Every handler instantiates `EscrowLedger(...)` directly (rather than bypassing validators), guaranteeing conservation and closure invariants hold on every transition.

---

### 2.3 `src/escrow_fsm/reconciler.py`

Provides deterministic batch replay over an ordered tuple of events.

#### Public Function Signature

```python
from escrow_fsm.contracts import EscrowEvent, EscrowLedger
from escrow_fsm.transitions import apply_escrow_event, open_escrow

def replay_escrow_batch(
    principal_cents: int,
    events: tuple[EscrowEvent, ...],
) -> EscrowLedger: ...
```

#### Algorithm (REQ-16, REQ-17, REQ-18)

```python
def replay_escrow_batch(
    principal_cents: int,
    events: tuple[EscrowEvent, ...],
) -> EscrowLedger:
    ledger = open_escrow(principal_cents)
    for event in events:
        ledger = apply_escrow_event(ledger, event)
    return ledger
```

- **Empty Batch**: When `events == ()`, the loop executes 0 iterations and returns the newly opened `FUNDED` ledger.
- **Determinism & Boundedness**: Strict left-fold over a finite tuple of length `N`; always terminates in `N` steps.
- **Error Propagation**: Any `ValueError` raised by `open_escrow` or `apply_escrow_event` propagates directly without catching or swallowing.

---

### 2.4 `src/escrow_fsm/__init__.py`

Exports the public symbols for package consumers while preserving direct submodule imports (`escrow_fsm.contracts`, `escrow_fsm.transitions`, `escrow_fsm.reconciler`):

```python
from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState
from escrow_fsm.reconciler import replay_escrow_batch
from escrow_fsm.transitions import apply_escrow_event, open_escrow

__all__ = [
    "ActionKind",
    "EscrowEvent",
    "EscrowLedger",
    "EscrowState",
    "apply_escrow_event",
    "open_escrow",
    "replay_escrow_batch",
]
```

---

## 3. State Transition Matrix

For an **unseen** `event.event_id`:

| Current `EscrowState` | `RELEASE` | `REFUND` | `FREEZE` | `UNFREEZE` |
| :--- | :--- | :--- | :--- | :--- |
| **`FUNDED`** | Valid if `1 <= amount <= held_cents`. Moves `amount` from `held` to `released`. Next state: `CLOSED` if `new_held == 0` else `FUNDED`. | Valid if `1 <= amount <= held_cents`. Moves `amount` from `held` to `refunded`. Next state: `CLOSED` if `new_held == 0` else `FUNDED`. | Valid if `amount == 0`. Balances unchanged. Next state: `FROZEN`. | **Invalid** (`ValueError`) |
| **`FROZEN`** | **Invalid** (`ValueError`) | **Invalid** (`ValueError`) | **Invalid** (`ValueError`) | Valid if `amount == 0`. Balances unchanged. Next state: `FUNDED`. |
| **`CLOSED`** | **Invalid** (`ValueError`) | **Invalid** (`ValueError`) | **Invalid** (`ValueError`) | **Invalid** (`ValueError`) |

For a **previously seen** `event.event_id` (`event.event_id in ledger.applied_event_ids`):
- **All cells**: No-op; returns `ledger` unchanged regardless of state, action, or amount.

---

## 4. Conservation & Arithmetic Invariants

Let $P = \text{principal\_cents}$, $H = \text{held\_cents}$, $R = \text{released\_cents}$, $F = \text{refunded\_cents}$, and $a = \text{amount\_cents}$, all strictly Python `int`.

1. **Base Case (`open_escrow`)**: $H_0 = P \ge 1$, $R_0 = 0$, $F_0 = 0 \implies H_0 + R_0 + F_0 = P$, state is `FUNDED`, $H_0 > 0$.
2. **Control Transitions (`FREEZE`, `UNFREEZE`)**: $a = 0$; $(H', R', F') = (H, R, F)$, so $H' + R' + F' = P$ and $H' = H > 0$.
3. **Disbursement (`RELEASE`)**: $1 \le a \le H$; $H' = H - a \ge 0$, $R' = R + a$, $F' = F \implies H' + R' + F' = (H - a) + (R + a) + F = H + R + F = P$.
4. **Disbursement (`REFUND`)**: $1 \le a \le H$; $H' = H - a \ge 0$, $R' = R$, $F' = F + a \implies H' + R' + F' = (H - a) + R + (F + a) = H + R + F = P$.
5. **Closure**: State transitions to `CLOSED` if and only if $H' = 0$. Since `CLOSED` accepts no unseen transitions, $H$ remains $0$ thereafter.

No floating-point operations exist anywhere in the codebase.

---

## 5. Error-Handling Behavior

| Failure Condition | Module | Exception Raised |
| :--- | :--- | :--- |
| Extra/unexpected fields in `EscrowEvent` or `EscrowLedger` | `contracts.py` | `ValidationError` (`ValueError`) |
| Empty or whitespace-only `event_id` | `contracts.py` | `ValidationError` (`ValueError`) |
| Negative `amount_cents`, or non-int (`float`, `bool`, `str`) cent values | `contracts.py` | `ValidationError` (`ValueError`) |
| `principal_cents <= 0` or negative `held`/`released`/`refunded` | `contracts.py` | `ValidationError` (`ValueError`) |
| `held + released + refunded != principal` | `contracts.py` | `ValidationError` (`ValueError`) |
| `state == CLOSED` with `held_cents > 0`, or `state != CLOSED` with `held_cents == 0` | `contracts.py` | `ValidationError` (`ValueError`) |
| `open_escrow` called with `principal_cents < 1`, `bool`, or `float` | `transitions.py` | `ValueError` |
| Unseen event on `CLOSED` ledger | `transitions.py` | `ValueError` |
| Disallowed `(state, action)` pair (e.g., `RELEASE`/`REFUND` while `FROZEN`, `FREEZE` while `FROZEN`, `UNFREEZE` while `FUNDED`) | `transitions.py` | `ValueError` |
| `FREEZE` or `UNFREEZE` with `amount_cents != 0` | `transitions.py` | `ValueError` |
| `RELEASE` or `REFUND` with `amount_cents == 0` or `amount_cents > ledger.held_cents` | `transitions.py` | `ValueError` |
| Invalid `principal_cents` or invalid unseen event during `replay_escrow_batch` | `reconciler.py` | Propagates `ValueError` |

---

## 6. Verification & Testing Plan (`tests/test_escrow_fsm.py`)

The `pytest` suite in `tests/test_escrow_fsm.py` will verify all requirements (REQ-01 through REQ-18) and acceptance scenarios:

1. **Contracts & Invariants**:
   - Enum string values for `EscrowState` and `ActionKind`.
   - `EscrowEvent` defaults (`amount_cents == 0`), immutability (`frozen=True`), rejection of extra fields, empty/whitespace `event_id`, negative `amount_cents`, `float` and `bool` amounts.
   - `EscrowLedger` immutability, rejection of extra fields, non-int cent fields, conservation violations, and closure-invariant violations (`CLOSED` with `held > 0`, `FUNDED`/`FROZEN` with `held == 0`).
2. **Escrow Opening**:
   - Valid positive integer principals produce `FUNDED` ledgers with `held_cents == principal_cents` and empty `applied_event_ids`.
   - Rejection of `0`, negative ints, `bool` (`True`/`False`), and `float` (`100.0`).
3. **State Transitions**:
   - Partial `RELEASE` and partial `REFUND` keep state `FUNDED` and conserve cents.
   - Final `RELEASE` or `REFUND` draining `held_cents` to `0` transitions to `CLOSED`.
   - `FREEZE` (`amount_cents=0`) transitions `FUNDED -> FROZEN`; `UNFREEZE` (`amount_cents=0`) transitions `FROZEN -> FUNDED`.
   - Non-zero amounts on `FREEZE`/`UNFREEZE` raise `ValueError`.
   - `RELEASE`/`REFUND` with `amount_cents == 0` or `amount_cents > held_cents` raise `ValueError`.
   - Disallowed state-action pairs (`RELEASE`/`REFUND` while `FROZEN`, `FREEZE` while `FROZEN`, `UNFREEZE` while `FUNDED`, any unseen event while `CLOSED`) raise `ValueError`.
   - Input `EscrowLedger` remains unchanged after `apply_escrow_event`.
4. **Idempotency**:
   - Duplicate `event_id` in `FUNDED`, `FROZEN`, and `CLOSED` states returns the ledger unchanged without error and without duplicating `event_id` in `applied_event_ids` (including when the duplicate carries a different `action` or `amount_cents`).
5. **Batch Reconciliation**:
   - Empty event tuple returns the newly opened `FUNDED` ledger.
   - Mixed sequence with `FREEZE`, `UNFREEZE`, `RELEASE`, `REFUND`, and duplicate event IDs produces the exact expected `CLOSED` ledger.
   - Invalid `principal_cents` or invalid unseen event mid-batch propagates `ValueError`.
