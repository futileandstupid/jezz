# Design Document: Escrow Finite-State Machine (`escrow_fsm`)

## 1. Architecture & Module Responsibilities

The `escrow_fsm` package is structured as a three-layer, acyclic dependency graph targeting **Python 3.14**, **Pydantic v2**, and strict integer arithmetic:

```text
reconciler.py  ──▶  transitions.py  ──▶  contracts.py
                         ▲
                         │
tests/test_escrow_fsm.py ┘
```

| Module | Responsibility | External Dependencies |
| :--- | :--- | :--- |
| `src/escrow_fsm/contracts.py` | Immutable domain models, enums, and structural field validation. | `enum.StrEnum`, `pydantic` |
| `src/escrow_fsm/transitions.py` | Escrow initialization, state-machine guards, idempotency, and cent-conserving transitions. | `escrow_fsm.contracts` |
| `src/escrow_fsm/reconciler.py` | Deterministic batch replay over a finite tuple of `EscrowEvent` records. | `escrow_fsm.contracts`, `escrow_fsm.transitions` |
| `tests/test_escrow_fsm.py` | `pytest` verification suite covering all requirements and edge cases. | `pytest`, `pydantic`, `escrow_fsm` |

### Design Principles
- **Exact Integer Accounting (Article III):** All monetary quantities are `int` cents. No `float` values or floating-point operators (`/`) are used anywhere.
- **Immutability & Purity:** Both `EscrowEvent` and `EscrowLedger` are frozen Pydantic models (`frozen=True`). Transitions return new `EscrowLedger` instances via `model_copy(update=...)` without mutating inputs.
- **Table-Driven Dispatch (Article VI):** Action handling in `transitions.py` uses a lookup table (`dict[ActionKind, ...]`) and shared parameterized helpers rather than `if/elif` chains or duplicated release/refund branches.

---

## 2. Public Types & Data Contracts (`src/escrow_fsm/contracts.py`)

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

### Validation Behavior (REQ-01)
- `extra="forbid"` ensures unexpected JSON/dict keys raise `pydantic.ValidationError`.
- `frozen=True` prevents post-instantiation mutation.
- `EscrowEvent.amount_cents` enforces `ge=0` and `int` type; `EscrowLedger.principal_cents` enforces `gt=0`; `held_cents`, `released_cents`, and `refunded_cents` enforce `ge=0`.

---

## 3. Transition Engine (`src/escrow_fsm/transitions.py`)

### Public Signatures

```python
from escrow_fsm.contracts import EscrowEvent, EscrowLedger

def open_escrow(principal_cents: int) -> EscrowLedger: ...

def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger: ...
```

### `open_escrow(principal_cents: int) -> EscrowLedger` (REQ-03, REQ-04)
1. **Input Guard:** Validate `type(principal_cents) is int` (rejecting `bool`, `float`, `str`, `None`, etc. because `isinstance(True, int)` is `True` in Python) and `principal_cents >= 1`.
   - On failure, raise `ValueError(f"principal_cents must be an integer >= 1, got {principal_cents!r}")`.
2. **Ledger Construction:** Return:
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

### `apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger` (REQ-02, REQ-05 through REQ-09)

#### Execution Pipeline
1. **Idempotency Check (REQ-05):**
   - If `event.event_id in ledger.applied_event_ids`: return `ledger` immediately, unchanged, regardless of whether `ledger.state` is `FUNDED`, `FROZEN`, or `CLOSED`.
2. **Terminal State Guard (REQ-06):**
   - If `ledger.state == EscrowState.CLOSED`: raise `ValueError(f"Cannot apply unseen event {event.event_id!r} to a CLOSED escrow ledger")`.
3. **Table-Driven Action Dispatch:**
   - Look up `handler = _ACTION_HANDLERS.get(event.action)`.
   - `_ACTION_HANDLERS: dict[ActionKind, Callable[[EscrowLedger, EscrowEvent], EscrowLedger]]` maps:
     - `ActionKind.FREEZE` -> `_apply_state_toggle` (via `functools.partial` or small wrapper parameterized by `required_state=EscrowState.FUNDED`, `target_state=EscrowState.FROZEN`)
     - `ActionKind.UNFREEZE` -> `_apply_state_toggle` (`required_state=EscrowState.FROZEN`, `target_state=EscrowState.FUNDED`)
     - `ActionKind.RELEASE` -> `_apply_settlement` (`target_field="released_cents"`)
     - `ActionKind.REFUND` -> `_apply_settlement` (`target_field="refunded_cents"`)

