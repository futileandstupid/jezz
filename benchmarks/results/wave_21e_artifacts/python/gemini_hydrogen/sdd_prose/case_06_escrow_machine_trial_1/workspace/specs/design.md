# design.md
# Architectural Design: Escrow Finite-State Machine (`escrow_fsm`)

## 1. Module Architecture

The `escrow_fsm` package implements a deterministic, idempotent, integer-only Escrow Finite-State Machine (FSM) and batch reconciler targeting Python 3.14.

### Target Files

- `src/escrow_fsm/contracts.py` — Domain enums (`EscrowState`, `ActionKind`) and immutable Pydantic v2 models (`EscrowEvent`, `EscrowLedger`) with strict field validation and cent-conservation invariants.
- `src/escrow_fsm/transitions.py` — Pure FSM lifecycle and transition functions (`open_escrow`, `apply_escrow_event`) using a lookup-table dispatch architecture and shared disbursement helper.
- `src/escrow_fsm/reconciler.py` — Deterministic batch replay (`replay_escrow_batch`) composing `open_escrow` and `apply_escrow_event`.
- `tests/test_escrow_fsm.py` — `pytest` unit test suite covering all EARS requirements (`REQ-01` through `REQ-10`), acceptance scenarios, invariants, and error paths.

### Dependency Graph

```text
reconciler.py ──▶ transitions.py ──▶ contracts.py
                       ▲                  ▲
tests/test_escrow_fsm.py ─────────────────┘
```

- `contracts.py` has no internal dependencies (only `enum.StrEnum` and `pydantic`).
- `transitions.py` depends only on `contracts.py`.
- `reconciler.py` depends on `contracts.py` and `transitions.py`.
- All transition functions are pure: they never mutate input models and always return a new `EscrowLedger` (or the exact unchanged `ledger` on idempotent duplicate events).

---

## 2. Public Contracts & Type Definitions

### 2.1 `src/escrow_fsm/contracts.py`

```python
from enum import StrEnum
from pydantic import BaseModel, ConfigDict, Field, model_validator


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

    @model_validator(mode="after")
    def _validate_cent_conservation(self) -> "EscrowLedger":
        total = self.held_cents + self.released_cents + self.refunded_cents
        if total != self.principal_cents:
            raise ValueError(
                f"Cent conservation violated: held ({self.held_cents}) + "
                f"released ({self.released_cents}) + refunded ({self.refunded_cents}) "
                f"= {total} != principal ({self.principal_cents})"
            )
        return self
```

**Design Notes:**
- `ConfigDict(extra="forbid", frozen=True)` enforces Article IV (rejecting unexpected/malformed JSON fields) and guarantees value-object immutability.
- Integer-only fields (`int`) prohibit floating-point arithmetic (Article III). A `before` field validator (or `StrictInt` where appropriate) may also reject `bool` values (`isinstance(v, bool)`) since `bool` is a subclass of `int` in Python.
- `_validate_cent_conservation` enforces `REQ-09` at model construction time.

### 2.2 `src/escrow_fsm/transitions.py`

```python
def open_escrow(principal_cents: int) -> EscrowLedger:
    ...

def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    ...
```

### 2.3 `src/escrow_fsm/reconciler.py`

```python
from escrow_fsm.contracts import EscrowEvent, EscrowLedger

def replay_escrow_batch(principal_cents: int, events: tuple[EscrowEvent, ...]) -> EscrowLedger:
    ...
```

---

## 3. State Machine & Algorithms

### 3.1 State Transition Matrix

| Current State | `event_id` Seen? | Action | Amount Constraint | Next State | Balance Effect |
|---|---|---|---|---|---|
| Any (`FUNDED`, `FROZEN`, `CLOSED`) | Yes | Any | N/A (ignored) | Unchanged | Unchanged (`return ledger`) |
| `CLOSED` | No | Any | N/A | Error (`ValueError`) | N/A |
| `FUNDED` | No | `FREEZE` | `amount_cents == 0` | `FROZEN` | Unchanged |
| `FUNDED` | No | `UNFREEZE` | Any | Error (`ValueError`) | N/A |
| `FUNDED` | No | `RELEASE` | `1 <= amount_cents <= held_cents` | `CLOSED` if `held_cents - amount_cents == 0` else `FUNDED` | `held -= amount`, `released += amount` |
| `FUNDED` | No | `REFUND` | `1 <= amount_cents <= held_cents` | `CLOSED` if `held_cents - amount_cents == 0` else `FUNDED` | `held -= amount`, `refunded += amount` |
| `FROZEN` | No | `UNFREEZE` | `amount_cents == 0` | `FUNDED` | Unchanged |
| `FROZEN` | No | `FREEZE`, `RELEASE`, `REFUND` | Any | Error (`ValueError`) | N/A |

### 3.2 `open_escrow(principal_cents: int) -> EscrowLedger`

1. Validate `principal_cents`: if `isinstance(principal_cents, bool)` or `not isinstance(principal_cents, int)` or `principal_cents < 1`, raise a descriptive `ValueError` (`REQ-02`).
2. Return `EscrowLedger(principal_cents=principal_cents, held_cents=principal_cents, released_cents=0, refunded_cents=0, state=EscrowState.FUNDED, applied_event_ids=())` (`REQ-01`).

### 3.3 `apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger`

