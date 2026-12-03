# design.md
# Architecture & Design: Escrow Finite-State Machine (`escrow_fsm`)

## 1. Architectural Overview

The `escrow_fsm` package implements an immutable, deterministic, integer-cent finite-state machine (FSM) for escrow lifecycle management. Following Specification Primacy (Article I), Type Safety (Article II), Exact Integer Arithmetic (Article III), and Cohesion (Article VI), the design separates data contracts, state-transition mechanics, and batch reconciliation into three focused modules:

- `src/escrow_fsm/contracts.py`: Defines domain enums (`EscrowState`, `ActionKind`) and immutable Pydantic v2 models (`EscrowEvent`, `EscrowLedger`) with strict schema containment (`extra="forbid"`, `frozen=True`).
- `src/escrow_fsm/transitions.py`: Implements `open_escrow` and `apply_escrow_event` using a lookup-table dispatch mechanism (`_TRANSITION_HANDLERS`) and a shared settlement helper to eliminate duplicated release/refund logic.
- `src/escrow_fsm/reconciler.py`: Implements `replay_escrow_batch` to fold an ordered `tuple[EscrowEvent, ...]` over `open_escrow` and `apply_escrow_event`.
- `tests/test_escrow_fsm.py`: Verifies all EARS requirements (REQ-1 through REQ-13), invariants, and acceptance scenarios via `pytest`.

### State Transition Diagram

```text
open_escrow(principal_cents >= 1)
        |
        v
   [ FUNDED ] <---- UNFREEZE (amount == 0) ---- [ FROZEN ]
     |    |                                         ^
     |    +-------- FREEZE (amount == 0) -----------+
     |
     +-- RELEASE / REFUND (1 <= amount <= held_cents, new_held > 0) --> [ FUNDED ]
     +-- RELEASE / REFUND (amount == held_cents, new_held == 0) ------> [ CLOSED ] (Terminal)
```

Note: Duplicate `event_id` submissions short-circuit idempotently in **all** states (`FUNDED`, `FROZEN`, `CLOSED`) prior to state or amount validation.

---

## 2. Module Specifications & Public Interfaces

### 2.1 `src/escrow_fsm/contracts.py`

Defines the exact public enums and immutable Pydantic models specified in `spec.md`.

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

#### Design & Containment Guarantees
- **Immutability (`frozen=True`)**: Prevents in-place mutation of `EscrowEvent` and `EscrowLedger` instances.
- **Schema Containment (`extra="forbid"`)**: Rejects unexpected fields with `pydantic.ValidationError` (REQ-3, Article IV).
- **Field Constraints**: `event_id` requires `len >= 1`; `principal_cents` requires `> 0`; `amount_cents`, `held_cents`, `released_cents`, and `refunded_cents` require `>= 0`.
- **Integer Representation**: All monetary amounts are typed as `int` cents (Article III).

---

### 2.2 `src/escrow_fsm/transitions.py`

#### Public Signatures
```python
def open_escrow(principal_cents: int) -> EscrowLedger:
    ...

def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    ...
```

#### Algorithms

1. **`open_escrow(principal_cents: int) -> EscrowLedger`** (REQ-1, REQ-2):
   - Explicitly guard against booleans and non-integers because `isinstance(True, int)` evaluates to `True` in Python:
     ```python
     if isinstance(principal_cents, bool) or not isinstance(principal_cents, int) or principal_cents < 1:
         raise ValueError("principal_cents must be a positive integer (>= 1)")
     ```
   - Return:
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

2. **`apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger`** (REQ-4 through REQ-12):
   - **Step 1 — Idempotency Check (REQ-4)**:
     If `event.event_id in ledger.applied_event_ids`, immediately return `ledger` unchanged, regardless of `ledger.state` (`FUNDED`, `FROZEN`, or `CLOSED`).
   - **Step 2 — Terminal State Guard (REQ-5)**:
     If `ledger.state == EscrowState.CLOSED`, raise `ValueError("Cannot apply unseen event to a CLOSED escrow ledger")`.
   - **Step 3 — Lookup-Table Dispatch (Article VI)**:
     Use a module-level dispatch table keyed by `(EscrowState, ActionKind)` to avoid long `if/elif` chains:
     ```python
     TransitionHandler = Callable[[EscrowLedger, EscrowEvent], EscrowLedger]

     _TRANSITION_HANDLERS: dict[tuple[EscrowState, ActionKind], TransitionHandler] = {
         (EscrowState.FUNDED, ActionKind.FREEZE): _apply_freeze,
         (EscrowState.FROZEN, ActionKind.UNFREEZE): _apply_unfreeze,
         (EscrowState.FUNDED, ActionKind.RELEASE): _apply_release,
         (EscrowState.FUNDED, ActionKind.REFUND): _apply_refund,
     }
     ```
     Look up `handler = _TRANSITION_HANDLERS.get((ledger.state, event.action))`. If `handler is None`, raise `ValueError(f"Invalid transition: action '{event.action}' is not permitted in state '{ledger.state}'")`.

