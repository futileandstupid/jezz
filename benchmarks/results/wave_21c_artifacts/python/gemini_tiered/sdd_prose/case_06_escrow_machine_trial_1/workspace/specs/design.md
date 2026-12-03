# design.md
# Architectural Design: Deterministic Escrow Finite-State Machine (`escrow_fsm`)

## 1. Architecture Overview & Module Decomposition

The `escrow_fsm` package implements a pure, deterministic, immutable finite-state machine (FSM) for escrow accounting in Python 3.14. All state is represented as frozen Pydantic v2 models with exact integer cent arithmetic, and all transitions are pure functions returning new `EscrowLedger` instances.

### Package Structure

```
src/
  escrow_fsm/
    __init__.py        # Optional package marker / public re-exports
    contracts.py       # Domain enums, immutable Pydantic models, and structural invariants
    transitions.py     # Escrow initialization and lookup-table FSM transition engine
    reconciler.py      # Deterministic bounded batch replay over event tuples
tests/
  test_escrow_fsm.py   # Comprehensive pytest suite covering REQ-01 through REQ-17
```

### Module Dependency Graph

```text
reconciler.py  --->  transitions.py  --->  contracts.py
```

- `contracts.py` has zero internal dependencies (only `enum` and `pydantic`).
- `transitions.py` imports exclusively from `escrow_fsm.contracts` and standard-library `collections.abc`.
- `reconciler.py` imports `EscrowEvent` and `EscrowLedger` from `escrow_fsm.contracts`, and `open_escrow` and `apply_escrow_event` from `escrow_fsm.transitions`.
- No circular imports, global mutable state, or external I/O exist anywhere in the package.

### Constitutional Alignment

- **Article I (Specification Primacy):** Exact module paths, enum/class names, field names, defaults, and function signatures match `spec.md` Section 3 verbatim.
- **Article II (Type Safety & Data Modeling):** Explicit Python 3.14 type annotations everywhere (`type` aliases, `tuple[str, ...]`, `StrEnum`, `pydantic.BaseModel`).
- **Article III (Exact Financial & Integer Arithmetic):** Strict `int` validation rejects `bool` and `float` at model and function boundaries; all balance arithmetic uses exact integer `+` and `-`.
- **Article IV (Security & Input Containment):** `ConfigDict(frozen=True, extra="forbid")` rejects unknown fields and prevents post-construction mutation.
- **Article V (Fault Handling & Bounded Execution):** All validation and transition failures raise descriptive `ValueError` (or `pydantic.ValidationError`, a `ValueError` subclass). Batch replay iterates linearly over a finite `tuple[EscrowEvent, ...]`.
- **Article VI (Cohesion & Clean Control Flow):** Data contracts, transition dispatch, and batch orchestration are cleanly separated; state transitions dispatch via a `(EscrowState, ActionKind)` lookup table rather than nested `if/elif` chains.
- **Article VII (Verification & Task Completion):** Every requirement (`REQ-01`–`REQ-17`) and acceptance scenario maps directly to unit tests in `tests/test_escrow_fsm.py`.

---

## 2. Detailed Module Specifications

### 2.1 `src/escrow_fsm/contracts.py`

Defines the closed enumerations and immutable domain models with strict integer and conservation validators.

