# Design Document: Escrow Finite State Machine (`escrow_fsm`)

## 1. Architecture Overview

The `escrow_fsm` package implements a pure, immutable, integer-exact finite state machine (FSM) and deterministic batch reconciler for financial escrow ledgers in Python 3.14.

### Design Principles
- **Immutability & Pure Transitions**: `EscrowEvent` and `EscrowLedger` are frozen Pydantic v2 models (`frozen=True`, `extra="forbid"`). Every state transition returns a new `EscrowLedger` instance without mutating inputs.
- **Exact Integer Conservation**: All monetary fields are strictly `int` (rejecting `float` and `bool`). `EscrowLedger` enforces `held_cents + released_cents + refunded_cents == principal_cents` at model construction time.
- **Table-Driven Dispatch**: `transitions.py` dispatches actions via a static mapping `dict[ActionKind, TransitionHandler]` rather than a multi-branch `if/elif` chain.
- **Idempotency First**: Duplicate `event_id` detection runs before state-specific guards so already-applied events are safely ignored even in `EscrowState.CLOSED`.
- **Bounded, Fail-Fast Execution**: Batch replay iterates linearly over a finite `tuple[EscrowEvent, ...]` and propagates `ValueError` immediately without swallowing exceptions.

### Package Layout & Dependencies

```text
src/
  escrow_fsm/
    __init__.py       # Public package exports
    contracts.py      # Enums (EscrowState, ActionKind) & Pydantic models (EscrowEvent, EscrowLedger)
    transitions.py    # open_escrow, apply_escrow_event, and ActionKind dispatch table
    reconciler.py     # replay_escrow_batch
tests/
  test_escrow_fsm.py  # pytest unit test suite
```

### Module Dependency Graph

```mermaid
flowchart LR
    reconciler["escrow_fsm.reconciler"] --> transitions["escrow_fsm.transitions"]
    reconciler --> contracts["escrow_fsm.contracts"]
    transitions --> contracts
    tests["tests/test_escrow_fsm.py"] --> contracts
    tests --> transitions
    tests --> reconciler
```

### FSM State Diagram

```mermaid
stateDiagram-v2
    [*] --> FUNDED : open_escrow(principal_cents >= 1)
    FUNDED --> FROZEN : FREEZE (amount == 0)
    FROZEN --> FUNDED : UNFREEZE (amount == 0)
    FUNDED --> FUNDED : RELEASE / REFUND (1 <= amount < held_cents)
    FUNDED --> CLOSED : RELEASE / REFUND (amount == held_cents)
    FUNDED --> FUNDED : Duplicate event_id (no-op)
    FROZEN --> FROZEN : Duplicate event_id (no-op)
    CLOSED --> CLOSED : Duplicate event_id (no-op)
```

---

## 2. Module Specifications & Public Definitions

### 2.1 `src/escrow_fsm/contracts.py`

Defines the domain enums and validated immutable data contracts (REQ-01 through REQ-05).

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


