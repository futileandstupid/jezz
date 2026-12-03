# design.md
# Architecture & Design: Escrow Finite State Machine (`escrow_fsm`)

## 1. Overview & Architectural Principles

`escrow_fsm` is a pure, deterministic, integer-cent finite state machine for escrow lifecycle management targeting Python 3.14. All state transitions are side-effect-free functions operating on immutable, strictly validated Pydantic v2 models.

### Design Alignment with Engineering Constitution
- **Article I (Specification Primacy):** Exact preservation of module paths (`src/escrow_fsm/contracts.py`, `src/escrow_fsm/transitions.py`, `src/escrow_fsm/reconciler.py`, `tests/test_escrow_fsm.py`), enum/class names, field names, and function signatures.
- **Article II (Type Safety & Data Modeling):** Python 3.14 type annotations throughout, `enum.StrEnum` for closed vocabularies, and frozen `pydantic.BaseModel` contracts with `extra="forbid"`.
- **Article III (Exact Financial & Integer Arithmetic):** Strict integer (`int`) cent arithmetic with zero floating-point operations and a model-level conservation invariant (`held_cents + released_cents + refunded_cents == principal_cents`).
- **Article IV (Security & Input Containment):** Unexpected fields are rejected by `ConfigDict(extra="forbid")`; `event_id` is validated to be non-empty and non-whitespace.
- **Article V (Fault Handling & Bounded Execution):** Invalid inputs and illegal state transitions raise descriptive `ValueError` exceptions; batch replay is bounded by the finite input tuple.
- **Article VI (Cohesion & Clean Control Flow):** Responsibilities are separated into contracts, transitions, and reconciliation; transitions use a lookup dispatch table (`dict[ActionKind, ...]`) and a shared disbursement helper rather than duplicated `if/elif` branches.

---

## 2. Module Architecture

```text
src/escrow_fsm/
├── __init__.py          # Optional package marker (or re-exports if needed)
├── contracts.py         # StrEnums, frozen Pydantic models, and structural/conservation validators
├── transitions.py       # Pure FSM functions: open_escrow, apply_escrow_event, dispatch table
└── reconciler.py        # Deterministic batch replay: replay_escrow_batch
tests/
└── test_escrow_fsm.py   # pytest unit & scenario test suite
```

### Dependency Direction
- `reconciler.py` -> `transitions.py` -> `contracts.py`
- `contracts.py` has no internal dependencies (only `enum.StrEnum` and `pydantic`).

---

## 3. Detailed Module Specifications

### 3.1 `src/escrow_fsm/contracts.py`

#### Public Enums & Models
```python
from enum import StrEnum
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


class EscrowEvent(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    event_id: str
    action: ActionKind
    amount_cents: int = Field(default=0, ge=0)

    @field_validator("event_id")
    @classmethod
    def _validate_event_id(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("event_id must be a non-empty, non-whitespace string")
        return value


class EscrowLedger(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    principal_cents: int = Field(gt=0)
    held_cents: int = Field(ge=0)
    released_cents: int = Field(ge=0)
    refunded_cents: int = Field(ge=0)
    state: EscrowState
    applied_event_ids: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _validate_conservation_invariant(self) -> "EscrowLedger":
        total = self.held_cents + self.released_cents + self.refunded_cents
        if total != self.principal_cents:
            raise ValueError(
                f"conservation invariant violated: "
                f"{self.held_cents} + {self.released_cents} + {self.refunded_cents} != {self.principal_cents}"
            )
        return self
```

#### Contract Invariants & Behavior
- **REQ-01 (Conservation):** `EscrowLedger._validate_conservation_invariant` guarantees that any constructed `EscrowLedger` satisfies `held_cents + released_cents + refunded_cents == principal_cents`.
- **REQ-02 (Strict Schema):** `ConfigDict(extra="forbid", frozen=True)` rejects unknown fields with `pydantic.ValidationError` and prevents post-construction mutation. Numeric constraints (`gt=0` on `principal_cents`, `ge=0` on `amount_cents` and ledger balances) reject non-positive principals and negative amounts.
- **REQ-03 (Non-Empty Event ID):** `_validate_event_id` rejects `""` and whitespace-only strings (e.g., `"   \t\n"`) with `ValidationError` (which subclasses `ValueError` in Pydantic v2).