#### Exact Public Definitions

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
    """Reject booleans, floats, strings, and other non-integer values."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"Expected exact int, got {type(value).__name__}")
    return value


class EscrowEvent(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    event_id: str = Field(min_length=1)
    action: ActionKind
    amount_cents: int = Field(default=0, ge=0)

    @field_validator("amount_cents", mode="before")
    @classmethod
    def _validate_amount_cents(cls, value: Any) -> int:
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
    def _validate_cent_fields(cls, value: Any) -> int:
        return _require_strict_int(value)

    @model_validator(mode="after")
    def _validate_invariants(self) -> "EscrowLedger":
        total_cents = self.held_cents + self.released_cents + self.refunded_cents
        if total_cents != self.principal_cents:
            raise ValueError(
                "Conservation invariant violated: "
                f"held_cents ({self.held_cents}) + released_cents ({self.released_cents}) "
                f"+ refunded_cents ({self.refunded_cents}) = {total_cents} "
                f"!= principal_cents ({self.principal_cents})"
            )
        if self.state == EscrowState.CLOSED and self.held_cents != 0:
            raise ValueError(
                f"CLOSED escrow must have held_cents == 0, got {self.held_cents}"
            )
        if self.state != EscrowState.CLOSED and self.held_cents == 0:
            raise ValueError(
                f"Escrow with held_cents == 0 must be in CLOSED state, got {self.state}"
            )
        return self
```

#### Design Notes for `contracts.py`
- **Strict Integer Check (`mode="before"`):** Python's `bool` is a subclass of `int`, and Pydantic v2's default lax coercion accepts `bool` (`True -> 1`), whole-number `float` (`100.0 -> 100`), and numeric `str` (`"100" -> 100`). Checking `isinstance(value, bool) or not isinstance(value, int)` in a `mode="before"` validator guarantees exact `int` semantics while preserving the exact `int` field annotations specified in `spec.md`.
- **Model Invariant Enforcement (`mode="after"`):** Both the cent conservation equation (`held_cents + released_cents + refunded_cents == principal_cents`) and the biconditional terminal state invariant (`state == EscrowState.CLOSED <=> held_cents == 0`) are enforced on every `EscrowLedger` construction, whether instantiated directly or produced by a transition.
- **Immutability & Extra Field Containment:** `frozen=True` makes instances hashable and immutable; `extra="forbid"` ensures unexpected keys raise `pydantic.ValidationError`.

---

### 2.2 `src/escrow_fsm/transitions.py`

Implements `open_escrow` and `apply_escrow_event` using a static dispatch table keyed by `(EscrowState, ActionKind)`.

#### Exact Public Signatures

```python
from collections.abc import Callable

from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState

type TransitionHandler = Callable[[EscrowLedger, EscrowEvent], EscrowLedger]


def open_escrow(principal_cents: int) -> EscrowLedger: ...

def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger: ...
```

#### Transition Dispatch Table

```python
_TRANSITION_TABLE: dict[tuple[EscrowState, ActionKind], TransitionHandler] = {
    (EscrowState.FUNDED, ActionKind.RELEASE): _apply_release,
    (EscrowState.FUNDED, ActionKind.REFUND): _apply_refund,
    (EscrowState.FUNDED, ActionKind.FREEZE): _apply_freeze,
    (EscrowState.FROZEN, ActionKind.UNFREEZE): _apply_unfreeze,
}
```

#### State Transition Matrix

| Current `state` | `action` | Precondition (unseen `event_id`) | Next `state` | Balance Update | On Violation |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `FUNDED` | `RELEASE` | `1 <= amount_cents <= held_cents` | `CLOSED` if `new_held == 0` else `FUNDED` | `held -= amount`, `released += amount` | `ValueError` |
| `FUNDED` | `REFUND` | `1 <= amount_cents <= held_cents` | `CLOSED` if `new_held == 0` else `FUNDED` | `held -= amount`, `refunded += amount` | `ValueError` |
| `FUNDED` | `FREEZE` | `amount_cents == 0` | `FROZEN` | Unchanged | `ValueError` |
| `FUNDED` | `UNFREEZE` | *(disallowed)* | — | — | `ValueError` |
| `FROZEN` | `UNFREEZE` | `amount_cents == 0` | `FUNDED` | Unchanged | `ValueError` |
| `FROZEN` | `FREEZE`, `RELEASE`, `REFUND` | *(disallowed)* | — | — | `ValueError` |
| `CLOSED` | Any `ActionKind` | *(disallowed)* | — | — | `ValueError` |
| Any state | Any `ActionKind` | `event.event_id in ledger.applied_event_ids` | Unchanged | Unchanged (returns `ledger`) | *(idempotent no-op)* |

#### Algorithms

1. **`open_escrow(principal_cents: int) -> EscrowLedger`:**
   - Validate strict integer: if `isinstance(principal_cents, bool) or not isinstance(principal_cents, int)`, raise `ValueError("principal_cents must be a strict int")`.
   - Validate positivity: if `principal_cents < 1`, raise `ValueError("principal_cents must be >= 1")`.
   - Return `EscrowLedger(principal_cents=principal_cents, held_cents=principal_cents, released_cents=0, refunded_cents=0, state=EscrowState.FUNDED, applied_event_ids=())`.

2. **`apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger`:**
   - **Step 1 — Idempotency Gate (REQ-05):**
     Check `if event.event_id in ledger.applied_event_ids: return ledger`.
     This check runs *before* state/action dispatch so duplicate `event_id` deliveries are idempotent in `FUNDED`, `FROZEN`, and `CLOSED` states alike.
   - **Step 2 — Table Lookup (REQ-06, REQ-08, REQ-10, REQ-13):**
     Look up `handler = _TRANSITION_TABLE.get((ledger.state, event.action))`.
     If `handler is None`, raise `ValueError(f"Action '{event.action}' is not permitted in state '{ledger.state}'")`.
   - **Step 3 — Handler Execution:**
     Invoke `return handler(ledger, event)`.

3. **Private Handlers:**
   - **`_apply_freeze(ledger, event)` (REQ-07, REQ-08):**
     - If `event.amount_cents != 0`, raise `ValueError("FREEZE event requires amount_cents == 0")`.
     - Return a new `EscrowLedger` with `state=EscrowState.FROZEN` and `applied_event_ids=(*ledger.applied_event_ids, event.event_id)`.
   - **`_apply_unfreeze(ledger, event)` (REQ-09, REQ-10):**
     - If `event.amount_cents != 0`, raise `ValueError("UNFREEZE event requires amount_cents == 0")`.
     - Return a new `EscrowLedger` with `state=EscrowState.FUNDED` and `applied_event_ids=(*ledger.applied_event_ids, event.event_id)`.
   - **`_apply_release(ledger, event)` (REQ-11, REQ-13, REQ-14):**
     - If `event.amount_cents < 1 or event.amount_cents > ledger.held_cents`, raise `ValueError(...)`.
     - `new_held = ledger.held_cents - event.amount_cents`
     - `new_released = ledger.released_cents + event.amount_cents`
     - `new_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED`
     - Return a new `EscrowLedger` with updated `held_cents`, `released_cents`, `state`, and `applied_event_ids=(*ledger.applied_event_ids, event.event_id)`.
   - **`_apply_refund(ledger, event)` (REQ-12, REQ-13, REQ-14):**
     - If `event.amount_cents < 1 or event.amount_cents > ledger.held_cents`, raise `ValueError(...)`.
     - `new_held = ledger.held_cents - event.amount_cents`
     - `new_refunded = ledger.refunded_cents + event.amount_cents`
     - `new_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED`
     - Return a new `EscrowLedger` with updated `held_cents`, `refunded_cents`, `state`, and `applied_event_ids=(*ledger.applied_event_ids, event.event_id)`.

#### Conservation Proof
- **Base case (`open_escrow`):** `held + released + refunded = P + 0 + 0 = P`, with `P >= 1` and `state = FUNDED`.
- **Inductive step:**
  - Idempotent duplicate returns `ledger` unchanged.
  - `FREEZE` / `UNFREEZE` preserve all cent balances and `held > 0`.
  - `RELEASE(a)` with `1 <= a <= held`: `(held - a) + (released + a) + refunded = held + released + refunded = P`, and `held - a >= 0`. When `held - a == 0`, `state` transitions to `CLOSED`; otherwise `state` remains `FUNDED`.
  - `REFUND(a)` with `1 <= a <= held`: `(held - a) + released + (refunded + a) = held + released + refunded = P`, and `held - a >= 0`. When `held - a == 0`, `state` transitions to `CLOSED`; otherwise `state` remains `FUNDED`.

---

### 2.3 `src/escrow_fsm/reconciler.py`

Provides deterministic, fail-fast batch reconciliation over an ordered tuple of events.

#### Exact Public Signature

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

#### Behavior & Complexity
- **Empty batch (REQ-16):** When `events == ()`, the loop executes zero iterations and returns the initial `FUNDED` ledger from `open_escrow(principal_cents)`.
- **Fail-fast (REQ-17):** Any invalid `principal_cents` raises `ValueError` before iterating; any illegal unseen event raises `ValueError` immediately at that step without catching or swallowing exceptions.
- **Bounded execution:** Strictly linear single pass over the finite `events` tuple (no recursion, no unbounded loops). Time complexity is `O(N * U)` where `N = len(events)` and `U <= N` is the count of unique applied events; space complexity is `O(U)` for `applied_event_ids`.

---

## 3. Error-Handling Behavior Matrix

All invalid inputs and illegal transitions raise `ValueError` (note: `pydantic.ValidationError` is a subclass of `ValueError`).

| Requirement | Trigger Condition | Location | Exception |
| :--- | :--- | :--- | :--- |
| REQ-01 | Empty `event_id`, unknown `action`, negative `amount_cents`, `bool`/`float`/`str` `amount_cents`, or extra fields | `EscrowEvent(...)` | `ValidationError` (`ValueError`) |
| REQ-02 | `principal_cents <= 0`, negative balances, `bool`/`float` cent fields, conservation mismatch, `CLOSED` with `held_cents > 0`, or non-`CLOSED` with `held_cents == 0`, or extra fields | `EscrowLedger(...)` | `ValidationError` (`ValueError`) |
| REQ-04 | `principal_cents < 1`, `bool`, `float`, or non-`int` | `open_escrow` | `ValueError` |
| REQ-06 | Unseen event of any `ActionKind` applied while `state == CLOSED` | `apply_escrow_event` | `ValueError` |
| REQ-08 | Unseen `FREEZE` while `state != FUNDED` or with `amount_cents != 0` | `apply_escrow_event` / `_apply_freeze` | `ValueError` |
| REQ-10 | Unseen `UNFREEZE` while `state != FROZEN` or with `amount_cents != 0` | `apply_escrow_event` / `_apply_unfreeze` | `ValueError` |
| REQ-13 | Unseen `RELEASE`/`REFUND` while `state != FUNDED`, or `amount_cents < 1`, or `amount_cents > held_cents` | `apply_escrow_event` / `_apply_release` / `_apply_refund` | `ValueError` |
| REQ-17 | Invalid `principal_cents` or any illegal unseen event in batch | `replay_escrow_batch` | `ValueError` |

---

## 4. Verification Strategy (`tests/test_escrow_fsm.py`)

The unit test suite in `tests/test_escrow_fsm.py` will verify all requirements and acceptance scenarios using `pytest`:

1. **Contract Validation (`REQ-01`, `REQ-02`):**
   - Reject empty `event_id`, unknown `action`, negative `amount_cents`, `bool` (`True`/`False`) and `float` (`10.0`) cent inputs, and unexpected extra fields on both `EscrowEvent` and `EscrowLedger`.
   - Reject `EscrowLedger` violating cent conservation or the `CLOSED <=> held_cents == 0` biconditional.
   - Verify `frozen=True` immutability (attribute assignment raises `ValidationError`).
2. **Escrow Opening (`REQ-03`, `REQ-04`):**
   - Valid positive integer `principal_cents` initializes `FUNDED` state with `held_cents == principal_cents`, zero released/refunded, and empty `applied_event_ids`.
   - Reject `0`, negative ints, `bool`, and `float` with `ValueError`.
3. **State Transitions (`REQ-07`–`REQ-14`):**
   - Partial `RELEASE`, partial `REFUND`, full `RELEASE` closing escrow, full `REFUND` closing escrow, and mixed `RELEASE` + `REFUND` closing escrow.
   - `FREEZE` and `UNFREEZE` round-trip preserving balances.
   - Reject `FREEZE` with non-zero amount or from `FROZEN`/`CLOSED`; reject `UNFREEZE` with non-zero amount or from `FUNDED`/`CLOSED`; reject `RELEASE`/`REFUND` when `FROZEN`/`CLOSED`, with `amount_cents == 0`, or with `amount_cents > held_cents`.
   - Verify input `EscrowLedger` is never mutated and returned object is a distinct instance on valid transitions.
4. **Idempotency & Closed State (`REQ-05`, `REQ-06`):**
   - Re-applying an already-applied `event_id` in `FUNDED`, `FROZEN`, and `CLOSED` states returns the ledger unchanged without error or duplicate IDs.
   - Applying any unseen `event_id` (`RELEASE`, `REFUND`, `FREEZE`, `UNFREEZE`) in `CLOSED` state raises `ValueError`.
5. **Batch Reconciliation (`REQ-15`, `REQ-16`, `REQ-17`):**
   - Empty event tuple returns newly opened `FUNDED` ledger.
   - Mixed event sequence with duplicates reconciles deterministically to `CLOSED` with deduplicated `applied_event_ids` and exact cent conservation.
   - Invalid `principal_cents` or an illegal mid-batch event raises `ValueError` immediately.
