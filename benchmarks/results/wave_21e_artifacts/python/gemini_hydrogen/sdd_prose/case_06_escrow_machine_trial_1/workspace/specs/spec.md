# Specification: Escrow Finite-State Machine (`escrow_fsm`)

## 1. Overview & Target Files

This specification defines a deterministic, idempotent, integer-only Escrow Finite-State Machine (FSM) and batch reconciler in Python 3.14.

**Target Files:**
- `src/escrow_fsm/contracts.py`
- `src/escrow_fsm/transitions.py`
- `src/escrow_fsm/reconciler.py`
- `tests/test_escrow_fsm.py`

---

## 2. Public Contracts & Signatures

### 2.1 `src/escrow_fsm/contracts.py`

```python
from enum import StrEnum
from pydantic import BaseModel, Field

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
    event_id: str
    action: ActionKind
    amount_cents: int = Field(default=0, ge=0)

class EscrowLedger(BaseModel):
    principal_cents: int = Field(gt=0)
    held_cents: int = Field(ge=0)
    released_cents: int = Field(ge=0)
    refunded_cents: int = Field(ge=0)
    state: EscrowState
    applied_event_ids: tuple[str, ...] = ()
```

- All monetary fields represent exact integer cents (`int`). Floating-point arithmetic is strictly prohibited.
- Models should reject unexpected/malformed JSON fields (e.g., `extra="forbid"` or strict Pydantic validation).

### 2.2 `src/escrow_fsm/transitions.py`

```python
def open_escrow(principal_cents: int) -> EscrowLedger:
    ...

def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    ...
```

- `open_escrow(principal_cents: int) -> EscrowLedger`: Requires `principal_cents >= 1`; initializes `held_cents = principal_cents`, `released_cents = 0`, `refunded_cents = 0`, `state = EscrowState.FUNDED`, `applied_event_ids = ()`.
- `apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger`: Purely computes and returns the next `EscrowLedger` state according to the FSM rules.

### 2.3 `src/escrow_fsm/reconciler.py`

```python
def replay_escrow_batch(principal_cents: int, events: tuple[EscrowEvent, ...]) -> EscrowLedger:
    ...
```

- Opens an escrow with `open_escrow(principal_cents)` and sequentially applies each `EscrowEvent` in `events` via `apply_escrow_event`.

---

## 3. Persona User Stories

### Story 1: Escrow Initialization
**As a** payment platform engineer,  
**I want** to open a new escrow ledger with a strictly positive integer principal in cents,  
**so that** funds start in a `FUNDED` state with exact cent conservation from inception.

### Story 2: Idempotent Event Application
**As a** settlement service operator,  
**I want** duplicate `event_id` deliveries to be safely ignored in any escrow state (including `CLOSED`),  
**so that** at-least-once message delivery never double-releases, double-refunds, or fails on retries.

### Story 3: Dispute Freeze and Unfreeze
**As a** compliance and dispute officer,  
**I want** to freeze a `FUNDED` escrow and later unfreeze a `FROZEN` escrow using zero-amount control events,  
**so that** disbursements are halted during investigations without altering held balances.

### Story 4: Partial and Full Disbursements (Release / Refund)
**As a** marketplace payout orchestrator,  
**I want** to release or refund integer cent amounts from a `FUNDED` escrow and automatically transition to `CLOSED` when `held_cents` reaches zero,  
**so that** funds are strictly conserved (`held_cents + released_cents + refunded_cents == principal_cents`) and closed escrows reject new unseen mutations.

### Story 5: Deterministic Batch Reconciliation
**As a** financial auditor,  
**I want** to replay an ordered tuple of `EscrowEvent` records from an initial principal,  
**so that** I can deterministically reconstruct and verify the final `EscrowLedger` state.

---

## 4. EARS Requirements

