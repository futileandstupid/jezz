# tasks.md
# Escrow Finite State Machine (FSM) Implementation Tasks

## Phase 1: Package Structure & Data Contracts

- [x] 1.1 Create `src/escrow_fsm/__init__.py` for package initialization and optional public exports.
- [x] 1.2 Implement `EscrowState` (`FUNDED`, `FROZEN`, `CLOSED`) and `ActionKind` (`RELEASE`, `REFUND`, `FREEZE`, `UNFREEZE`) as `enum.StrEnum` in `src/escrow_fsm/contracts.py`.
- [x] 1.3 Implement immutable `EscrowEvent` and `EscrowLedger` `pydantic.BaseModel` classes in `src/escrow_fsm/contracts.py` with `ConfigDict(extra="forbid", frozen=True)`, exact field types, `gt=0`/`ge=0` constraints, and `applied_event_ids: tuple[str, ...] = ()`.

## Phase 2: State Machine Transitions

- [x] 2.1 Implement `open_escrow(principal_cents: int) -> EscrowLedger` in `src/escrow_fsm/transitions.py`, rejecting `bool` values and `principal_cents < 1` with `ValueError` and returning an initial `FUNDED` `EscrowLedger` (REQ-1, REQ-2, REQ-8).
- [x] 2.2 Implement focused transition helpers `_handle_freeze`, `_handle_unfreeze`, and `_handle_disbursement` (shared by `RELEASE` and `REFUND`) in `src/escrow_fsm/transitions.py` using exact integer arithmetic, state/amount guards, and `EscrowState.CLOSED` transition when `held_cents == 0` (REQ-5, REQ-6, REQ-7).
- [x] 2.3 Implement `apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger` in `src/escrow_fsm/transitions.py` with idempotent duplicate `event_id` return across all states (REQ-3), `CLOSED` ledger rejection for unseen `event_id` (REQ-4), table-driven `_ACTION_HANDLERS` dispatch, and `held_cents + released_cents + refunded_cents == principal_cents` invariant check (REQ-8).

## Phase 3: Batch Reconciliation

- [x] 3.1 Implement `replay_escrow_batch(principal_cents: int, events: tuple[EscrowEvent, ...]) -> EscrowLedger` in `src/escrow_fsm/reconciler.py`, initializing via `open_escrow` and sequentially applying each `EscrowEvent` via `apply_escrow_event` (REQ-9).

## Phase 4: Verification & Unit Tests

- [x] 4.1 Add `pytest` unit tests in `tests/test_escrow_fsm.py` for `open_escrow` valid initialization and `ValueError` rejection of `0`, negative, and `bool` principals (REQ-1, REQ-2).
- [x] 4.2 Add `pytest` unit tests in `tests/test_escrow_fsm.py` for partial/full `RELEASE` and `REFUND` transitions, automatic `CLOSED` transition at `held_cents == 0`, and exact cent conservation (REQ-7, REQ-8).
- [x] 4.3 Add `pytest` unit tests in `tests/test_escrow_fsm.py` for `FREEZE` and `UNFREEZE` transitions and rejection of non-zero `amount_cents` or invalid source states (REQ-5, REQ-6).
- [x] 4.4 Add `pytest` unit tests in `tests/test_escrow_fsm.py` for `RELEASE`/`REFUND` rejections while `FROZEN`, with `amount_cents == 0`, or with `amount_cents > held_cents` (REQ-7).
- [x] 4.5 Add `pytest` unit tests in `tests/test_escrow_fsm.py` for idempotent duplicate `event_id` handling across `FUNDED`, `FROZEN`, and `CLOSED` states, and `ValueError` on unseen `event_id` in `CLOSED` state (REQ-3, REQ-4).
- [x] 4.6 Add `pytest` unit tests in `tests/test_escrow_fsm.py` for `replay_escrow_batch` with duplicate events, freeze/unfreeze, and closing settlement, plus `extra="forbid"` model containment checks (REQ-9).
- [x] 4.7 Run `pytest` on `tests/test_escrow_fsm.py` and verify all tests pass.
