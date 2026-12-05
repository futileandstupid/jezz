# Design Document: Escrow Finite State Machine (`escrow_fsm`)

## 1. Architecture & Module Layout

The `escrow_fsm` package is structured into three cohesive runtime modules plus a comprehensive `pytest` suite, targeting Python 3.14 with strict type annotations, immutable Pydantic v2 data contracts, exact integer cent arithmetic, and table-driven FSM transition dispatch.

```text
src/
  escrow_fsm/
    __init__.py        # Re-exports public contracts, transition functions, and reconciler
    contracts.py       # StrEnum definitions and immutable Pydantic v2 models + invariants
    transitions.py     # Escrow initialization and lookup-table FSM event application
    reconciler.py      # Deterministic sequential batch event replay
tests/
  test_escrow_fsm.py   # Unit and scenario tests covering REQ-01 through REQ-16
```

### Module Responsibilities & Dependency Graph

```text
reconciler.py ──▶ transitions.py ──▶ contracts.py
```

- **`contracts.py`**: Single source of truth for domain enums (`EscrowState`, `ActionKind`) and immutable data records (`EscrowEvent`, `EscrowLedger`). Enforces all structural, strict-integer, cent-conservation, and state-consistency invariants at model validation time.
- **`transitions.py`**: Pure, stateless state-machine engine implementing `open_escrow` and `apply_escrow_event`. Uses an explicit `(EscrowState, ActionKind) -> TransitionHandler` lookup table to avoid `if/elif` chains.
- **`reconciler.py`**: Pure deterministic fold over an ordered `tuple[EscrowEvent, ...]` via `replay_escrow_batch`, composing `open_escrow` and `apply_escrow_event`.

---

## 2. Public Types, Enums & Data Contracts (`src/escrow_fsm/contracts.py`)

### 2.1 Enumerations

```python
from enum import StrEnum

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

### 2.2 Pydantic Models & Validation Rules

Both models configure `ConfigDict(extra="forbid", frozen=True)` so unexpected keys are rejected (Article IV, REQ-01/REQ-02) and instances are immutable after construction.

```python
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