---

### 3.2 `src/escrow_fsm/transitions.py`

#### Public Signatures
```python
from collections.abc import Callable
from escrow_fsm.contracts import ActionKind, EscrowEvent, EscrowLedger, EscrowState

def open_escrow(principal_cents: int) -> EscrowLedger: ...
def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger: ...
```

#### Algorithm: `open_escrow(principal_cents: int) -> EscrowLedger`
1. Validate that `principal_cents` is a genuine `int` (not `bool`, since `isinstance(True, int)` is `True` in Python) and `principal_cents >= 1`. If not, raise `ValueError("principal_cents must be a positive integer >= 1")` (REQ-05).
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
   (Satisfies REQ-04.)

#### Algorithm: `apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger`
1. **Idempotency Check (REQ-06):**
   - If `event.event_id in ledger.applied_event_ids`, immediately return `ledger` unchanged.
   - This check runs *before* any state or amount validation so duplicate `event_id`s are safely ignored in `FUNDED`, `FROZEN`, and `CLOSED` states.
2. **Terminal State Guard (REQ-07):**
   - If `ledger.state == EscrowState.CLOSED`, raise `ValueError(f"cannot apply unseen event {event.event_id!r} to a closed escrow")`.
3. **Action Dispatch Table (Article VI):**
   - Look up `handler = _ACTION_HANDLERS.get(event.action)`. (All `ActionKind` members are mapped; if an unexpected value is encountered, raise `ValueError`.)
   - Delegate to `handler(ledger, event)` and return the resulting `EscrowLedger`.

#### Transition Handlers & Shared Helpers

```text
[FUNDED] --(FREEZE, amount==0)--> [FROZEN]
[FROZEN] --(UNFREEZE, amount==0)--> [FUNDED]
[FUNDED] --(RELEASE, 1 <= amount <= held)--> [FUNDED if held-amount > 0 else CLOSED]
[FUNDED] --(REFUND, 1 <= amount <= held)--> [FUNDED if held-amount > 0 else CLOSED]
``` 

- **`_handle_freeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger`** (REQ-08):
  - Requires `ledger.state == EscrowState.FUNDED` and `event.amount_cents == 0`; otherwise raises `ValueError`.
  - Returns a new `EscrowLedger` with `state=EscrowState.FROZEN` and `applied_event_ids=(*ledger.applied_event_ids, event.event_id)`.
- **`_handle_unfreeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger`** (REQ-09):
  - Requires `ledger.state == EscrowState.FROZEN` and `event.amount_cents == 0`; otherwise raises `ValueError`.
  - Returns a new `EscrowLedger` with `state=EscrowState.FUNDED` and `applied_event_ids=(*ledger.applied_event_ids, event.event_id)`.
- **`_apply_disbursement(ledger: EscrowLedger, event: EscrowEvent, *, is_release: bool) -> EscrowLedger`** (REQ-10, REQ-11):
  - Shared helper invoked by `_handle_release` (`is_release=True`) and `_handle_refund` (`is_release=False`) to eliminate duplicated validation and state-update logic.
  - Requires `ledger.state == EscrowState.FUNDED`; otherwise raises `ValueError`.
  - Requires `1 <= event.amount_cents <= ledger.held_cents`; otherwise raises `ValueError`.
  - Computes:
    - `new_held = ledger.held_cents - event.amount_cents`
    - `new_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED`
    - `new_released = ledger.released_cents + event.amount_cents` if `is_release` else `ledger.released_cents`
    - `new_refunded = ledger.refunded_cents + event.amount_cents` if not `is_release` else `ledger.refunded_cents`
  - Constructs and returns a new `EscrowLedger` (re-validating the conservation invariant) with `applied_event_ids=(*ledger.applied_event_ids, event.event_id)`.

- **Dispatch Mapping:**
  ```python
  _ACTION_HANDLERS: dict[ActionKind, Callable[[EscrowLedger, EscrowEvent], EscrowLedger]] = {
      ActionKind.FREEZE: _handle_freeze,
      ActionKind.UNFREEZE: _handle_unfreeze,
      ActionKind.RELEASE: _handle_release,
      ActionKind.REFUND: _handle_refund,
  }
  ```