#### Cohesive Helper Algorithms
- **`_apply_state_toggle(ledger: EscrowLedger, event: EscrowEvent, *, required_state: EscrowState, target_state: EscrowState) -> EscrowLedger` (REQ-07, REQ-08):**
  - Require `ledger.state == required_state`; otherwise raise `ValueError`.
  - Require `event.amount_cents == 0`; otherwise raise `ValueError`.
  - Return `ledger.model_copy(update={"state": target_state, "applied_event_ids": (*ledger.applied_event_ids, event.event_id)})`.

- **`_apply_settlement(ledger: EscrowLedger, event: EscrowEvent, *, target_field: Literal["released_cents", "refunded_cents"]) -> EscrowLedger` (REQ-02, REQ-09):**
  - Require `ledger.state == EscrowState.FUNDED`; otherwise raise `ValueError`.
  - Require `1 <= event.amount_cents <= ledger.held_cents`; otherwise raise `ValueError`.
  - Compute `new_held = ledger.held_cents - event.amount_cents`.
  - Compute `new_settled = getattr(ledger, target_field) + event.amount_cents`.
  - Compute `new_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED`.
  - Return `ledger.model_copy(update={"held_cents": new_held, target_field: new_settled, "state": new_state, "applied_event_ids": (*ledger.applied_event_ids, event.event_id)})`.

#### Conservation Invariant
In every valid transition:
- `_apply_state_toggle` leaves `held_cents`, `released_cents`, and `refunded_cents` unchanged.
- `_apply_settlement` subtracts `event.amount_cents` from `held_cents` and adds `event.amount_cents` to either `released_cents` or `refunded_cents`.
- Therefore `held_cents + released_cents + refunded_cents == principal_cents` holds inductively for all reachable states.

---

## 4. Batch Reconciler (`src/escrow_fsm/reconciler.py`)

### Public Signature

```python
from escrow_fsm.contracts import EscrowEvent, EscrowLedger

def replay_escrow_batch(
    principal_cents: int,
    events: tuple[EscrowEvent, ...],
) -> EscrowLedger: ...
```

### Algorithm (REQ-10)
1. Initialize `ledger = open_escrow(principal_cents)`.
2. Iterate boundedly over `for event in events:` and set `ledger = apply_escrow_event(ledger, event)`.
3. Return `ledger`. Any `ValueError` from `open_escrow` or `apply_escrow_event` propagates immediately without being swallowed (Article V).

---

## 5. Error-Handling Matrix

| Condition | Exception Type | Source |
| :--- | :--- | :--- |
| Extra fields, negative `amount_cents`, `principal_cents <= 0` on model init | `pydantic.ValidationError` | `contracts.py` |
| `open_escrow` with `bool`, non-`int`, or `principal_cents < 1` | `ValueError` | `transitions.py` |
| Unseen `event_id` when `ledger.state == CLOSED` | `ValueError` | `transitions.py` |
| `FREEZE` when `state != FUNDED` or `amount_cents != 0` | `ValueError` | `transitions.py` |
| `UNFREEZE` when `state != FROZEN` or `amount_cents != 0` | `ValueError` | `transitions.py` |
| `RELEASE` / `REFUND` when `state != FUNDED` | `ValueError` | `transitions.py` |
| `RELEASE` / `REFUND` when `amount_cents < 1` or `amount_cents > held_cents` | `ValueError` | `transitions.py` |
| Duplicate `event_id` in `applied_event_ids` (any state) | *None* (returns `ledger` unchanged) | `transitions.py` |

---

## 6. Verification Plan (`tests/test_escrow_fsm.py`)

`pytest` unit tests will cover:
1. **Contracts (`REQ-01`):** Extra field rejection, negative `amount_cents`, non-positive `principal_cents`, model immutability.
2. **Initialization (`REQ-03`, `REQ-04`):** Valid `open_escrow(10_000)` and rejection of `0`, `-500`, `True`, `10.5`.
3. **Partial & Full Settlement (`REQ-02`, `REQ-09`):** Sequential `RELEASE` + `REFUND` + final `RELEASE` closing at `held_cents == 0`, verifying `held_cents + released_cents + refunded_cents == principal_cents` at every step.
4. **Freeze / Unfreeze (`REQ-07`, `REQ-08`):** `FUNDED -> FROZEN -> FUNDED`, plus rejections for non-zero `amount_cents`, double `FREEZE`, `UNFREEZE` while `FUNDED`, and `RELEASE`/`REFUND` while `FROZEN`.
5. **Boundary Amounts (`REQ-09`):** Rejection of `amount_cents=0` and `amount_cents=held_cents + 1`.
6. **Idempotency & Closed Protection (`REQ-05`, `REQ-06`):** Duplicate `event_id` in `FUNDED`, `FROZEN`, and `CLOSED` returns identical `ledger`; unseen `event_id` in `CLOSED` raises `ValueError`.
7. **Batch Replay (`REQ-10`):** End-to-end `replay_escrow_batch` with duplicate events and full settlement, plus failure propagation on invalid sequence.
