# Design Document: Escrow Finite State Machine (`escrow_fsm`)

## 1. Architecture Overview

`escrow_fsm` is a deterministic, side-effect-free finite state machine library for managing held principal funds in exact integer cents (`int`). All state objects are immutable Pydantic v2 models, and all transitions return new `EscrowLedger` instances while strictly preserving the conservation invariant:

```text
held_cents + released_cents + refunded_cents == principal_cents
```

### Module Layout

| Module | Responsibility |
| --- | --- |
| `src/escrow_fsm/contracts.py` | Immutable domain enums (`EscrowState`, `ActionKind`) and validated Pydantic models (`EscrowEvent`, `EscrowLedger`) with strict field and conservation checks. |
| `src/escrow_fsm/transitions.py` | Escrow initialization (`open_escrow`) and table-driven FSM transition engine (`apply_escrow_event`) enforcing idempotency, state guards, and exact integer arithmetic. |
| `src/escrow_fsm/reconciler.py` | Deterministic batch replay (`replay_escrow_batch`) composing `open_escrow` and `apply_escrow_event` over an ordered tuple of events. |
| `tests/test_escrow_fsm.py` | `pytest` unit test suite covering all EARS requirements, acceptance scenarios, and boundary/error conditions. |

### Dependency Graph

```text
reconciler.py ──▶ transitions.py ──▶ contracts.py
```

---

## 2. Public Types, Enums, and Function Signatures

### 2.1 `src/escrow_fsm/contracts.py`

All models use `ConfigDict(extra="forbid", frozen=True)` to reject unexpected JSON/input fields (Article IV) and guarantee immutability across transitions. Integer fields use `pydantic.StrictInt` (rejecting `float`, `bool`, and numeric `str` coercion) to enforce exact integer cent accounting (Articles II & III).

```python
from enum import StrEnum
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr, model_validator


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

    event_id: StrictStr = Field(min_length=1)
    action: ActionKind
    amount_cents: StrictInt = Field(default=0, ge=0)


class EscrowLedger(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    principal_cents: StrictInt = Field(gt=0)
    held_cents: StrictInt = Field(ge=0)
    released_cents: StrictInt = Field(ge=0)
    refunded_cents: StrictInt = Field(ge=0)
    state: EscrowState
    applied_event_ids: tuple[StrictStr, ...] = ()

    @model_validator(mode="after")
    def _validate_conservation(self) -> Self:
        total = self.held_cents + self.released_cents + self.refunded_cents
        if total != self.principal_cents:
            raise ValueError(
                f"Conservation invariant violated: held({self.held_cents}) + "
                f"released({self.released_cents}) + refunded({self.refunded_cents}) "
                f"!= principal({self.principal_cents})"
            )
        return self
```

### 2.2 `src/escrow_fsm/transitions.py`

```python
from escrow_fsm.contracts import EscrowEvent, EscrowLedger


def open_escrow(principal_cents: int) -> EscrowLedger:
    """Initialize a FUNDED escrow ledger with principal_cents >= 1."""
    ...


def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Apply a single EscrowEvent to an EscrowLedger, enforcing FSM rules and idempotency."""
    ...
```

### 2.3 `src/escrow_fsm/reconciler.py`

```python
from escrow_fsm.contracts import EscrowEvent, EscrowLedger


def replay_escrow_batch(
    principal_cents: int,
    events: tuple[EscrowEvent, ...],
) -> EscrowLedger:
    """Open an escrow with principal_cents and replay a tuple of EscrowEvent records in order."""
    ...
```

---

## 3. Algorithms & Control Flow

### 3.1 `open_escrow(principal_cents: int) -> EscrowLedger`

1. Validate that `principal_cents` is a true `int` (not `bool` or `float`) and `principal_cents >= 1`. If not, raise `ValueError` with a descriptive message (REQ-04).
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

### 3.2 `apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger`

The transition engine executes in three deterministic stages:

1. **Idempotency Check (REQ-05)**:
   - If `event.event_id in ledger.applied_event_ids`, return `ledger` unchanged immediately, regardless of whether `ledger.state` is `FUNDED`, `FROZEN`, or `CLOSED`.
2. **Closed State Guard (REQ-06)**:
   - If `ledger.state == EscrowState.CLOSED`, raise `ValueError("Cannot apply unseen event to a closed escrow ledger")`.
3. **Lookup-Table Transition Dispatch (Article VI)**:
   - Look up `(ledger.state, event.action)` in `_TRANSITION_HANDLERS: dict[tuple[EscrowState, ActionKind], TransitionHandler]`.
   - If the pair is absent, raise a descriptive `ValueError` indicating the invalid `(state, action)` combination.
   - Otherwise, invoke the matched handler:

