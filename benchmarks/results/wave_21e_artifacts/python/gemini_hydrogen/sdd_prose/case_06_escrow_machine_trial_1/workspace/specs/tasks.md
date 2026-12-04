# tasks.md
# Implementation Tasks: Escrow Finite-State Machine (`escrow_fsm`)

## Phase 1: Domain Contracts (`src/escrow_fsm/contracts.py`)

- [x] 1.1 Create `src/escrow_fsm/contracts.py` and define `EscrowState(StrEnum)` (`FUNDED`, `FROZEN`, `CLOSED`) and `ActionKind(StrEnum)` (`RELEASE`, `REFUND`, `FREEZE`, `UNFREEZE`).
- [x] 1.2 Implement immutable `EscrowEvent(BaseModel)` with `ConfigDict(extra="forbid", frozen=True)`, `event_id: str`, `action: ActionKind`, and `amount_cents: int = Field(default=0, ge=0)` (rejecting `bool` inputs).
- [x] 1.3 Implement immutable `EscrowLedger(BaseModel)` with `ConfigDict(extra="forbid", frozen=True)`, `principal_cents: int = Field(gt=0)`, `held_cents: int = Field(ge=0)`, `released_cents: int = Field(ge=0)`, `refunded_cents: int = Field(ge=0)`, `state: EscrowState`, `applied_event_ids: tuple[str, ...] = ()`, and `_validate_cent_conservation` `@model_validator(mode="after")` enforcing `REQ-09`.

## Phase 2: FSM Transitions (`src/escrow_fsm/transitions.py`)

- [x] 2.1 Implement `open_escrow(principal_cents: int) -> EscrowLedger` in `src/escrow_fsm/transitions.py` validating non-bool integer `principal_cents >= 1` (`REQ-01`, `REQ-02`).
- [x] 2.2 Implement shared control-transition helper `_apply_state_toggle` and handlers `_handle_freeze` and `_handle_unfreeze` enforcing source state and `amount_cents == 0` (`REQ-05`, `REQ-06`).
- [x] 2.3 Implement shared disbursement helper `_apply_disbursement` and handlers `_handle_release` and `_handle_refund` enforcing `EscrowState.FUNDED`, `1 <= amount_cents <= held_cents`, exact integer arithmetic, and automatic transition to `EscrowState.CLOSED` when `held_cents == 0` (`REQ-07`, `REQ-08`, `REQ-09`).
- [x] 2.4 Implement lookup table `_ACTION_HANDLERS` and `apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger` with idempotency check (`REQ-03`) ordered before the `EscrowState.CLOSED` guard (`REQ-04`).

## Phase 3: Batch Reconciler (`src/escrow_fsm/reconciler.py`)

- [x] 3.1 Implement `replay_escrow_batch(principal_cents: int, events: tuple[EscrowEvent, ...]) -> EscrowLedger` in `src/escrow_fsm/reconciler.py` composing `open_escrow` and sequential `apply_escrow_event` (`REQ-10`).

## Phase 4: Unit Tests & Verification (`tests/test_escrow_fsm.py`)

- [x] 4.1 Write `pytest` tests for `open_escrow` covering valid positive principals and `ValueError` on `0`, negative integers, and `bool` inputs (`REQ-01`, `REQ-02`).
- [x] 4.2 Write `pytest` tests for `EscrowEvent` and `EscrowLedger` strictness: `extra="forbid"`, immutability, negative `amount_cents` rejection, and cent-conservation `ValidationError` on mismatched ledger balances (`REQ-09`).
- [x] 4.3 Write `pytest` tests for `RELEASE` and `REFUND` covering partial disbursements, full disbursement auto-closing to `CLOSED`, and `ValueError` on `amount_cents == 0`, `amount_cents > held_cents`, or non-`FUNDED` states (`REQ-07`, `REQ-08`).
- [x] 4.4 Write `pytest` tests for `FREEZE` and `UNFREEZE` covering `FUNDED -> FROZEN -> FUNDED` with preserved balances, non-zero amount rejection, and wrong-state rejection (`REQ-05`, `REQ-06`).
- [x] 4.5 Write `pytest` tests for idempotency (`event_id` already in `applied_event_ids` returns unchanged `ledger` in `FUNDED`, `FROZEN`, and `CLOSED`) and unseen `event_id` rejection when `CLOSED` (`REQ-03`, `REQ-04`).
- [x] 4.6 Write `pytest` tests for `replay_escrow_batch` covering empty event tuples, mixed action sequences with duplicate `event_id`s, and `ValueError` propagation (`REQ-10`).
- [x] 4.7 Execute `pytest tests/test_escrow_fsm.py` and verify all tests pass.