1. **Idempotency Guard (`REQ-03`):** Check `if event.event_id in ledger.applied_event_ids:` **before** checking `ledger.state == EscrowState.CLOSED`. Return `ledger` unchanged.
2. **Closed State Guard (`REQ-04`):** If `ledger.state == EscrowState.CLOSED`, raise `ValueError(f"Cannot apply unseen event '{event.event_id}' to a closed escrow ledger")`.
3. **Lookup-Table Dispatch (Article VI):** Look up `handler = _ACTION_HANDLERS.get(event.action)` where `_ACTION_HANDLERS: dict[ActionKind, Callable[[EscrowLedger, EscrowEvent], EscrowLedger]]` maps:
   - `ActionKind.FREEZE`: `_handle_freeze`
   - `ActionKind.UNFREEZE`: `_handle_unfreeze`
   - `ActionKind.RELEASE`: `_handle_release` (delegating to shared `_apply_disbursement(..., is_release=True)`)
   - `ActionKind.REFUND`: `_handle_refund` (delegating to shared `_apply_disbursement(..., is_release=False)`)
   If `handler is None`, raise `ValueError`.
4. **Control Handlers (`_handle_freeze`, `_handle_unfreeze`):**
   - Parameterized or shared control-transition helper `_apply_state_toggle(ledger, event, expected_state, target_state)`:
     - Verify `ledger.state == expected_state`; otherwise raise `ValueError` (`REQ-05`, `REQ-06`).
     - Verify `event.amount_cents == 0`; otherwise raise `ValueError` (`REQ-05`, `REQ-06`).
     - Return `ledger.model_copy(update={"state": target_state, "applied_event_ids": (*ledger.applied_event_ids, event.event_id)})`.
5. **Disbursement Helper (`_apply_disbursement`):**
   - Verify `ledger.state == EscrowState.FUNDED`; otherwise raise `ValueError` (`REQ-07`, `REQ-08`).
   - Verify `1 <= event.amount_cents <= ledger.held_cents`; otherwise raise `ValueError` (`REQ-07`, `REQ-08`).
   - Compute `next_held = ledger.held_cents - event.amount_cents` using exact integer subtraction.
   - Compute `next_state = EscrowState.CLOSED if next_held == 0 else EscrowState.FUNDED`.
   - Update either `released_cents` or `refunded_cents` by `+ event.amount_cents` and append `event.event_id` to `applied_event_ids`.
   - Return the newly constructed `EscrowLedger` (triggering `_validate_cent_conservation` for `REQ-09`).

### 3.4 `replay_escrow_batch(principal_cents: int, events: tuple[EscrowEvent, ...]) -> EscrowLedger`

1. Call `ledger = open_escrow(principal_cents)`.
2. Iterate sequentially over `event` in `events` (bounded by `len(events)`):
   - `ledger = apply_escrow_event(ledger, event)`
3. Return `ledger` (`REQ-10`).

---

## 4. Error-Handling & Validation Behavior

All domain and state-machine violations raise descriptive `ValueError` exceptions (Article V); no exceptions are silently caught or swallowed.

| Condition | Function / Model | Exception | Requirement |
|---|---|---|---|
| `principal_cents < 1` or `bool` | `open_escrow` / `EscrowLedger` | `ValueError` | `REQ-02` |
| Extra/unknown JSON fields | `EscrowEvent` / `EscrowLedger` | `ValidationError` (`ValueError` subclass) | Article IV |
| Negative `amount_cents` | `EscrowEvent` | `ValidationError` (`ValueError` subclass) | Contracts |
| Unseen `event_id` when `CLOSED` | `apply_escrow_event` | `ValueError` | `REQ-04` |
| `FREEZE` when not `FUNDED` or `amount_cents != 0` | `apply_escrow_event` | `ValueError` | `REQ-05` |
| `UNFREEZE` when not `FROZEN` or `amount_cents != 0` | `apply_escrow_event` | `ValueError` | `REQ-06` |
| `RELEASE` / `REFUND` when not `FUNDED` | `apply_escrow_event` | `ValueError` | `REQ-07`, `REQ-08` |
| `RELEASE` / `REFUND` with `amount_cents < 1` or `> held_cents` | `apply_escrow_event` | `ValueError` | `REQ-07`, `REQ-08` |
| Cent conservation mismatch on direct `EscrowLedger` init | `EscrowLedger` | `ValidationError` (`ValueError` subclass) | `REQ-09` |

---

## 5. Verification Strategy (`tests/test_escrow_fsm.py`)

Unit tests using `pytest` will verify:
1. **Initialization (`REQ-01`, `REQ-02`):** Valid positive principals (`1`, `10000`) and rejection of `0`, `-500`, and `bool` inputs.
2. **Model Strictness (`REQ-09`, Article IV):** Rejection of unknown extra fields (`extra="forbid"`), negative amounts, and direct `EscrowLedger` construction violating cent conservation.
3. **Disbursements & Auto-Close (`REQ-07`, `REQ-08`):** Partial release, partial refund, exact full release/refund closing the escrow (`held_cents == 0` -> `CLOSED`), and rejection of `amount_cents=0` or `amount_cents > held_cents`.
4. **Freeze / Unfreeze Lifecycle (`REQ-05`, `REQ-06`):** `FUNDED -> FROZEN -> FUNDED` preserving balances; rejection of non-zero amounts and invalid source states (`UNFREEZE` when `FUNDED`, `FREEZE` when `FROZEN`, `RELEASE`/`REFUND` when `FROZEN`).
5. **Idempotency & Closed Guard (`REQ-03`, `REQ-04`):** Duplicate `event_id` returns exact unchanged ledger in `FUNDED`, `FROZEN`, and `CLOSED`; unseen `event_id` in `CLOSED` raises `ValueError`.
6. **Batch Reconciliation (`REQ-10`):** `replay_escrow_batch` with empty tuple, mixed actions, duplicate events, and propagation of `ValueError` on invalid events or invalid principal.
