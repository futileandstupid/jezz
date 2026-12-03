# Implementation Tasks: Escrow Finite State Machine (`escrow_fsm`)

## Phase 1: Domain Contracts (`src/escrow_fsm/contracts.py`)

- [x] 1.1 Define `EscrowState(StrEnum)` (`FUNDED = "funded"`, `FROZEN = "frozen"`, `CLOSED = "closed"`) and `ActionKind(StrEnum)` (`RELEASE = "release"`, `REFUND = "refund"`, `FREEZE = "freeze"`, `UNFREEZE = "unfreeze"`) in `src/escrow_fsm/contracts.py` (REQ-01, REQ-02).
- [x] 1.2 Define immutable `EscrowEvent(BaseModel)` with `ConfigDict(extra="forbid", frozen=True)`, `event_id: str = Field(min_length=1)`, `action: ActionKind`, and `amount_cents: int = Field(default=0, ge=0)` in `src/escrow_fsm/contracts.py` (REQ-03).
- [x] 1.3 Define immutable `EscrowLedger(BaseModel)` with `ConfigDict(extra="forbid", frozen=True)`, `principal_cents: int = Field(gt=0)`, `held_cents: int = Field(ge=0)`, `released_cents: int = Field(ge=0)`, `refunded_cents: int = Field(ge=0)`, `state: EscrowState`, and `applied_event_ids: tuple[str, ...] = ()` in `src/escrow_fsm/contracts.py` (REQ-04).

## Phase 2: FSM Transitions (`src/escrow_fsm/transitions.py`)

- [x] 2.1 Implement `open_escrow(principal_cents: int) -> EscrowLedger` validating `isinstance(principal_cents, int) and not isinstance(principal_cents, bool)` and `principal_cents >= 1` (raising descriptive `ValueError` otherwise), returning a `FUNDED` `EscrowLedger` with `held_cents=principal_cents`, zero released/refunded cents, and `applied_event_ids=()` (REQ-05, REQ-06).
- [x] 2.2 Implement private helper `_apply_status_toggle(ledger: EscrowLedger, event: EscrowEvent, expected_state: EscrowState, target_state: EscrowState) -> EscrowLedger` enforcing `ledger.state == expected_state` and `event.amount_cents == 0`, returning a new `EscrowLedger` with updated `state` and `event.event_id` appended to `applied_event_ids` (REQ-09, REQ-10, REQ-11, REQ-12).
- [x] 2.3 Implement private helper `_apply_fund_movement(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger` for `ActionKind.RELEASE` and `ActionKind.REFUND`, enforcing `ledger.state == EscrowState.FUNDED` and `1 <= event.amount_cents <= ledger.held_cents`, updating balances with exact integer arithmetic, transitioning to `EscrowState.CLOSED` iff `new_held == 0`, and appending `event.event_id` to `applied_event_ids` (REQ-13, REQ-14, REQ-15, REQ-17).
- [x] 2.4 Implement `_ACTION_HANDLERS` dispatch table and `apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger` with early-return idempotency when `event.event_id in ledger.applied_event_ids` across all states and a `ValueError` guard when `ledger.state == EscrowState.CLOSED` for unseen `event_id` (REQ-07, REQ-08).

## Phase 3: Batch Reconciliation (`src/escrow_fsm/reconciler.py`)

- [x] 3.1 Implement `replay_escrow_batch(principal_cents: int, events: tuple[EscrowEvent, ...]) -> EscrowLedger` initializing via `open_escrow(principal_cents)` and sequentially applying every event in `events` via `apply_escrow_event`, propagating any `ValueError` without swallowing errors (REQ-16, REQ-17).

## Phase 4: Unit Tests & Verification (`tests/test_escrow_fsm.py`)

- [x] 4.1 Write `pytest` tests for `src/escrow_fsm/contracts.py` verifying `EscrowState` and `ActionKind` string values, default field values, `extra="forbid"` rejection of unexpected fields, and validation errors for empty `event_id`, negative `amount_cents`, and non-positive `principal_cents` (REQ-01..04).
- [x] 4.2 Write `pytest` tests for `open_escrow` verifying valid `FUNDED` initialization and `ValueError` on `0`, negative integers, and `bool` inputs (REQ-05..06).
- [x] 4.3 Write `pytest` tests for `apply_escrow_event` idempotency in `FUNDED`, `FROZEN`, and `CLOSED` states, and `ValueError` when an unseen `event_id` is applied to a `CLOSED` ledger (REQ-07..08).
- [x] 4.4 Write `pytest` tests for `FREEZE` and `UNFREEZE` transitions verifying `FUNDED -> FROZEN -> FUNDED` state changes, balance preservation, and `ValueError` on wrong state or non-zero `amount_cents` (REQ-09..12).
- [x] 4.5 Write `pytest` tests for `RELEASE` and `REFUND` transitions verifying partial movements stay `FUNDED`, exact remaining balance movements transition to `CLOSED`, integer-cent conservation holds, and `ValueError` is raised on `FROZEN` state, `amount_cents < 1`, or `amount_cents > held_cents` (REQ-13..15, REQ-17).
- [x] 4.6 Write `pytest` tests for `replay_escrow_batch` verifying full replay with duplicate `event_id`, `FREEZE`/`UNFREEZE`, partial `RELEASE`, and final `REFUND` produces a `CLOSED` ledger conserving `held_cents + released_cents + refunded_cents == principal_cents` with deduplicated `applied_event_ids`, and verifying `ValueError` propagation on invalid batch events (REQ-16..17).
- [x] 4.7 Execute `pytest tests/test_escrow_fsm.py` and confirm all unit tests pass without skipped or failed assertions.