| `(ledger.state, event.action)` | Handler | Preconditions | Resulting State & Balances |
| --- | --- | --- | --- |
| `(FUNDED, FREEZE)` | `_apply_state_toggle(..., EscrowState.FROZEN)` | `event.amount_cents == 0` | `state = FROZEN`; append `event_id` |
| `(FROZEN, UNFREEZE)` | `_apply_state_toggle(..., EscrowState.FUNDED)` | `event.amount_cents == 0` | `state = FUNDED`; append `event_id` |
| `(FUNDED, RELEASE)` | `_apply_payout(..., target_field="released_cents")` | `1 <= event.amount_cents <= ledger.held_cents` | `held_cents -= amount`; `released_cents += amount`; `state = CLOSED` if `new_held == 0` else `FUNDED`; append `event_id` |
| `(FUNDED, REFUND)` | `_apply_payout(..., target_field="refunded_cents")` | `1 <= event.amount_cents <= ledger.held_cents` | `held_cents -= amount`; `refunded_cents += amount`; `state = CLOSED` if `new_held == 0` else `FUNDED`; append `event_id` |

#### Shared Helpers (Zero Duplicated Logic)
- `_apply_state_toggle(ledger: EscrowLedger, event: EscrowEvent, next_state: EscrowState) -> EscrowLedger`: validates `event.amount_cents == 0` (else raises `ValueError`), then returns `ledger.model_copy(update={"state": next_state, "applied_event_ids": (*ledger.applied_event_ids, event.event_id)})`.
- `_apply_payout(ledger: EscrowLedger, event: EscrowEvent, *, target_field: Literal["released_cents", "refunded_cents"]) -> EscrowLedger`: validates `1 <= event.amount_cents <= ledger.held_cents` (else raises `ValueError`), computes `new_held = ledger.held_cents - event.amount_cents`, sets `next_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED`, and constructs a new validated `EscrowLedger` via `EscrowLedger(...)` (ensuring `_validate_conservation` runs on every balance update).

### 3.3 `replay_escrow_batch(principal_cents: int, events: tuple[EscrowEvent, ...]) -> EscrowLedger`

1. Initialize `ledger = open_escrow(principal_cents)`.
2. Iterate sequentially over `events` (bounded by `len(events)`): `ledger = apply_escrow_event(ledger, event)`.
3. Return `ledger`.

---

## 4. Error Handling & Validation Matrix

No exceptions are swallowed (Article V). All domain and validation failures raise `ValueError` (note: Pydantic `ValidationError` is a subclass of `ValueError` in Pydantic v2).

| Condition | Requirement | Raised Exception |
| --- | --- | --- |
| Extra/unexpected fields on `EscrowEvent` or `EscrowLedger` | REQ-01, REQ-02 | `ValidationError` (`ValueError`) |
| Empty `event_id` (`""`) or non-integer/negative `amount_cents` | REQ-01 | `ValidationError` (`ValueError`) |
| `EscrowLedger` conservation mismatch or negative/zero `principal_cents` | REQ-02 | `ValidationError` (`ValueError`) |
| `open_escrow(principal_cents)` with `principal_cents < 1` or non-`int`/`bool` | REQ-04 | `ValueError` |
| Unseen `event_id` when `ledger.state == EscrowState.CLOSED` | REQ-06 | `ValueError` |
| `FREEZE` when `state != FUNDED` or `amount_cents != 0` | REQ-08 | `ValueError` |
| `UNFREEZE` when `state != FROZEN` or `amount_cents != 0` | REQ-10 | `ValueError` |
| `RELEASE` / `REFUND` when `state != FUNDED`, `amount_cents < 1`, or `amount_cents > held_cents` | REQ-12 | `ValueError` |

---

## 5. Verification Strategy (`tests/test_escrow_fsm.py`)

Unit tests using `pytest` will verify:
- **Data Contracts**: rejection of extra fields, empty `event_id`, negative/float/bool `amount_cents`, and conservation invariant violations.
- **Opening**: valid `open_escrow` initialization and `ValueError` on `0`, `-1`, `bool`, and `float` inputs.
- **Idempotency**: duplicate `event_id` returns identical `EscrowLedger` in `FUNDED`, `FROZEN`, and `CLOSED` states without duplicating `applied_event_ids`.
- **Closed Guard**: unseen `event_id` on `CLOSED` ledger raises `ValueError`.
- **Freeze / Unfreeze**: valid lifecycle transitions and `ValueError` on invalid state or non-zero `amount_cents`.
- **Release / Refund**: partial payouts keeping `FUNDED`, full payout transitioning to `CLOSED`, and `ValueError` on `amount_cents < 1`, `amount_cents > held_cents`, or `FROZEN` state.
- **Batch Replay**: deterministic reconciliation of mixed sequences including duplicate `event_id`s, verifying exact cent conservation.