def _validate_exact_int(value: Any) -> int:
    """Reject booleans, floats, and non-integers to preserve exact integer cent arithmetic."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"Monetary cent value must be an exact int, got {type(value).__name__}.")
    return value


class EscrowEvent(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    event_id: str
    action: ActionKind
    amount_cents: int = Field(default=0, ge=0)

    @field_validator("amount_cents", mode="before")
    @classmethod
    def _check_amount_exact_int(cls, value: Any) -> int:
        return _validate_exact_int(value)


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
    def _check_cent_fields_exact_int(cls, value: Any) -> int:
        return _validate_exact_int(value)

    @model_validator(mode="after")
    def _validate_conservation(self) -> "EscrowLedger":
        total_cents = self.held_cents + self.released_cents + self.refunded_cents
        if total_cents != self.principal_cents:
            raise ValueError(
                "Conservation invariant violated: "
                f"held_cents ({self.held_cents}) + released_cents ({self.released_cents}) + "
                f"refunded_cents ({self.refunded_cents}) = {total_cents} "
                f"!= principal_cents ({self.principal_cents})."
            )
        return self
```

**Design Notes:**
- Using `mode="before"` with `_validate_exact_int` guarantees that `float` (e.g., `100.0`, `10.5`), `bool` (`True`/`False`), and numeric strings (`"100"`) are rejected with `ValidationError` (a `ValueError` subclass), while preserving exact `int` annotations.
- `extra="forbid"` ensures unexpected keys in dict/JSON payloads are rejected immediately.
- `frozen=True` prevents accidental in-place mutation of events or ledgers.

---

### 2.2 `src/escrow_fsm/transitions.py`

Implements escrow creation and single-event FSM transitions using a lookup table keyed by `ActionKind` (REQ-06 through REQ-14).

```python
from collections.abc import Callable

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState

type _TransitionHandler = Callable[[EscrowLedger, EscrowEvent], EscrowLedger]


def open_escrow(principal_cents: int) -> EscrowLedger: ...

def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger: ...
```

#### Internal Helper & Dispatch Table Architecture

1. **`open_escrow(principal_cents: int) -> EscrowLedger`**:
   - Validates `not isinstance(principal_cents, bool) and isinstance(principal_cents, int) and principal_cents >= 1`; otherwise raises `ValueError` with a descriptive message.
   - Returns:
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

2. **`_handle_freeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger`**:
   - Guard: `ledger.state == EscrowState.FUNDED` (else raise `ValueError`).
   - Guard: `event.amount_cents == 0` (else raise `ValueError`).
   - Returns a new `EscrowLedger` via `ledger.model_copy(update={"state": EscrowState.FROZEN, "applied_event_ids": (*ledger.applied_event_ids, event.event_id)})` (or full constructor call so all validators run).
   - Using `EscrowLedger(...)` directly guarantees the conservation validator runs on every transition output.

3. **`_handle_unfreeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger`**:
   - Guard: `ledger.state == EscrowState.FROZEN` (else raise `ValueError`).
   - Guard: `event.amount_cents == 0` (else raise `ValueError`).
   - Returns a new `EscrowLedger` with `state=EscrowState.FUNDED`, unchanged balances, and `applied_event_ids=(*ledger.applied_event_ids, event.event_id)`.

4. **`_apply_disbursement(ledger: EscrowLedger, event: EscrowEvent, *, target: str) -> EscrowLedger`** (or dedicated `_handle_release` and `_handle_refund` sharing a small guard helper `_validate_disbursement(ledger, event)`):
   - Guard: `ledger.state == EscrowState.FUNDED` (else raise `ValueError`).
   - Guard: `1 <= event.amount_cents <= ledger.held_cents` (else raise `ValueError`).
   - Computes `new_held = ledger.held_cents - event.amount_cents`.
   - Computes `new_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED`.
   - `_handle_release`: sets `released_cents = ledger.released_cents + event.amount_cents`, `refunded_cents = ledger.refunded_cents`.
   - `_handle_refund`: sets `released_cents = ledger.released_cents`, `refunded_cents = ledger.refunded_cents + event.amount_cents`.
   - Appends `event.event_id` to `applied_event_ids` and returns the new `EscrowLedger`.

5. **Dispatch Table (`_ACTION_HANDLERS`)**:
   ```python
   _ACTION_HANDLERS: dict[ActionKind, _TransitionHandler] = {
       ActionKind.FREEZE: _handle_freeze,
       ActionKind.UNFREEZE: _handle_unfreeze,
       ActionKind.RELEASE: _handle_release,
       ActionKind.REFUND: _handle_refund,
   }
   ```

6. **`apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger`**:
   - Step 1 (Idempotency check — REQ-08): If `event.event_id in ledger.applied_event_ids`, immediately return `ledger` unchanged.
   - Step 2 (Closed-state guard — REQ-09): If `ledger.state == EscrowState.CLOSED`, raise `ValueError(f"Cannot apply unseen event '{event.event_id}' ({event.action}) to a CLOSED escrow ledger.")`.
   - Step 3 (Table lookup — REQ-14): Look up `handler = _ACTION_HANDLERS.get(event.action)`. If `handler is None`, raise `ValueError(f"Unsupported escrow action: {event.action!r}.")`.
   - Step 4: Return `handler(ledger, event)`.

--- 

### 2.3 `src/escrow_fsm/reconciler.py`

Implements deterministic batch replay from an initial principal and a tuple of events (REQ-15 through REQ-17).

```python
from escrow_fsm.contracts import EscrowEvent, EscrowLedger
from escrow_fsm.transitions import apply_escrow_event, open_escrow


def replay_escrow_batch(
    principal_cents: int,
    events: tuple[EscrowEvent, ...],
) -> EscrowLedger:
    ledger = open_escrow(principal_cents)
    for event in events:
        ledger = apply_escrow_event(ledger, event)
    return ledger
```

**Algorithmic Properties:**
- **Determinism**: Strictly sequential fold over `events` starting from `open_escrow(principal_cents)`.
- **Empty Batch Handling**: When `events == ()`, the loop executes zero iterations and returns the newly opened `FUNDED` ledger (REQ-16).
- **Fail-Fast Error Propagation**: Any `ValueError` raised by `open_escrow` or `apply_escrow_event` propagates directly to the caller without being caught or muted (REQ-17).
- **Bounded Execution**: For `n = len(events)`, executes at most `n` transition steps. Complexity is $O(n^2)$ worst-case due to tuple copy and membership scan on `applied_event_ids` (which preserves exact ordered `tuple[str, ...]` immutability with minimal overhead for typical escrow lifecycles).

---

### 2.4 `src/escrow_fsm/__init__.py`

Re-exports the public API for convenient package-level imports:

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

## 3. Complete State Transition Matrix

| Current State | Event Seen? | Action | Amount Guard | Resulting State | Balance Delta | Error |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| Any (`FUNDED`/`FROZEN`/`CLOSED`) | **Yes** (`event_id` in `applied_event_ids`) | Any | Any | Unchanged | None | None (idempotent no-op) |
| `CLOSED` | No | Any | Any | — | — | `ValueError` |
| `FUNDED` | No | `FREEZE` | `amount_cents == 0` | `FROZEN` | None | None |
| `FUNDED` | No | `FREEZE` | `amount_cents != 0` | — | — | `ValueError` |
| `FUNDED` | No | `UNFREEZE` | Any | — | — | `ValueError` |
| `FUNDED` | No | `RELEASE` | `1 <= amount_cents < held_cents` | `FUNDED` | `held -= amt`, `released += amt` | None |
| `FUNDED` | No | `RELEASE` | `amount_cents == held_cents` | `CLOSED` | `held = 0`, `released += amt` | None |
| `FUNDED` | No | `RELEASE` | `amount_cents == 0` or `> held_cents` | — | — | `ValueError` |
| `FUNDED` | No | `REFUND` | `1 <= amount_cents < held_cents` | `FUNDED` | `held -= amt`, `refunded += amt` | None |
| `FUNDED` | No | `REFUND` | `amount_cents == held_cents` | `CLOSED` | `held = 0`, `refunded += amt` | None |
| `FUNDED` | No | `REFUND` | `amount_cents == 0` or `> held_cents` | — | — | `ValueError` |
| `FROZEN` | No | `UNFREEZE` | `amount_cents == 0` | `FUNDED` | None | None |
| `FROZEN` | No | `UNFREEZE` | `amount_cents != 0` | — | — | `ValueError` |
| `FROZEN` | No | `FREEZE` / `RELEASE` / `REFUND` | Any | — | — | `ValueError` |

---

## 4. Error-Handling Specification

All invalid inputs and illegal transitions fail fast with descriptive `ValueError` (or Pydantic `ValidationError`, which inherits from `ValueError`).

| Failure Condition | Requirement | Exception Raised | Diagnostic Context Included |
| :--- | :--- | :--- | :--- |
| `open_escrow(principal_cents)` with `principal_cents < 1`, `bool`, or `float` | REQ-07 | `ValueError` | Received value/type and minimum requirement (`>= 1`) |
| Negative `amount_cents` on `EscrowEvent` | REQ-03 | `ValidationError` (`ValueError`) | Field `amount_cents` constraint `ge=0` |
| Unexpected extra JSON/dict field on `EscrowEvent` or `EscrowLedger` | REQ-03, REQ-04 | `ValidationError` (`ValueError`) | Extra field name rejected by `extra="forbid"` |
| Non-int (`float`, `bool`, `str`) monetary field on models | REQ-05 | `ValidationError` (`ValueError`) | Field name and offending Python type |
| `held + released + refunded != principal` on `EscrowLedger` | REQ-05 | `ValidationError` (`ValueError`) | Actual sum vs. `principal_cents` |
| Unseen event on `CLOSED` ledger | REQ-09 | `ValueError` | `event_id`, `action`, and `CLOSED` state |
| `FREEZE` while not `FUNDED` or with `amount_cents != 0` | REQ-10 | `ValueError` | Current state or invalid non-zero `amount_cents` |
| `UNFREEZE` while not `FROZEN` or with `amount_cents != 0` | REQ-11 | `ValueError` | Current state or invalid non-zero `amount_cents` |
| `RELEASE` / `REFUND` while not `FUNDED` | REQ-12, REQ-13 | `ValueError` | Current state and action kind |
| `RELEASE` / `REFUND` with `amount_cents == 0` or `amount_cents > held_cents` | REQ-12, REQ-13 | `ValueError` | Requested `amount_cents` vs. available `held_cents` |
| Invalid event encountered mid-batch in `replay_escrow_batch` | REQ-17 | `ValueError` | Propagated directly from `apply_escrow_event` |

---

## 5. Verification & Testing Strategy (`tests/test_escrow_fsm.py`)

The unit test suite uses `pytest` and covers every requirement and acceptance scenario:

1. **Contracts & Schema Validation (`REQ-01`–`REQ-05`)**:
   - Verify `EscrowState` and `ActionKind` `StrEnum` string values.
   - Verify `EscrowEvent` defaults (`amount_cents == 0`), immutability (`frozen=True`), negative amount rejection, extra field rejection, and `float`/`bool` rejection.
   - Verify `EscrowLedger` immutability, extra field rejection, non-positive `principal_cents` rejection, `float`/`bool` rejection, and conservation invariant violation rejection.
2. **Escrow Opening (`REQ-06`–`REQ-07`)**:
   - Valid positive principal (`10000`, `1`) produces `FUNDED` ledger with full `held_cents` and empty `applied_event_ids`.
   - Invalid principals (`0`, `-500`, `True`, `False`, `100.0`) raise `ValueError`.
3. **Disbursement Transitions (`REQ-12`–`REQ-14`)**:
   - Partial `RELEASE` and partial `REFUND` update respective balances, keep `FUNDED`, append `event_id`, and do not mutate input ledger.
   - Exact-balance `RELEASE` and exact-balance `REFUND` set `held_cents=0` and transition to `CLOSED`.
   - Out-of-range amounts (`0`, `held_cents + 1`) raise `ValueError`.
4. **Freeze / Unfreeze Transitions (`REQ-10`–`REQ-11`)**:
   - `FUNDED -> FROZEN` via `FREEZE(0)` and `FROZEN -> FUNDED` via `UNFREEZE(0)` preserve balances.
   - Non-zero `FREEZE` / `UNFREEZE`, `UNFREEZE` while `FUNDED`, and `FREEZE`/`RELEASE`/`REFUND` while `FROZEN` raise `ValueError`.
5. **Idempotency & Closed State (`REQ-08`–`REQ-09`)**:
   - Re-applying a seen `event_id` in `FUNDED`, `FROZEN`, and `CLOSED` returns the ledger unchanged without error.
   - Applying any unseen `event_id` in `CLOSED` raises `ValueError`.
6. **Batch Reconciliation (`REQ-15`–`REQ-17`)**:
   - Empty event tuple `()` returns newly opened `FUNDED` ledger.
   - Multi-step batch with duplicates, freeze/unfreeze, release, and refund converges deterministically to `CLOSED` with exact conservation.
   - Invalid event mid-batch propagates `ValueError`.
