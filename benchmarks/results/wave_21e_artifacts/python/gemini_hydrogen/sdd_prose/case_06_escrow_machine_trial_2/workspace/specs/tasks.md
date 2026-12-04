# tasks.md
# Implementation Tasks: Escrow Finite State Machine (`escrow_fsm`)

## Phase 1: Package Setup & Data Contracts (`src/escrow_fsm/contracts.py`)

- [x] 1.1 Create package structure (`src/escrow_fsm/__init__.py`) and define `EscrowState` (`FUNDED`, `FROZEN`, `CLOSED`) and `ActionKind` (`RELEASE`, `REFUND`, `FREEZE`, `UNFREEZE`) as `enum.StrEnum` in `src/escrow_fsm/contracts.py`.
- [x] 1.2 Implement `EscrowEvent` as a frozen `pydantic.BaseModel` with `ConfigDict(extra="forbid", frozen=True)`, `event_id: StrictStr` (`min_length=1`), `action: ActionKind`, and `amount_cents: StrictInt` (`default=0`, `ge=0`) (REQ-01).
- [x] 1.3 Implement `EscrowLedger` as a frozen `pydantic.BaseModel` with `ConfigDict(extra="forbid", frozen=True)`, `principal_cents: StrictInt` (`gt=0`), `held_cents: StrictInt` (`ge=0`), `released_cents: StrictInt` (`ge=0`), `refunded_cents: StrictInt` (`ge=0`), `state: EscrowState`, `applied_event_ids: tuple[StrictStr, ...] = ()`, and `@model_validator(mode="after")` `_validate_conservation` enforcing `held_cents + released_cents + refunded_cents == principal_cents` (REQ-02).

## Phase 2: FSM Transition Engine (`src/escrow_fsm/transitions.py`)

- [x] 2.1 Implement `open_escrow(principal_cents: int) -> EscrowLedger` in `src/escrow_fsm/transitions.py`, validating that `principal_cents` is a true `int` (rejecting `bool` and `float`) and `>= 1`, raising a descriptive `ValueError` otherwise, and returning an initialized `FUNDED` `EscrowLedger` (REQ-03, REQ-04).
- [x] 2.2 Implement shared transition helpers `_apply_state_toggle` (validating `amount_cents == 0` and toggling state) and `_apply_payout` (validating `1 <= amount_cents <= ledger.held_cents`, updating `held_cents` and `released_cents`/`refunded_cents`, and setting `state = EscrowState.CLOSED` iff `new_held == 0`) in `src/escrow_fsm/transitions.py`.
- [x] 2.3 Define the `_TRANSITION_HANDLERS` lookup table mapping `(EscrowState, ActionKind)` pairs `(FUNDED, FREEZE)`, `(FROZEN, UNFREEZE)`, `(FUNDED, RELEASE)`, and `(FUNDED, REFUND)` to their handlers, and implement `apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger` with idempotency check (`event.event_id in ledger.applied_event_ids`), `CLOSED` state guard, and table-driven dispatch raising `ValueError` on invalid transitions (REQ-05 through REQ-12).

## Phase 3: Batch Reconciler (`src/escrow_fsm/reconciler.py`)

- [x] 3.1 Implement `replay_escrow_batch(principal_cents: int, events: tuple[EscrowEvent, ...]) -> EscrowLedger` in `src/escrow_fsm/reconciler.py` by initializing with `open_escrow(principal_cents)` and sequentially applying each event via `apply_escrow_event` (REQ-13).

## Phase 4: Unit Tests & Verification (`tests/test_escrow_fsm.py`)

- [x] 4.1 Add unit tests in `tests/test_escrow_fsm.py` for `EscrowEvent` and `EscrowLedger` validation (rejecting extra fields, empty `event_id`, negative/`float`/`bool` `amount_cents`, non-positive `principal_cents`, and conservation invariant violations) (REQ-01, REQ-02).
- [x] 4.2 Add unit tests in `tests/test_escrow_fsm.py` for `open_escrow` covering valid initialization and `ValueError` on `0`, negative integers, `bool`, and `float` inputs (REQ-03, REQ-04).
- [x] 4.3 Add unit tests in `tests/test_escrow_fsm.py` for `apply_escrow_event` covering idempotent duplicate `event_id` handling across `FUNDED`, `FROZEN`, and `CLOSED` states, and `ValueError` when an unseen `event_id` is applied to a `CLOSED` ledger (REQ-05, REQ-06).
- [x] 4.4 Add unit tests in `tests/test_escrow_fsm.py` for `FREEZE`/`UNFREEZE` transitions and error cases (non-zero `amount_cents`, `FREEZE` when not `FUNDED`, `UNFREEZE` when not `FROZEN`) (REQ-07, REQ-08, REQ-09, REQ-10).
- [x] 4.5 Add unit tests in `tests/test_escrow_fsm.py` for `RELEASE`/`REFUND` partial payouts, full payouts auto-transitioning to `CLOSED`, and `ValueError` on `amount_cents < 1`, `amount_cents > held_cents`, or non-`FUNDED` states (REQ-11, REQ-12).
- [x] 4.6 Add unit tests in `tests/test_escrow_fsm.py` for `replay_escrow_batch` covering mixed event sequences with duplicate `event_id`s, exact integer cent conservation, and error propagation on invalid batches (REQ-13).
- [x] 4.7 Run `pytest` against `tests/test_escrow_fsm.py` and verify all tests pass without errors or skipped cases.