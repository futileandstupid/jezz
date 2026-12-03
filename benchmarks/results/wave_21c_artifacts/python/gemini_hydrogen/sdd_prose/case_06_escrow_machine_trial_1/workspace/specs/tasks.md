# tasks.md
# Implementation & Verification Tasks: Escrow Finite-State Machine (`escrow_fsm`)

## Phase 1: Package & Domain Contracts (`src/escrow_fsm/contracts.py`)

- [x] 1.1 Ensure `src/escrow_fsm/__init__.py` exists so `escrow_fsm` is importable as a Python package.
- [x] 1.2 Implement `EscrowState(StrEnum)` (`FUNDED = "funded"`, `FROZEN = "frozen"`, `CLOSED = "closed"`) and `ActionKind(StrEnum)` (`RELEASE = "release"`, `REFUND = "refund"`, `FREEZE = "freeze"`, `UNFREEZE = "unfreeze"`) in `src/escrow_fsm/contracts.py`.
- [x] 1.3 Implement immutable `EscrowEvent(BaseModel)` with `ConfigDict(extra="forbid", frozen=True)`, `event_id: str = Field(min_length=1)`, `action: ActionKind`, and `amount_cents: int = Field(default=0, ge=0)` in `src/escrow_fsm/contracts.py`.
- [x] 1.4 Implement immutable `EscrowLedger(BaseModel)` with `ConfigDict(extra="forbid", frozen=True)`, `principal_cents: int = Field(gt=0)`, `held_cents: int = Field(ge=0)`, `released_cents: int = Field(ge=0)`, `refunded_cents: int = Field(ge=0)`, `state: EscrowState`, and `applied_event_ids: tuple[str, ...] = ()` in `src/escrow_fsm/contracts.py`.

## Phase 2: State Transitions (`src/escrow_fsm/transitions.py`)

- [x] 2.1 Implement `open_escrow(principal_cents: int) -> EscrowLedger` in `src/escrow_fsm/transitions.py`, rejecting booleans, non-integers, and values `< 1` with `ValueError` (REQ-1, REQ-2).
- [x] 2.2 Implement shared private status-toggle helper `_apply_status_change(ledger: EscrowLedger, event: EscrowEvent, target_state: EscrowState) -> EscrowLedger` and thin wrappers `_apply_freeze` / `_apply_unfreeze`, enforcing `event.amount_cents == 0` and appending `event.event_id` to `applied_event_ids` (REQ-6, REQ-7, REQ-8, REQ-9).
- [x] 2.3 Implement shared private settlement helper `_apply_settlement(ledger: EscrowLedger, event: EscrowEvent, *, credit_field: Literal["released_cents", "refunded_cents"]) -> EscrowLedger` and thin wrappers `_apply_release` / `_apply_refund`, validating `1 <= event.amount_cents <= ledger.held_cents`, updating balances with exact integer arithmetic, and transitioning `state` to `EscrowState.CLOSED` iff `new_held == 0` (REQ-10, REQ-11, REQ-12).
- [x] 2.4 Define the `_TRANSITION_HANDLERS: dict[tuple[EscrowState, ActionKind], TransitionHandler]` lookup table and implement `apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger` with: (a) all-state `event_id` idempotency short-circuit, (b) `CLOSED` terminal state `ValueError` guard for unseen events, and (c) lookup-table dispatch raising `ValueError` for invalid `(state, action)` pairs (REQ-4, REQ-5).

## Phase 3: Batch Reconciliation (`src/escrow_fsm/reconciler.py`)

- [x] 3.1 Implement `replay_escrow_batch(principal_cents: int, events: tuple[EscrowEvent, ...]) -> EscrowLedger` in `src/escrow_fsm/reconciler.py` by initializing via `open_escrow(principal_cents)` and sequentially applying each `EscrowEvent` via `apply_escrow_event` (REQ-13).

## Phase 4: Unit Tests & Verification (`tests/test_escrow_fsm.py`)

- [x] 4.1 Add `pytest` tests for `open_escrow` covering valid initialization (REQ-1) and `ValueError` on `0`, negative integers, `bool` (`True`/`False`), and `float` inputs (REQ-2).
- [x] 4.2 Add `pytest` tests for `EscrowEvent` and `EscrowLedger` verifying `ValidationError` on extra fields, empty `event_id`, negative `amount_cents`, `principal_cents <= 0`, and frozen immutability (REQ-3).
- [x] 4.3 Add `pytest` tests for idempotent duplicate `event_id` handling across `FUNDED`, `FROZEN`, and `CLOSED` states, plus `ValueError` for unseen events in `CLOSED` state (REQ-4, REQ-5).
- [x] 4.4 Add `pytest` tests for `FREEZE` and `UNFREEZE` transitions, including valid zero-cent cycle and `ValueError` on non-zero amounts, freezing when `FROZEN`, unfreezing when `FUNDED`, and attempting `RELEASE`/`REFUND` while `FROZEN` (REQ-6, REQ-7, REQ-8, REQ-9).
- [x] 4.5 Add `pytest` tests for partial and full `RELEASE`/`REFUND` transitions, verifying exact integer cent conservation (`held_cents + released_cents + refunded_cents == principal_cents`), `CLOSED` transition when `held_cents == 0`, and `ValueError` on `amount_cents < 1` or `amount_cents > held_cents` (REQ-10, REQ-11, REQ-12).
- [x] 4.6 Add `pytest` tests for `replay_escrow_batch` covering empty event tuples, mixed freeze/unfreeze/duplicate-release/closing-refund sequences, and error propagation on invalid batches (REQ-13).
- [x] 4.7 Run `pytest` on `tests/test_escrow_fsm.py` and verify all tests pass with zero failures.