- **REQ-01 (Escrow Creation):** WHEN `open_escrow(principal_cents)` is called with `principal_cents >= 1`, THE SYSTEM SHALL return an `EscrowLedger` with `principal_cents=principal_cents`, `held_cents=principal_cents`, `released_cents=0`, `refunded_cents=0`, `state=EscrowState.FUNDED`, and `applied_event_ids=()`.
- **REQ-02 (Invalid Principal):** WHEN `open_escrow(principal_cents)` is called with `principal_cents < 1` (or non-positive), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-03 (Idempotent Duplicate Handling):** WHEN `apply_escrow_event(ledger, event)` is called and `event.event_id` is already present in `ledger.applied_event_ids` in any `EscrowState` (`FUNDED`, `FROZEN`, or `CLOSED`), THE SYSTEM SHALL return `ledger` unchanged.
- **REQ-04 (Closed State Guard):** WHEN `apply_escrow_event(ledger, event)` is called with an unseen `event.event_id` while `ledger.state == EscrowState.CLOSED`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-05 (Freeze Transition):** WHEN `apply_escrow_event(ledger, event)` is called with an unseen `event.event_id` and `event.action == ActionKind.FREEZE`, IF `ledger.state == EscrowState.FUNDED` and `event.amount_cents == 0`, THEN THE SYSTEM SHALL return a new `EscrowLedger` with `state=EscrowState.FROZEN`, `event.event_id` appended to `applied_event_ids`, and all cent balances unchanged; OTHERWISE THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-06 (Unfreeze Transition):** WHEN `apply_escrow_event(ledger, event)` is called with an unseen `event.event_id` and `event.action == ActionKind.UNFREEZE`, IF `ledger.state == EscrowState.FROZEN` and `event.amount_cents == 0`, THEN THE SYSTEM SHALL return a new `EscrowLedger` with `state=EscrowState.FUNDED`, `event.event_id` appended to `applied_event_ids`, and all cent balances unchanged; OTHERWISE THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-07 (Release Transition):** WHEN `apply_escrow_event(ledger, event)` is called with an unseen `event.event_id` and `event.action == ActionKind.RELEASE`, IF `ledger.state == EscrowState.FUNDED` and `1 <= event.amount_cents <= ledger.held_cents`, THEN THE SYSTEM SHALL deduct `event.amount_cents` from `held_cents`, add `event.amount_cents` to `released_cents`, append `event.event_id` to `applied_event_ids`, and set `state=EscrowState.CLOSED` if and only if the resulting `held_cents == 0` (remaining `EscrowState.FUNDED` otherwise); OTHERWISE THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-08 (Refund Transition):** WHEN `apply_escrow_event(ledger, event)` is called with an unseen `event.event_id` and `event.action == ActionKind.REFUND`, IF `ledger.state == EscrowState.FUNDED` and `1 <= event.amount_cents <= ledger.held_cents`, THEN THE SYSTEM SHALL deduct `event.amount_cents` from `held_cents`, add `event.amount_cents` to `refunded_cents`, append `event.event_id` to `applied_event_ids`, and set `state=EscrowState.CLOSED` if and only if the resulting `held_cents == 0` (remaining `EscrowState.FUNDED` otherwise); OTHERWISE THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-09 (Cent Conservation Invariant):** THE SYSTEM SHALL ensure at every step that `ledger.held_cents + ledger.released_cents + ledger.refunded_cents == ledger.principal_cents` using exact integer arithmetic.
- **REQ-10 (Batch Replay):** WHEN `replay_escrow_batch(principal_cents, events)` is called, THE SYSTEM SHALL initialize the ledger via `open_escrow(principal_cents)` and apply each event in `events` in order via `apply_escrow_event`, returning the final `EscrowLedger`.

---

## 5. Acceptance Scenarios

#### Scenario: Open a valid escrow ledger
- **GIVEN** a principal amount of `10000` cents
- **WHEN** `open_escrow(10000)` is invoked
- **THEN** it returns an `EscrowLedger` with `principal_cents=10000`, `held_cents=10000`, `released_cents=0`, `refunded_cents=0`, `state=EscrowState.FUNDED`, and `applied_event_ids=()`.

#### Scenario: Reject non-positive principal on open
- **GIVEN** a principal amount of `0` or `-500` cents
- **WHEN** `open_escrow(principal_cents)` is invoked
- **THEN** a `ValueError` is raised.

#### Scenario: Partial release followed by full refund closes the escrow
- **GIVEN** a `FUNDED` ledger with `principal_cents=1000`, `held_cents=1000`
- **WHEN** `apply_escrow_event` is called with `EscrowEvent(event_id="e1", action=ActionKind.RELEASE, amount_cents=400)` and then `EscrowEvent(event_id="e2", action=ActionKind.REFUND, amount_cents=600)`
- **THEN** after `e1`, `held_cents=600`, `released_cents=400`, `refunded_cents=0`, `state=EscrowState.FUNDED`, `applied_event_ids=("e1",)`
- **AND** after `e2`, `held_cents=0`, `released_cents=400`, `refunded_cents=600`, `state=EscrowState.CLOSED`, `applied_event_ids=("e1", "e2")`.

#### Scenario: Duplicate event_id is idempotent in any state including CLOSED
- **GIVEN** a `CLOSED` ledger with `applied_event_ids=("e1", "e2")`
- **WHEN** `apply_escrow_event` is called again with `event_id="e1"`
- **THEN** the exact unchanged `ledger` is returned without raising an error or modifying balances or `applied_event_ids`.

#### Scenario: Unseen event rejected when CLOSED
- **GIVEN** a `CLOSED` ledger with `applied_event_ids=("e1",)`
- **WHEN** `apply_escrow_event` is called with an unseen `event_id="e99"` (for any action)
- **THEN** a `ValueError` is raised.

#### Scenario: Freeze and unfreeze cycle
- **GIVEN** a `FUNDED` ledger with `held_cents=500`
- **WHEN** `FREEZE` (`amount_cents=0`) is applied, followed by `UNFREEZE` (`amount_cents=0`)
- **THEN** the ledger transitions `FUNDED` -> `FROZEN` -> `FUNDED` with `held_cents=500` preserved.

#### Scenario: Reject freeze/unfreeze with non-zero amount or wrong state
- **GIVEN** a `FUNDED` ledger
- **WHEN** `FREEZE` is applied with `amount_cents=10` OR `UNFREEZE` is applied while `FUNDED`
- **THEN** a `ValueError` is raised.

#### Scenario: Reject release/refund when FROZEN or out-of-bounds amount
- **GIVEN** a `FROZEN` ledger with `held_cents=500`, or a `FUNDED` ledger with `held_cents=500`
- **WHEN** `RELEASE` is attempted while `FROZEN`, OR `RELEASE`/`REFUND` is attempted while `FUNDED` with `amount_cents=0` or `amount_cents=501`
- **THEN** a `ValueError` is raised.

#### Scenario: Batch replay with duplicate events
- **GIVEN** `principal_cents=1000` and `events=(e1_release_300, e1_release_300, e2_freeze_0, e3_unfreeze_0, e4_refund_700)`
- **WHEN** `replay_escrow_batch(1000, events)` is invoked
- **THEN** the returned `EscrowLedger` has `held_cents=0`, `released_cents=300`, `refunded_cents=700`, `state=EscrowState.CLOSED`, and `applied_event_ids=("e1", "e2", "e3", "e4")`.