---

### 3.3 `src/escrow_fsm/reconciler.py`

#### Public Signature
```python
from escrow_fsm.contracts import EscrowEvent, EscrowLedger

def replay_escrow_batch(principal_cents: int, events: tuple[EscrowEvent, ...]) -> EscrowLedger: ...
```

#### Algorithm (REQ-12)
1. Call `ledger = open_escrow(principal_cents)`.
2. Iterate `for event in events:` and update `ledger = apply_escrow_event(ledger, event)`.
3. Return `ledger`.

- **Bounded Execution (Article V):** Iteration is strictly bounded by the finite length of `events`.
- **Fail-Fast Semantics:** Any invalid `principal_cents` or invalid non-duplicate transition raises `ValueError` immediately without partial/silent suppression.

---

## 4. Error-Handling Matrix

| Condition | Module | Exception Raised |
|---|---|---|
| Unexpected field on `EscrowEvent` or `EscrowLedger` | `contracts.py` | `pydantic.ValidationError` (`ValueError` subclass) |
| Empty or whitespace-only `EscrowEvent.event_id` | `contracts.py` | `pydantic.ValidationError` (`ValueError` subclass) |
| `amount_cents < 0` or `principal_cents <= 0` or negative balance | `contracts.py` | `pydantic.ValidationError` (`ValueError` subclass) |
| `held + released + refunded != principal` | `contracts.py` | `pydantic.ValidationError` (`ValueError` subclass) |
| `open_escrow(principal_cents)` with `principal_cents < 1` or `bool` | `transitions.py` | `ValueError` |
| Unseen event when `ledger.state == EscrowState.CLOSED` | `transitions.py` | `ValueError` |
| `FREEZE` when not `FUNDED` or `amount_cents != 0` | `transitions.py` | `ValueError` |
| `UNFREEZE` when not `FROZEN` or `amount_cents != 0` | `transitions.py` | `ValueError` |
| `RELEASE` / `REFUND` when not `FUNDED` | `transitions.py` | `ValueError` |
| `RELEASE` / `REFUND` with `amount_cents == 0` or `amount_cents > held_cents` | `transitions.py` | `ValueError` |

---

## 5. Verification Strategy (`tests/test_escrow_fsm.py`)

All requirements (REQ-01 through REQ-12) and all acceptance scenarios will be verified using `pytest`:
1. **Contract & Invariant Tests:**
   - Reject extra fields on `EscrowEvent` and `EscrowLedger`.
   - Reject empty/whitespace `event_id`, negative `amount_cents`, non-positive `principal_cents`, and conservation invariant violations.
   - Verify immutability (`frozen=True`).
2. **Opening Tests:**
   - Valid `open_escrow(10000)` initializes `FUNDED` state and balances.
   - `open_escrow(0)`, `open_escrow(-50)`, and boolean inputs raise `ValueError`.
3. **Transition Tests:**
   - Partial `RELEASE` and `REFUND` keep state `FUNDED` and conserve principal.
   - Exact remaining `RELEASE` or `REFUND` transitions state to `CLOSED` with `held_cents == 0`.
   - Over-release/over-refund and zero-amount `RELEASE`/`REFUND` raise `ValueError`.
   - `FREEZE` (`FUNDED -> FROZEN`) and `UNFREEZE` (`FROZEN -> FUNDED`) with `amount_cents=0` preserve balances.
   - Non-zero `FREEZE`/`UNFREEZE`, `UNFREEZE` while `FUNDED`, `FREEZE` while `FROZEN`, and `RELEASE`/`REFUND` while `FROZEN` raise `ValueError`.
4. **Idempotency & Closed State Tests:**
   - Duplicate `event_id` returns exact `ledger` unchanged in `FUNDED`, `FROZEN`, and `CLOSED` states.
   - Unseen `event_id` on `CLOSED` ledger raises `ValueError`.
5. **Batch Reconciliation Tests:**
   - `replay_escrow_batch` with empty `events=()` returns initial `FUNDED` ledger.
   - `replay_escrow_batch` with mixed `RELEASE`, duplicate `event_id`, `FREEZE`, `UNFREEZE`, and final `REFUND` produces deterministic `CLOSED` ledger.
   - Invalid event in batch propagates `ValueError`.
