# Escrow FSM Architectural Design (`design.md`)

## 1. Overview & Architectural Principles

This document specifies the Python 3.14 architecture for the deterministic, integer-exact Escrow Finite State Machine (FSM) and batch reconciler defined in `spec.md`.

Key architectural guarantees:
- **Strict Principal Conservation (Article III):** All monetary quantities use exact integer cents (`int`). No floating-point arithmetic is used anywhere. Every state transition preserves `held_cents + released_cents + refunded_cents == principal_cents`.
- **Immutable Value Modeling (Article II & IV):** `EscrowEvent` and `EscrowLedger` are immutable Pydantic v2 `BaseModel` records with `extra="forbid"` to reject unexpected or malformed fields.
- **Table-Driven Dispatch & Shared Helpers (Article VI):** Event transitions are routed through a lookup table keyed by `ActionKind` rather than long `if/elif` chains, and `RELEASE`/`REFUND` share a single parameterized disbursement helper.
- **Explicit Fault Handling (Article V):** Domain violations raise descriptive `ValueError` exceptions; schema violations raise Pydantic `ValidationError`.

---

## 2. Module Architecture & File Layout

```
src/
  escrow_fsm/
    contracts.py      # Enums (EscrowState, ActionKind) and Pydantic models (EscrowEvent, EscrowLedger)
    transitions.py    # Pure FSM transition functions (open_escrow, apply_escrow_event) and helpers
    reconciler.py     # Deterministic batch replay (replay_escrow_batch)
tests/
  test_escrow_fsm.py  # Pytest unit tests covering REQ-1..REQ-8 and all acceptance scenarios
```

Dependency direction is strictly acyclic:
`reconciler.py` -> `transitions.py` -> `contracts.py`.

---

## 3. Public Type, Enum, and Function Definitions

### 3.1 `src/escrow_fsm/contracts.py`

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

**Contract Details:**
- `extra="forbid"` ensures any unknown or malformed fields passed during instantiation (including JSON/dict parsing) trigger a Pydantic `ValidationError` (REQ-1).
- `frozen=True` guarantees immutability so `apply_escrow_event` always returns a new `EscrowLedger` instance on mutation (or the exact existing instance on idempotent replay).
- `Field(gt=0)` and `Field(ge=0)` enforce non-negative/positive integer cent bounds at model construction time.

### 3.2 `src/escrow_fsm/transitions.py`

```python
def open_escrow(principal_cents: int) -> EscrowLedger: ...
def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger: ...
```

### 3.3 `src/escrow_fsm/reconciler.py`

```python
def replay_escrow_batch(principal_cents: int, events: tuple[EscrowEvent, ...]) -> EscrowLedger: ...
```

---

## 4. State Machine & Algorithms

### 4.1 State Transition Diagram

```mermaid
stateDiagram-v2
    [*] --> FUNDED: open_escrow(principal_cents >= 1)
    FUNDED --> FROZEN: FREEZE (amount_cents == 0)
    FROZEN --> FUNDED: UNFREEZE (amount_cents == 0)
    FUNDED --> FUNDED: RELEASE / REFUND (1 <= amount_cents < held_cents)
    FUNDED --> CLOSED: RELEASE / REFUND (amount_cents == held_cents)
    CLOSED --> CLOSED: Duplicate event_id (idempotent no-op)
```

### 4.2 `open_escrow(principal_cents: int) -> EscrowLedger`

1. Validate `principal_cents`: if `isinstance(principal_cents, bool)` or `not isinstance(principal_cents, int)` or `principal_cents < 1`, raise `ValueError("principal_cents must be an integer >= 1")` (REQ-2).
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

### 4.3 `apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger`

1. **Idempotency Check (REQ-3):**
   If `event.event_id in ledger.applied_event_ids`, immediately return `ledger` unchanged. This applies uniformly across `FUNDED`, `FROZEN`, and `CLOSED` states.
2. **Closed State Guard (REQ-4):**
   If `ledger.state == EscrowState.CLOSED`, raise `ValueError(f"Cannot apply unseen event {event.event_id!r} to a closed ledger")`.
3. **Table-Driven Action Dispatch (Article VI):**
   Look up `handler = _ACTION_HANDLERS[event.action]` where `_ACTION_HANDLERS: dict[ActionKind, Callable[[EscrowLedger, EscrowEvent], EscrowLedger]]` maps:
   - `ActionKind.FREEZE`: `_apply_freeze`
   - `ActionKind.UNFREEZE`: `_apply_unfreeze`
   - `ActionKind.RELEASE`: `_apply_release`
   - `ActionKind.REFUND`: `_apply_refund`

#### Internal Helpers in `transitions.py`

