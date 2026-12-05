# tasks.md
# Implementation & Verification Tasks: Escrow Finite State Machine (`escrow_fsm`)

## Phase 1: Package Setup & Data Contracts

- [ ] 1.1 Initialize the `src/escrow_fsm/` package (`src/escrow_fsm/__init__.py`) and `tests/` directory structure targeting Python 3.14.
- [ ] 1.2 Implement `EscrowState` (`FUNDED`, `FROZEN`, `CLOSED`) and `ActionKind` (`RELEASE`, `REFUND`, `FREEZE`, `UNFREEZE`) as `enum.StrEnum` in `src/escrow_fsm/contracts.py`.
- [ ] 1.3 Implement frozen `EscrowEvent` (`ConfigDict(extra="forbid", frozen=True)`) in `src/escrow_fsm/contracts.py` with `event_id: str`, `action: ActionKind`, `amount_cents: int = Field(default=0, ge=0)`, and `_validate_event_id` rejecting empty or whitespace-only strings (REQ-02, REQ-03).
- [ ] 1.4 Implement frozen `EscrowLedger` (`ConfigDict(extra="forbid", frozen=True)`) in `src/escrow_fsm/contracts.py` with `principal_cents: int = Field(gt=0)`, `held_cents: int = Field(ge=0)`, `released_cents: int = Field(ge=0)`, `refunded_cents: int = Field(ge=0)`, `state: EscrowState`, `applied_event_ids: tuple[str, ...] = ()`, and `_validate_conservation_invariant` enforcing `held_cents + released_cents + refunded_cents == principal_cents` (REQ-01, REQ-02).

## Phase 2: Pure State Transitions

- [ ] 2.1 Implement `open_escrow(principal_cents: int) -> EscrowLedger` in `src/escrow_fsm/transitions.py`, rejecting `bool` or `principal_cents < 1` with `ValueError` and returning a `FUNDED` ledger with full `held_cents` and zeroed disbursed balances (REQ-04, REQ-05).
- [ ] 2.2 Implement `_handle_freeze` and `_handle_unfreeze` in `src/escrow_fsm/transitions.py` enforcing `FUNDED -> FROZEN` and `FROZEN -> FUNDED` transitions with `event.amount_cents == 0` and appending `event.event_id` to `applied_event_ids` (REQ-08, REQ-09).
- [ ] 2.3 Implement shared disbursement helper `_apply_disbursement(ledger: EscrowLedger, event: EscrowEvent, *, is_release: bool) -> EscrowLedger` along with `_handle_release` and `_handle_refund` in `src/escrow_fsm/transitions.py`, enforcing `ledger.state == EscrowState.FUNDED`, `1 <= event.amount_cents <= ledger.held_cents`, exact integer cent updates, and automatic transition to `EscrowState.CLOSED` when `held_cents == 0` (REQ-10, REQ-11).
- [ ] 2.4 Implement `apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger` and the `_ACTION_HANDLERS` lookup table in `src/escrow_fsm/transitions.py`, ensuring idempotent return of `ledger` when `event.event_id in ledger.applied_event_ids` in any state and raising `ValueError` for unseen events on `EscrowState.CLOSED` (REQ-06, REQ-07).

## Phase 3: Batch Reconciliation

- [ ] 3.1 Implement `replay_escrow_batch(principal_cents: int, events: tuple[EscrowEvent, ...]) -> EscrowLedger` in `src/escrow_fsm/reconciler.py`, opening the escrow via `open_escrow(principal_cents)` and sequentially applying `events` via `apply_escrow_event` with fail-fast `ValueError` propagation (REQ-12).

## Phase 4: Unit & Acceptance Testing

- [ ] 4.1 Add contract and invariant tests in `tests/test_escrow_fsm.py` verifying `extra="forbid"`, immutability (`frozen=True`), non-empty/non-whitespace `event_id`, positive `principal_cents`, non-negative `amount_cents`/balances, and conservation invariant enforcement (REQ-01, REQ-02, REQ-03).
- [ ] 4.2 Add `open_escrow` tests in `tests/test_escrow_fsm.py` covering valid initialization (`principal_cents=10000`) and `ValueError` on `0`, `-50`, and `bool` inputs (REQ-04, REQ-05).
- [ ] 4.3 Add transition tests in `tests/test_escrow_fsm.py` covering partial/full `RELEASE` and `REFUND` (including automatic `CLOSED` transition), over-disbursement and zero-amount rejections, and `FREEZE`/`UNFREEZE` lifecycle and error cases (REQ-08, REQ-09, REQ-10, REQ-11).
- [ ] 4.4 Add idempotency and terminal-state tests in `tests/test_escrow_fsm.py` verifying duplicate `event_id` handling in `FUNDED`, `FROZEN`, and `CLOSED` states and `ValueError` on unseen events in `CLOSED` state (REQ-06, REQ-07).
- [ ] 4.5 Add `replay_escrow_batch` tests in `tests/test_escrow_fsm.py` covering empty batches, mixed `RELEASE`/`FREEZE`/`UNFREEZE`/`REFUND` sequences with duplicates, and invalid event propagation (REQ-12).
- [ ] 4.6 Run `pytest` on `tests/test_escrow_fsm.py` and confirm all unit and acceptance scenario tests pass.
