# Implementation Tasks: Escrow Finite State Machine (`escrow_fsm`)

## Phase 1: Data Contracts (`src/escrow_fsm/contracts.py`)

- [x] 1.1 Create `src/escrow_fsm/contracts.py` and define `EscrowState(StrEnum)` (`FUNDED = "funded"`, `FROZEN = "frozen"`, `CLOSED = "closed"`) and `ActionKind(StrEnum)` (`RELEASE = "release"`, `REFUND = "refund"`, `FREEZE = "freeze"`, `UNFREEZE = "unfreeze"`) (`REQ-01`, `REQ-02`).
- [x] 1.2 Define immutable `EscrowEvent(BaseModel)` with `ConfigDict(extra="forbid", frozen=True)`, `event_id: str = Field(min_length=1)`, `action: ActionKind`, and `amount_cents: StrictInt = Field(default=0, ge=0)` (`REQ-03`, `REQ-05`).
- [x] 1.3 Define immutable `EscrowLedger(BaseModel)` with `ConfigDict(extra="forbid", frozen=True)`, exact integer fields (`principal_cents: StrictInt = Field(gt=0)`, `held_cents: StrictInt = Field(ge=0)`, `released_cents: StrictInt = Field(ge=0)`, `refunded_cents: StrictInt = Field(ge=0)`), `state: EscrowState`, `applied_event_ids: tuple[str, ...] = ()`, and a `@model_validator(mode="after")` enforcing `held_cents + released_cents + refunded_cents == principal_cents` (`REQ-04`, `REQ-05`).

## Phase 2: State Transitions (`src/escrow_fsm/transitions.py`)

- [x] 2.1 Create `src/escrow_fsm/transitions.py` and implement `open_escrow(principal_cents: int) -> EscrowLedger` with strict integer validation (rejecting `bool`, `float`, and values `< 1` with `ValueError`), returning a `FUNDED` ledger with `held_cents == principal_cents`, zero disbursements, and `applied_event_ids == ()` (`REQ-06`, `REQ-07`).
- [x] 2.2 Implement cohesive pure transition handler functions `_handle_freeze`, `_handle_unfreeze`, `_handle_release`, and `_handle_refund` (with a shared disbursement validation helper) enforcing state preconditions, exact integer cent bounds (`amount_cents == 0` for freeze/unfreeze; `1 <= amount_cents <= held_cents` for release/refund), automatic transition to `EscrowState.CLOSED` when `held_cents == 0`, and non-mutating ledger construction (`REQ-10`, `REQ-11`, `REQ-12`, `REQ-13`, `REQ-14`).
- [x] 2.3 Define the `_ACTION_HANDLERS: dict[ActionKind, TransitionHandler]` lookup table and implement `apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger` enforcing idempotency first across all states (`FUNDED`, `FROZEN`, `CLOSED`), rejecting unseen events on `CLOSED` ledgers with `ValueError`, and dispatching via `_ACTION_HANDLERS` (`REQ-08`, `REQ-09`, `REQ-14`).

## Phase 3: Batch Reconciliation & Package Exports (`src/escrow_fsm/reconciler.py`, `src/escrow_fsm/__init__.py`)

- [x] 3.1 Create `src/escrow_fsm/reconciler.py` and implement `replay_escrow_batch(principal_cents: int, events: tuple[EscrowEvent, ...]) -> EscrowLedger`, initializing via `open_escrow(principal_cents)` and sequentially applying every event via `apply_escrow_event` without swallowing `ValueError` (`REQ-15`, `REQ-16`, `REQ-17`).
- [x] 3.2 Create `src/escrow_fsm/__init__.py` re-exporting `ActionKind`, `EscrowEvent`, `EscrowLedger`, `EscrowState`, `apply_escrow_event`, `open_escrow`, and `replay_escrow_batch` with an explicit `__all__` list.

## Phase 4: Unit Testing & Verification (`tests/test_escrow_fsm.py`)

- [x] 4.1 Create `tests/test_escrow_fsm.py` and add contract validation tests covering `EscrowState`/`ActionKind` values, `EscrowEvent` defaults, rejection of negative/float/bool amounts and empty `event_id`, `extra="forbid"`, `frozen=True` immutability, and `EscrowLedger` conservation-of-funds enforcement (`REQ-01`..`REQ-05`).
- [x] 4.2 Add `open_escrow` unit tests covering valid positive principals (`1`, `10_000`) and invalid values (`0`, `-1`, `-500`, `True`, `False`, `100.0`) raising `ValueError` (`REQ-06`, `REQ-07`).
- [x] 4.3 Add state-transition unit tests covering partial/full `RELEASE` and `REFUND` (including auto-close when `held_cents == 0`), `FREEZE`/`UNFREEZE` round-trips, input ledger immutability, and `ValueError` on all invalid states or out-of-bounds amounts (`REQ-09`..`REQ-14`).
- [x] 4.4 Add idempotency unit tests verifying that re-applying an existing `event_id` returns the ledger unchanged in `FUNDED`, `FROZEN`, and `CLOSED` states (`REQ-08`).
- [x] 4.5 Add `replay_escrow_batch` unit tests covering empty event tuples `()`, mixed sequences with duplicates before and after close, and `ValueError` propagation when an invalid event occurs mid-batch (`REQ-15`, `REQ-16`, `REQ-17`).
- [x] 4.6 Run `pytest` on `tests/test_escrow_fsm.py` and verify all tests pass cleanly with full requirement coverage.
