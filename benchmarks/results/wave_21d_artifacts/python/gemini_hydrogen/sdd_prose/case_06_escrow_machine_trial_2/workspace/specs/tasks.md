# Implementation Tasks (`tasks.md`)

## 1. Data Contracts & Enums (`src/escrow_fsm/contracts.py`)

- [x] 1.1 Create `src/escrow_fsm/contracts.py` with `EscrowState(StrEnum)` (`FUNDED`, `FROZEN`, `CLOSED`) and `ActionKind(StrEnum)` (`RELEASE`, `REFUND`, `FREEZE`, `UNFREEZE`).
- [x] 1.2 Implement immutable `EscrowEvent(BaseModel)` with `ConfigDict(extra="forbid", frozen=True)`, `event_id: str`, `action: ActionKind`, and `amount_cents: int = Field(default=0, ge=0)` (REQ-1).
- [x] 1.3 Implement immutable `EscrowLedger(BaseModel)` with `ConfigDict(extra="forbid", frozen=True)`, `principal_cents: int = Field(gt=0)`, `held_cents: int = Field(ge=0)`, `released_cents: int = Field(ge=0)`, `refunded_cents: int = Field(ge=0)`, `state: EscrowState`, and `applied_event_ids: tuple[str, ...] = ()` (REQ-1).

## 2. Escrow FSM Transitions (`src/escrow_fsm/transitions.py`)

- [x] 2.1 Implement `open_escrow(principal_cents: int) -> EscrowLedger` validating `principal_cents` is an integer `>= 1` (rejecting `bool`, non-`int`, and `< 1` with `ValueError`) and returning a `FUNDED` `EscrowLedger` (REQ-2).
- [x] 2.2 Implement shared helper `_apply_state_toggle` and `_apply_freeze` / `_apply_unfreeze` handlers enforcing `FUNDED -> FROZEN` and `FROZEN -> FUNDED` transitions with `amount_cents == 0` (REQ-5, REQ-6).
- [x] 2.3 Implement shared helper `_apply_disbursement` and `_apply_release` / `_apply_refund` handlers enforcing `state == EscrowState.FUNDED`, `1 <= amount_cents <= held_cents`, exact integer cent conservation, and transition to `EscrowState.CLOSED` if and only if `held_cents == 0` (REQ-7).
- [x] 2.4 Implement table-driven `_ACTION_HANDLERS` lookup and `apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger` with idempotency check across all states (`FUNDED`, `FROZEN`, `CLOSED`) and `CLOSED` state guard for unseen `event_id` (REQ-3, REQ-4).

## 3. Batch Reconciler (`src/escrow_fsm/reconciler.py`)

- [x] 3.1 Implement `replay_escrow_batch(principal_cents: int, events: tuple[EscrowEvent, ...]) -> EscrowLedger` initializing via `open_escrow(principal_cents)` and sequentially applying each event via `apply_escrow_event` (REQ-8).

## 4. Unit Tests & Verification (`tests/test_escrow_fsm.py`)

- [x] 4.1 Add `pytest` tests for `EscrowEvent` and `EscrowLedger` validation (`ValidationError` on negative cents, invalid `action`, non-positive `principal_cents`, and extra fields) (REQ-1).
- [x] 4.2 Add `pytest` tests for `open_escrow` valid opening and `ValueError` on `0`, negative, and boolean/non-integer principals (REQ-2).
- [x] 4.3 Add `pytest` tests for idempotent duplicate `event_id` handling in `FUNDED`, `FROZEN`, and `CLOSED` states, and `ValueError` on unseen `event_id` in `CLOSED` state (REQ-3, REQ-4).
- [x] 4.4 Add `pytest` tests for `FREEZE` and `UNFREEZE` transitions, including `ValueError` on invalid state or non-zero `amount_cents` (REQ-5, REQ-6).
- [x] 4.5 Add `pytest` tests for partial and full `RELEASE` / `REFUND` disbursements, principal conservation, automatic `CLOSED` transition at `held_cents == 0`, and `ValueError` on zero, over-held, or `FROZEN` disbursements (REQ-7).
- [x] 4.6 Add `pytest` tests for `replay_escrow_batch` covering mixed transitions with duplicate `event_id` replay and `ValueError` propagation on invalid events (REQ-8).
- [x] 4.7 Run `pytest` across `tests/test_escrow_fsm.py` and verify all tests pass.