class EscrowEvent(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    event_id: str
    action: ActionKind
    amount_cents: int = Field(default=0, ge=0, strict=True)

    @field_validator("event_id")
    @classmethod
    def _validate_event_id(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("event_id must be a non-empty, non-whitespace string")
        return value


class EscrowLedger(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    principal_cents: int = Field(gt=0, strict=True)
    held_cents: int = Field(ge=0, strict=True)
    released_cents: int = Field(ge=0, strict=True)
    refunded_cents: int = Field(ge=0, strict=True)
    state: EscrowState
    applied_event_ids: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _validate_invariants(self) -> EscrowLedger:
        total = self.held_cents + self.released_cents + self.refunded_cents
        if total != self.principal_cents:
            raise ValueError(
                f"Cent conservation violated: held ({self.held_cents}) + "
                f"released ({self.released_cents}) + refunded ({self.refunded_cents}) "
                f"= {total} != principal ({self.principal_cents})"
            )
        is_closed = self.state == EscrowState.CLOSED
        is_zero_held = self.held_cents == 0
        if is_closed != is_zero_held:
            raise ValueError(
                f"State invariant violated: state={self.state!r} is inconsistent "
                f"with held_cents={self.held_cents}"
            )
        return self
```

### 2.3 Validation Details

- **Strict integer enforcement (`strict=True`)**: In Pydantic v2, `Field(..., strict=True)` on `int` fields rejects `float` (including whole floats like `100.0`), `bool` (`True`/`False`), and numeric strings (`"100"`), raising `pydantic.ValidationError` (a subclass of `ValueError`). This guarantees exact integer arithmetic (Article III) and satisfies REQ-01 and REQ-02.
- **Non-empty `event_id`**: `_validate_event_id` rejects `""` and whitespace-only strings such as `"   "` or `"\t\n"` with `ValueError` (REQ-01).
- **Conservation & State Invariants**: `_validate_invariants` enforces:
  1. `held_cents + released_cents + refunded_cents == principal_cents`
  2. `state == EscrowState.CLOSED` if and only if `held_cents == 0` (preventing a `CLOSED` ledger with positive `held_cents` or a `FUNDED`/`FROZEN` ledger with `held_cents == 0`).

---

## 3. State Machine Engine (`src/escrow_fsm/transitions.py`)

### 3.1 Public Function Signatures

```python
def open_escrow(principal_cents: int) -> EscrowLedger: ...

def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger: ...
```

### 3.2 `open_escrow` Algorithm

1. Explicitly validate `principal_cents`:
   - Reject if `isinstance(principal_cents, bool)` or `not isinstance(principal_cents, int)` (raises descriptive `ValueError`).
   - Reject if `principal_cents < 1` (raises descriptive `ValueError`).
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

### 3.3 Lookup-Table Transition Dispatch

Per Article VI, `(EscrowState, ActionKind)` transitions are dispatched via a module-level immutable mapping rather than an `if/elif` chain:

```python
from collections.abc import Callable
from typing import Final

type TransitionHandler = Callable[[EscrowLedger, EscrowEvent], EscrowLedger]
```

#### State Transition Matrix

| Current State | Action | Preconditions | Next State | Balance Delta |
|---|---|---|---|---|
| Any (`FUNDED`, `FROZEN`, `CLOSED`) | Any (seen `event_id`) | `event.event_id in ledger.applied_event_ids` | Unchanged | Unchanged (returns `ledger`) |
| `FUNDED` | `FREEZE` | `amount_cents == 0` | `FROZEN` | None |
| `FROZEN` | `UNFREEZE` | `amount_cents == 0` | `FUNDED` | None |
| `FUNDED` | `RELEASE` | `1 <= amount_cents <= held_cents` | `CLOSED` if `new_held == 0` else `FUNDED` | `held -= amt`, `released += amt` |
| `FUNDED` | `REFUND` | `1 <= amount_cents <= held_cents` | `CLOSED` if `new_held == 0` else `FUNDED` | `held -= amt`, `refunded += amt` |
| All other `(state, action)` pairs | Any unseen `event_id` | — | **Error** | Raises `ValueError` |

#### Internal Handlers & Dispatch Table

- `_handle_freeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger`
  - Validates `event.amount_cents == 0`; otherwise raises `ValueError("FREEZE action requires amount_cents == 0, got ...")`.
  - Returns a new `EscrowLedger` with `state=EscrowState.FROZEN` and `applied_event_ids=ledger.applied_event_ids + (event.event_id,)`.
- `_handle_unfreeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger`
  - Validates `event.amount_cents == 0`; otherwise raises `ValueError("UNFREEZE action requires amount_cents == 0, got ...")`.
  - Returns a new `EscrowLedger` with `state=EscrowState.FUNDED` and `applied_event_ids=ledger.applied_event_ids + (event.event_id,)`.
- `_handle_release(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger`
  - Validates `1 <= event.amount_cents <= ledger.held_cents`; otherwise raises descriptive `ValueError`.
  - Computes `new_held = ledger.held_cents - event.amount_cents`, `new_released = ledger.released_cents + event.amount_cents`, `new_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED`.
  - Returns a new `EscrowLedger` with updated balances, `new_state`, and `event.event_id` appended to `applied_event_ids`.
- `_handle_refund(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger`
  - Validates `1 <= event.amount_cents <= ledger.held_cents`; otherwise raises descriptive `ValueError`.
  - Computes `new_held = ledger.held_cents - event.amount_cents`, `new_refunded = ledger.refunded_cents + event.amount_cents`, `new_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED`.
  - Returns a new `EscrowLedger` with updated balances, `new_state`, and `event.event_id` appended to `applied_event_ids`.

```python
_TRANSITION_TABLE: Final[dict[tuple[EscrowState, ActionKind], TransitionHandler]] = {
    (EscrowState.FUNDED, ActionKind.FREEZE): _handle_freeze,
    (EscrowState.FROZEN, ActionKind.UNFREEZE): _handle_unfreeze,
    (EscrowState.FUNDED, ActionKind.RELEASE): _handle_release,
    (EscrowState.FUNDED, ActionKind.REFUND): _handle_refund,
}
```

### 3.4 `apply_escrow_event` Algorithm

1. **Idempotency Guard (REQ-05)**: Check `if event.event_id in ledger.applied_event_ids: return ledger`. Because this runs before state-transition lookup, duplicate deliveries are safely ignored in `FUNDED`, `FROZEN`, and `CLOSED` states.
2. **Transition Lookup**: `handler = _TRANSITION_TABLE.get((ledger.state, event.action))`.
3. **Illegal Transition Rejection (REQ-06, REQ-08, REQ-10, REQ-13)**: If `handler is None`, raise `ValueError(f"Illegal transition: cannot apply action {event.action.value!r} while ledger is in state {ledger.state.value!r}")`.
4. **Execute Handler**: Return `handler(ledger, event)`.

All arithmetic is strictly integer addition/subtraction (`int`), preserving `held_cents + released_cents + refunded_cents == principal_cents` across every transition and re-verified on `EscrowLedger` construction.

---

## 4. Batch Reconciler (`src/escrow_fsm/reconciler.py`)

### 4.1 Public Function Signature

```python
def replay_escrow_batch(
    principal_cents: int,
    events: tuple[EscrowEvent, ...],
) -> EscrowLedger: ...
```

### 4.2 Algorithm

1. Initialize `ledger = open_escrow(principal_cents)` (validates `principal_cents >= 1` and exact `int`).
2. Sequentially apply each event in bounded linear time $O(N \cdot M)$ (where $N = \text{len}(events)$ and $M \le N$ for tuple membership check):
   ```python
   for event in events:
       ledger = apply_escrow_event(ledger, event)
   return ledger
   ```
3. For `events == ()`, the loop executes zero iterations and returns the initial `FUNDED` ledger (REQ-15).
4. Any `ValueError` raised by `open_escrow` or `apply_escrow_event` propagates directly without being caught or swallowed (Article V, REQ-16).

---

## 5. Error-Handling Matrix

| Condition | Trigger Site | Exception | Requirement |
|---|---|---|---|
| Empty/whitespace `event_id`, negative/float/bool `amount_cents`, extra fields | `EscrowEvent(...)` | `ValidationError` (`ValueError`) | REQ-01 |
| `principal_cents <= 0`, negative balances, float/bool balances, conservation mismatch, state/`held_cents` mismatch, extra fields | `EscrowLedger(...)` | `ValidationError` (`ValueError`) | REQ-02 |
| `principal_cents < 1`, `float`, or `bool` | `open_escrow(...)` | `ValueError` | REQ-04 |
| Any unseen `event_id` when `state == CLOSED` | `apply_escrow_event(...)` | `ValueError` | REQ-06 |
| Unseen `FREEZE` when `state != FUNDED` or `amount_cents != 0` | `apply_escrow_event(...)` | `ValueError` | REQ-08 |
| Unseen `UNFREEZE` when `state != FROZEN` or `amount_cents != 0` | `apply_escrow_event(...)` | `ValueError` | REQ-10 |
| Unseen `RELEASE`/`REFUND` when `state != FUNDED`, `amount_cents < 1`, or `amount_cents > held_cents` | `apply_escrow_event(...)` | `ValueError` | REQ-13 |
| Invalid principal or illegal event during batch replay | `replay_escrow_batch(...)` | `ValueError` (propagated) | REQ-16 |

---

## 6. Verification Strategy (`tests/test_escrow_fsm.py`)

The test suite will use `pytest` to verify all functional requirements and acceptance scenarios:

1. **Contract Validation (`REQ-01`, `REQ-02`)**:
   - Valid `EscrowEvent` and `EscrowLedger` construction, immutability (`ValidationError` on attribute mutation).
   - Rejection of empty/whitespace `event_id`, negative `amount_cents`, `float` and `bool` inputs, and unexpected extra keys.
   - Rejection of `EscrowLedger` violating `principal_cents > 0`, non-negative balances, cent conservation, or `CLOSED <-> held_cents == 0`.
2. **Escrow Opening (`REQ-03`, `REQ-04`)**:
   - Valid `open_escrow(10000)` returns `FUNDED` ledger with full `held_cents` and empty `applied_event_ids`.
   - Rejection of `0`, `-500`, `100.0`, `True`, `False`.
3. **Freeze / Unfreeze (`REQ-07`–`REQ-10`)**:
   - `FUNDED -> FROZEN -> FUNDED` with `amount_cents=0` preserves balances and records `event_id`s.
   - Rejects `FREEZE` with `amount_cents > 0`, `FREEZE` in `FROZEN`, `UNFREEZE` in `FUNDED`, `UNFREEZE` with `amount_cents > 0`.
4. **Release / Refund & Auto-Closure (`REQ-11`–`REQ-13`)**:
   - Partial `RELEASE`, partial `REFUND`, full `RELEASE` closing to `CLOSED`, full `REFUND` closing to `CLOSED`, mixed partial `RELEASE` + `REFUND` closing to `CLOSED`.
   - Rejects `amount_cents == 0`, `amount_cents > held_cents`, and `RELEASE`/`REFUND` while `FROZEN`.
5. **Idempotency & Terminal `CLOSED` State (`REQ-05`, `REQ-06`)**:
   - Re-applying an existing `event_id` returns the ledger unchanged in `FUNDED`, `FROZEN`, and `CLOSED` states.
   - Applying any unseen `event_id` (`RELEASE`, `REFUND`, `FREEZE`, `UNFREEZE`) in `CLOSED` state raises `ValueError`.
6. **Batch Reconciliation (`REQ-14`–`REQ-16`)**:
   - Replaying empty tuple `()` returns initial `FUNDED` ledger.
   - Replaying complex sequence with interleaved duplicate `event_id`s produces exact `CLOSED` ledger with deduplicated `applied_event_ids`.
   - Propagates `ValueError` when any event in the batch is illegal.