- **`_apply_state_toggle(ledger: EscrowLedger, event: EscrowEvent, *, expected_state: EscrowState, next_state: EscrowState) -> EscrowLedger`:**
  Shared helper for `FREEZE` and `UNFREEZE`:
  - Verify `ledger.state == expected_state`; otherwise raise `ValueError`.
  - Verify `event.amount_cents == 0`; otherwise raise `ValueError`.
  - Return `ledger.model_copy(update={"state": next_state, "applied_event_ids": (*ledger.applied_event_ids, event.event_id)})`.
  - `_apply_freeze` delegates with `expected_state=EscrowState.FUNDED, next_state=EscrowState.FROZEN` (REQ-5).
  - `_apply_unfreeze` delegates with `expected_state=EscrowState.FROZEN, next_state=EscrowState.FUNDED` (REQ-6).

- **`_apply_disbursement(ledger: EscrowLedger, event: EscrowEvent, *, balance_field: Literal["released_cents", "refunded_cents"]) -> EscrowLedger`:**
  Shared helper for `RELEASE` and `REFUND` (REQ-7):
  - Verify `ledger.state == EscrowState.FUNDED`; otherwise raise `ValueError`.
  - Verify `1 <= event.amount_cents <= ledger.held_cents`; otherwise raise `ValueError`.
  - Compute `new_held = ledger.held_cents - event.amount_cents`.
  - Compute `new_balance = getattr(ledger, balance_field) + event.amount_cents`.
  - Compute `new_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED`.
  - Return `ledger.model_copy(update={"held_cents": new_held, balance_field: new_balance, "state": new_state, "applied_event_ids": (*ledger.applied_event_ids, event.event_id)})`.
  - `_apply_release` delegates with `balance_field="released_cents"`.
  - `_apply_refund` delegates with `balance_field="refunded_cents"`.

### 4.4 `replay_escrow_batch(principal_cents: int, events: tuple[EscrowEvent, ...]) -> EscrowLedger`

1. Initialize `ledger = open_escrow(principal_cents)` (REQ-8).
2. Sequentially iterate over `event` in `events` (bounded by the finite tuple length):
   `ledger = apply_escrow_event(ledger, event)`
3. Return `ledger`.

---

## 5. Error-Handling Matrix

| Condition | Triggering Function / Model | Exception Raised | Requirement |
|---|---|---|---|
| `amount_cents < 0`, invalid `action`, or extra fields | `EscrowEvent(...)` | `pydantic.ValidationError` | REQ-1 |
| `principal_cents <= 0` or negative cent balance | `EscrowLedger(...)` | `pydantic.ValidationError` | REQ-1 |
| `principal_cents < 1` (or `bool`/non-`int`) | `open_escrow` | `ValueError` | REQ-2 |
| Duplicate `event_id` in any state (`FUNDED`, `FROZEN`, `CLOSED`) | `apply_escrow_event` | None (returns `ledger` unchanged) | REQ-3 |
| Unseen `event_id` when `state == CLOSED` | `apply_escrow_event` | `ValueError` | REQ-4 |
| `FREEZE` when `state != FUNDED` or `amount_cents != 0` | `apply_escrow_event` | `ValueError` | REQ-5 |
| `UNFREEZE` when `state != FROZEN` or `amount_cents != 0` | `apply_escrow_event` | `ValueError` | REQ-6 |
| `RELEASE`/`REFUND` when `state != FUNDED`, `amount_cents < 1`, or `amount_cents > held_cents` | `apply_escrow_event` | `ValueError` | REQ-7 |
| Any invalid event during batch replay | `replay_escrow_batch` | Propagates `ValueError` | REQ-8 |

---

## 6. Verification Strategy (`tests/test_escrow_fsm.py`)

Unit tests using `pytest` will verify:
1. **Contract validation (REQ-1):** `ValidationError` on negative `amount_cents`, unknown `action`, extra fields on `EscrowEvent` and `EscrowLedger`, and non-positive `principal_cents` or negative balances on `EscrowLedger`.
2. **Escrow opening (REQ-2):** Valid opening with `principal_cents >= 1`; `ValueError` for `0` and `-500`.
3. **Idempotency (REQ-3):** Replaying an existing `event_id` in `FUNDED`, `FROZEN`, and `CLOSED` returns the exact ledger unchanged.
4. **Closed rejection (REQ-4):** Unseen `event_id` on `CLOSED` raises `ValueError` for all `ActionKind` values.
5. **Freeze/Unfreeze (REQ-5, REQ-6):** Valid `FUNDED <-> FROZEN` transitions with `amount_cents == 0`; `ValueError` on wrong state or `amount_cents > 0`.
6. **Disbursements (REQ-7):** Partial `RELEASE` and `REFUND` keep `FUNDED` and conserve principal; exact exhaustion (`held_cents == 0`) transitions to `CLOSED`; `amount_cents == 0` or `amount_cents > held_cents` or disbursement while `FROZEN` raises `ValueError`.
7. **Batch reconciliation (REQ-8):** `replay_escrow_batch` with mixed `RELEASE`, `FREEZE`, `UNFREEZE`, duplicate `event_id`, and final `REFUND` produces the expected `CLOSED` ledger and `applied_event_ids` tuple, and propagates `ValueError` on invalid events.