3. **Private Transition Helpers**:
   - **Status Toggle Helper `_apply_status_change(ledger: EscrowLedger, event: EscrowEvent, target_state: EscrowState) -> EscrowLedger`**:
     Shared by `_apply_freeze` (`target_state=EscrowState.FROZEN`) and `_apply_unfreeze` (`target_state=EscrowState.FUNDED`) to avoid duplicating validation:
     - Validate `event.amount_cents == 0`; otherwise raise `ValueError(f"{event.action} requires amount_cents == 0")` (REQ-7, REQ-9).
     - Return `ledger.model_copy(update={"state": target_state, "applied_event_ids": (*ledger.applied_event_ids, event.event_id)})` (REQ-6, REQ-8).
   - **Settlement Helper `_apply_settlement(ledger: EscrowLedger, event: EscrowEvent, *, credit_field: Literal["released_cents", "refunded_cents"]) -> EscrowLedger`**:
     Shared by `_apply_release` (`credit_field="released_cents"`) and `_apply_refund` (`credit_field="refunded_cents"`):
     - Validate `1 <= event.amount_cents <= ledger.held_cents`; otherwise raise `ValueError("Settlement amount_cents must satisfy 1 <= amount_cents <= held_cents")` (REQ-11).
     - Compute `new_held = ledger.held_cents - event.amount_cents` using exact integer subtraction.
     - Compute `new_credit = getattr(ledger, credit_field) + event.amount_cents` using exact integer addition.
     - Compute `new_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED` (REQ-10).
     - Return `ledger.model_copy(update={"held_cents": new_held, credit_field: new_credit, "state": new_state, "applied_event_ids": (*ledger.applied_event_ids, event.event_id)})`.
     - Conservation invariant `new_held + new_released + new_refunded == ledger.principal_cents` holds by construction (`-amount_cents` on `held_cents` and `+amount_cents` on `released_cents` or `refunded_cents`).

---

### 2.3 `src/escrow_fsm/reconciler.py`

#### Public Signature
```python
def replay_escrow_batch(
    principal_cents: int,
    events: tuple[EscrowEvent, ...],
) -> EscrowLedger:
    ...
```

#### Algorithm (REQ-13)
1. Initialize `ledger = open_escrow(principal_cents)`.
2. Sequentially fold each `event` in `events` (bounded by the finite input tuple, Article V):
   ```python
   for event in events:
       ledger = apply_escrow_event(ledger, event)
   return ledger
   ```
3. Any invalid `principal_cents` or invalid transition in `events` propagates `ValueError` immediately without silent error swallowing (Article V).

---

## 3. Error-Handling Behavior

| Condition | Exception | Requirement |
|---|---|---|
| `open_escrow` with `principal_cents < 1`, `bool`, or non-`int` | `ValueError` | REQ-2 |
| Extra/unknown JSON fields or violated field constraints on `EscrowEvent` / `EscrowLedger` | `pydantic.ValidationError` | REQ-3 |
| Duplicate `event_id` in any state (`FUNDED`, `FROZEN`, `CLOSED`) | None (returns `ledger` unchanged) | REQ-4 |
| Unseen `event_id` when `ledger.state == EscrowState.CLOSED` | `ValueError` | REQ-5 |
| `FREEZE` when `state != FUNDED` or `amount_cents != 0` | `ValueError` | REQ-7 |
| `UNFREEZE` when `state != FROZEN` or `amount_cents != 0` | `ValueError` | REQ-9 |
| `RELEASE` / `REFUND` when `state != FUNDED`, `amount_cents < 1`, or `amount_cents > held_cents` | `ValueError` | REQ-11 |

---

## 4. Verification Plan (`tests/test_escrow_fsm.py`)

Unit tests using `pytest` will cover:
1. **Initialization (REQ-1, REQ-2)**: Valid `open_escrow(10000)` state/balances; rejection of `0`, `-50`, `True`, `False`, and `10.5` (`ValueError`).
2. **Schema Containment & Immutability (REQ-3)**: Extra fields, empty `event_id`, negative `amount_cents`, `principal_cents <= 0` raise `ValidationError`; frozen model attribute assignment raises `ValidationError`.
3. **Idempotency (REQ-4)**: Re-applying an existing `event_id` in `FUNDED`, `FROZEN`, and `CLOSED` returns the exact `EscrowLedger` unchanged.
4. **Freeze / Unfreeze Lifecycle (REQ-6..REQ-9)**: Valid zero-cent freeze/unfreeze cycle; rejection of non-zero freeze/unfreeze, freeze while `FROZEN`, unfreeze while `FUNDED`, and release/refund while `FROZEN`.
5. **Partial & Full Settlement (REQ-10..REQ-12)**: Partial release keeps `FUNDED` and conserves principal; remaining refund transitions to `CLOSED`; `amount_cents == 0` or `amount_cents > held_cents` raises `ValueError`; unseen event on `CLOSED` raises `ValueError` (REQ-5).
6. **Batch Replay (REQ-13)**: `replay_escrow_batch` with freeze, unfreeze, duplicate release, and closing refund produces expected final balances, `CLOSED` state, and deduplicated `applied_event_ids`; empty `events=()` returns initial `FUNDED` ledger.