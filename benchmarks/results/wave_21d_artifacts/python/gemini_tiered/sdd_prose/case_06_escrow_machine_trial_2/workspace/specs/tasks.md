# Implementation & Verification Tasks: Escrow Finite State Machine (`escrow_fsm`)

## Phase 1: Package Setup & Domain Contracts (`src/escrow_fsm/contracts.py`)

- [x] 1.1 Create `src/escrow_fsm/contracts.py` and define `EscrowState(StrEnum)` (`FUNDED = "funded"`, `FROZEN = "frozen"`, `CLOSED = "closed"`) and `ActionKind(StrEnum)` (`RELEASE = "release"`, `REFUND = "refund"`, `FREEZE = "freeze"`, `UNFREEZE = "unfreeze"`) (REQ-01, REQ-02).
- [x] 1.2 Implement `EscrowEvent(BaseModel)` in `src/escrow_fsm/contracts.py` with `ConfigDict(extra="forbid", frozen=True)`, `event_id: str = Field(min_length=1)`, `action: ActionKind`, and `amount_cents: int = Field(default=0, ge=0, strict=True)` to reject extra fields, empty IDs, negatives, booleans, and floats (REQ-03, REQ-06).
- [x] 1.3 Implement `EscrowLedger(BaseModel)` in `src/escrow_fsm/contracts.py` with `ConfigDict(extra="forbid", frozen=True)`, strict integer cent fields (`principal_cents > 0`, `held_cents >= 0`, `released_cents >= 0`, `refunded_cents >= 0`), `state: EscrowState`, `applied_event_ids: tuple[str, ...] = ()`, and a `@model_validator(mode="after")` enforcing `held_cents + released_cents + refunded_cents == principal_cents` (REQ-04, REQ-05, REQ-06).

## Phase 2: State Transitions (`src/escrow_fsm/transitions.py`)

- [x] 2.1 Implement `open_escrow(principal_cents: int) -> EscrowLedger` in `src/escrow_fsm/transitions.py`, rejecting booleans, non-integers, and values `< 1` with `ValueError`, and returning a `FUNDED` `EscrowLedger` with `held_cents=principal_cents`, zero released/refunded cents, and empty `applied_event_ids` (REQ-07, REQ-08).
- [x] 2.2 Implement amount validation helpers (`_require_zero_amount`, `_require_disbursement_amount`) and pure transition handlers (`_handle_freeze`, `_handle_unfreeze`, `_handle_release`, `_handle_refund`) in `src/escrow_fsm/transitions.py` that return new `EscrowLedger` instances without mutating inputs, automatically transitioning to `EscrowState.CLOSED` when `new_held == 0` (REQ-11, REQ-12, REQ-13, REQ-14, REQ-15).
- [x] 2.3 Implement `_TRANSITION_TABLE: dict[tuple[EscrowState, ActionKind], TransitionHandler]` and `apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger` in `src/escrow_fsm/transitions.py`, performing the idempotency short-circuit (`event.event_id in ledger.applied_event_ids`) before lookup-table dispatch and raising `ValueError` for disallowed `(state, action)` pairs including unseen events on `CLOSED` ledgers (REQ-09, REQ-10, REQ-11, REQ-12, REQ-13, REQ-14).

## Phase 3: Batch Reconciliation & Package Exports (`src/escrow_fsm/reconciler.py`, `src/escrow_fsm/__init__.py`)

- [x] 3.1 Implement `replay_escrow_batch(principal_cents: int, events: tuple[EscrowEvent, ...]) -> EscrowLedger` in `src/escrow_fsm/reconciler.py` by initializing via `open_escrow(principal_cents)` and sequentially folding `events` through `apply_escrow_event`, returning the initial `FUNDED` ledger for empty batches and propagating `ValueError` immediately on invalid events (REQ-16, REQ-17, REQ-18).
- [x] 3.2 Create `src/escrow_fsm/__init__.py` exporting the public types and functions (`ActionKind`, `EscrowEvent`, `EscrowLedger`, `EscrowState`, `apply_escrow_event`, `open_escrow`, `replay_escrow_batch`).

## Phase 4: Unit & Acceptance Testing (`tests/test_escrow_fsm.py`)

- [x] 4.1 Add contract validation tests in `tests/test_escrow_fsm.py` covering `EscrowState`/`ActionKind` values, `extra="forbid"` rejection, empty `event_id` rejection, negative cent rejection, `bool`/`float` rejection on monetary fields, cent conservation invariant enforcement, and `frozen=True` immutability (REQ-01..REQ-06).
- [x] 4.2 Add `open_escrow` tests in `tests/test_escrow_fsm.py` covering valid positive principals and `ValueError` rejection for `0`, negative integers, booleans, and floats (REQ-07, REQ-08).
- [x] 4.3 Add `apply_escrow_event` tests in `tests/test_escrow_fsm.py` covering partial/full `RELEASE` and `REFUND` (including auto-transition to `CLOSED`), `FREEZE`/`UNFREEZE` cycle, duplicate `event_id` idempotency in `FUNDED`/`FROZEN`/`CLOSED` states, unseen `event_id` rejection on `CLOSED` ledgers, invalid `(state, action)` pairs, invalid amounts (`0` or `> held_cents` for disbursements; `> 0` for freeze/unfreeze), and immutability of the input ledger (REQ-09..REQ-15).
- [x] 4.4 Add `replay_escrow_batch` tests in `tests/test_escrow_fsm.py` covering empty event tuples, mixed event sequences with duplicate deliveries reconciling deterministically to `CLOSED`, and immediate `ValueError` propagation on an invalid mid-batch event (REQ-16..REQ-18).

## Phase 5: Verification

- [x] 5.1 Run `pytest` on `tests/test_escrow_fsm.py` and confirm all tests pass with exact integer arithmetic, explicit Python 3.14 type annotations, and full adherence to `spec.md` and `design.md`.
