# tasks.md — Escrow Finite State Machine (`escrow_fsm`)

## 1. Package & Public Contracts (`src/escrow_fsm/contracts.py`)

- [x] 1.1 Create `src/escrow_fsm/__init__.py` and `src/escrow_fsm/contracts.py` defining `EscrowState` (`FUNDED`, `FROZEN`, `CLOSED`) and `ActionKind` (`RELEASE`, `REFUND`, `FREEZE`, `UNFREEZE`) as `StrEnum` types.
- [x] 1.2 Implement `EscrowEvent` and `EscrowLedger` as Pydantic v2 `BaseModel` classes with `ConfigDict(extra="forbid", frozen=True)` and integer field constraints (`principal_cents > 0`, `amount_cents >= 0`, `held_cents >= 0`, `released_cents >= 0`, `refunded_cents >= 0`) (REQ-1).

## 2. State Transition Engine (`src/escrow_fsm/transitions.py`)

- [x] 2.1 Implement `open_escrow(principal_cents: int) -> EscrowLedger` validating that `principal_cents` is a non-boolean `int` with `principal_cents >= 1`, returning a `FUNDED` ledger or raising `ValueError` (REQ-2, REQ-3).
- [x] 2.2 Implement `apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger` with an early idempotency check for `event.event_id in ledger.applied_event_ids`, a `CLOSED` state guard for unseen events, and `_ACTION_HANDLERS` lookup-table dispatch (REQ-4, REQ-5).
- [x] 2.3 Implement `_apply_freeze` and `_apply_unfreeze` action handlers enforcing `FUNDED`/`FROZEN` state preconditions and `event.amount_cents == 0`, raising `ValueError` otherwise (REQ-6, REQ-7, REQ-8, REQ-9).
- [x] 2.4 Implement shared `_apply_settlement` helper (and `_apply_release` / `_apply_refund` bindings) enforcing `FUNDED` state and `1 <= event.amount_cents <= ledger.held_cents`, updating balances with exact integer arithmetic, and transitioning to `CLOSED` if and only if `held_cents == 0` (REQ-10, REQ-11).

## 3. Batch Reconciler (`src/escrow_fsm/reconciler.py`)

- [x] 3.1 Implement `replay_escrow_batch(principal_cents: int, events: tuple[EscrowEvent, ...]) -> EscrowLedger` initializing via `open_escrow(principal_cents)` and sequentially applying `events` via `apply_escrow_event` without swallowing `ValueError` (REQ-12).

## 4. Unit Tests & Verification (`tests/test_escrow_fsm.py`)

- [x] 4.1 Write `pytest` tests for `EscrowEvent` and `EscrowLedger` contract validation, immutability (`frozen=True`), and rejection of extra/malformed fields (REQ-1).
- [x] 4.2 Write `pytest` tests for `open_escrow` covering valid initialization and `ValueError` on `0`, negative, and boolean `principal_cents` (REQ-2, REQ-3).
- [x] 4.3 Write `pytest` tests for idempotent duplicate `event_id` handling in `FUNDED`, `FROZEN`, and `CLOSED` states and `ValueError` on unseen events in `CLOSED` state (REQ-4, REQ-5).
- [x] 4.4 Write `pytest` tests for `FREEZE` and `UNFREEZE` transitions covering valid lifecycles and `ValueError` on invalid states or non-zero `amount_cents` (REQ-6, REQ-7, REQ-8, REQ-9).
- [x] 4.5 Write `pytest` tests for partial and full `RELEASE` / `REFUND` settlements verifying fund conservation (`held_cents + released_cents + refunded_cents == principal_cents`), `CLOSED` transition iff `held_cents == 0`, and `ValueError` on out-of-bounds amounts or `FROZEN` state (REQ-10, REQ-11).
- [x] 4.6 Write `pytest` tests for `replay_escrow_batch` covering end-to-end replay with duplicate events and `ValueError` propagation on invalid batches (REQ-12).
- [x] 4.7 Run `pytest` on `tests/test_escrow_fsm.py` and verify all test cases pass.
