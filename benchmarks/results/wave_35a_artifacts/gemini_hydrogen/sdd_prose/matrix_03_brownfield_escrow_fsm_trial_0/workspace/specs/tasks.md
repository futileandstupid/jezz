# tasks.md
# Implementation Tasks: Deterministic Escrow Finite-State Machine (`escrow_fsm`)

## Phase 1: Contracts & Domain Models (`src/escrow_fsm/contracts.py`)

- [x] 1.1 Define `EscrowState(StrEnum)` (`FUNDED = "funded"`, `FROZEN = "frozen"`, `CLOSED = "closed"`) and `ActionKind(StrEnum)` (`RELEASE = "release"`, `REFUND = "refund"`, `FREEZE = "freeze"`, `UNFREEZE = "unfreeze"`) in `src/escrow_fsm/contracts.py` (`REQ-01`).
- [x] 1.2 Implement `EscrowEvent(BaseModel)` in `src/escrow_fsm/contracts.py` with `ConfigDict(extra="forbid", frozen=True)`, `event_id: str = Field(min_length=1)`, `action: ActionKind`, and `amount_cents: int = Field(default=0, ge=0)` (`REQ-02`).
- [x] 1.3 Implement `EscrowLedger(BaseModel)` in `src/escrow_fsm/contracts.py` with `ConfigDict(extra="forbid", frozen=True)`, `principal_cents: int = Field(gt=0)`, `held_cents: int = Field(ge=0)`, `released_cents: int = Field(ge=0)`, `refunded_cents: int = Field(ge=0)`, `state: EscrowState`, and `applied_event_ids: tuple[str, ...] = ()` (`REQ-03`).

## Phase 2: State Transitions (`src/escrow_fsm/transitions.py`)

- [x] 2.1 Implement `open_escrow(principal_cents: int) -> EscrowLedger` in `src/escrow_fsm/transitions.py`, rejecting `bool`, non-`int`, and `principal_cents < 1` with a descriptive `ValueError`, and returning an initialized `FUNDED` `EscrowLedger` (`REQ-04`, `REQ-05`).
- [x] 2.2 Implement `_handle_freeze` and `_handle_unfreeze` helpers in `src/escrow_fsm/transitions.py` enforcing `EscrowState.FUNDED` / `EscrowState.FROZEN` preconditions and `event.amount_cents == 0`, raising descriptive `ValueError` on violations (`REQ-08`, `REQ-09`).
- [x] 2.3 Implement shared `_apply_disbursement` helper along with `_handle_release` and `_handle_refund` in `src/escrow_fsm/transitions.py` enforcing `EscrowState.FUNDED`, `1 <= event.amount_cents <= ledger.held_cents`, exact integer cent conservation, and transition to `EscrowState.CLOSED` iff `new_held == 0` (`REQ-10`, `REQ-11`, `REQ-12`).
- [x] 2.4 Implement `apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger` in `src/escrow_fsm/transitions.py` with early idempotency return for `event.event_id in ledger.applied_event_ids`, `EscrowState.CLOSED` rejection for unseen events, and `_TRANSITION_HANDLERS` lookup-table dispatch keyed by `ActionKind` (removing any `legacy_apply` or `except Exception: pass` blocks) (`REQ-06`, `REQ-07`, `REQ-12`).

## Phase 3: Batch Reconciliation (`src/escrow_fsm/reconciler.py`)

- [x] 3.1 Implement `replay_escrow_batch(principal_cents: int, events: tuple[EscrowEvent, ...]) -> EscrowLedger` in `src/escrow_fsm/reconciler.py` by initializing with `open_escrow(principal_cents)` and sequentially folding `events` through `apply_escrow_event` without swallowing `ValueError` (`REQ-13`).

## Phase 4: Unit Testing & Verification (`tests/test_escrow_fsm.py`)

- [x] 4.1 Add contract validation tests in `tests/test_escrow_fsm.py` verifying `EscrowState` and `ActionKind` values, `extra="forbid"` rejection, `frozen=True` immutability, empty `event_id` rejection, negative `amount_cents` rejection, and non-positive `principal_cents` rejection (`REQ-01`, `REQ-02`, `REQ-03`).
- [x] 4.2 Add `open_escrow` tests in `tests/test_escrow_fsm.py` covering valid positive `principal_cents` initialization and `ValueError` on `0`, `-500`, `True`, `False`, `10.5`, and `"100"` (`REQ-04`, `REQ-05`).
- [x] 4.3 Add transition lifecycle and cent-conservation tests in `tests/test_escrow_fsm.py` covering partial release + full refund closing escrow, immediate full release, immediate full refund, and `FREEZE`/`UNFREEZE` round-trips while asserting `principal_cents == held_cents + released_cents + refunded_cents` after every step (`REQ-08`, `REQ-09`, `REQ-10`, `REQ-11`, `REQ-12`).
- [x] 4.4 Add illegal-transition and idempotency tests in `tests/test_escrow_fsm.py` covering release/refund while `FROZEN`, duplicate `FREEZE`/`UNFREEZE`, non-zero `FREEZE`/`UNFREEZE` amounts, zero or over-balance `RELEASE`/`REFUND` amounts, unseen events in `CLOSED` state, and idempotent replay of duplicate `event_id`s in `FUNDED`, `FROZEN`, and `CLOSED` states (`REQ-06`, `REQ-07`, `REQ-08`, `REQ-09`, `REQ-10`, `REQ-11`).
- [x] 4.5 Add `replay_escrow_batch` tests in `tests/test_escrow_fsm.py` covering empty event tuples, mixed valid and duplicate events, and `ValueError` propagation for invalid principal or invalid unseen events, then run `pytest` to confirm all tests pass (`REQ-13`).
