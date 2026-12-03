# tasks.md
# Implementation & Verification Tasks: Escrow Finite-State Machine (`escrow_fsm`)

## Phase 1: Package & Data Contracts (`src/escrow_fsm/contracts.py`)

- [x] 1.1 Create `src/escrow_fsm/__init__.py` (if absent) to mark `escrow_fsm` as an importable Python 3.14 package.
- [x] 1.2 Implement `EscrowState(StrEnum)` (`FUNDED = "funded"`, `FROZEN = "frozen"`, `CLOSED = "closed"`) and `ActionKind(StrEnum)` (`RELEASE = "release"`, `REFUND = "refund"`, `FREEZE = "freeze"`, `UNFREEZE = "unfreeze"`) in `src/escrow_fsm/contracts.py`.
- [x] 1.3 Implement frozen, strict `EscrowEvent(BaseModel)` and `EscrowLedger(BaseModel)` with `ConfigDict(extra="forbid", frozen=True)` and exact integer field constraints (`amount_cents: int = Field(default=0, ge=0)`, `principal_cents: int = Field(gt=0)`, `held_cents`/`released_cents`/`refunded_cents` `ge=0`, `applied_event_ids: tuple[str, ...] = ()`) in `src/escrow_fsm/contracts.py` (REQ-01, REQ-02).

## Phase 2: Transition Engine (`src/escrow_fsm/transitions.py`)

- [x] 2.1 Implement `open_escrow(principal_cents: int) -> EscrowLedger` in `src/escrow_fsm/transitions.py`, enforcing `type(principal_cents) is int and principal_cents >= 1` (rejecting `bool`, `float`, and non-positive integers with a descriptive `ValueError`) and returning an initialized `FUNDED` `EscrowLedger` (REQ-03, REQ-04).
- [x] 2.2 Implement cohesive helper `_apply_state_toggle(ledger, event, *, required_state, target_state) -> EscrowLedger` in `src/escrow_fsm/transitions.py` to guard state and `event.amount_cents == 0` for `FREEZE` and `UNFREEZE` transitions, returning a new `EscrowLedger` via `model_copy` (REQ-07, REQ-08).
- [x] 2.3 Implement cohesive helper `_apply_settlement(ledger, event, *, target_field) -> EscrowLedger` in `src/escrow_fsm/transitions.py` to guard `EscrowState.FUNDED` and `1 <= event.amount_cents <= ledger.held_cents`, update `held_cents` and `released_cents`/`refunded_cents` using exact integer arithmetic, and transition to `EscrowState.CLOSED` iff `new_held == 0` (REQ-02, REQ-09).
- [x] 2.4 Implement table-driven `_ACTION_HANDLERS` lookup mapping `ActionKind` to `_apply_state_toggle` and `_apply_settlement`, and implement `apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger` with idempotent duplicate `event_id` return in any state and `CLOSED`-state rejection for unseen `event_id` (REQ-05, REQ-06, REQ-07, REQ-08, REQ-09).

## Phase 3: Batch Reconciler (`src/escrow_fsm/reconciler.py`)

- [x] 3.1 Implement `replay_escrow_batch(principal_cents: int, events: tuple[EscrowEvent, ...]) -> EscrowLedger` in `src/escrow_fsm/reconciler.py` by initializing via `open_escrow(principal_cents)` and boundedly applying each event via `apply_escrow_event`, propagating any `ValueError` (REQ-10).

## Phase 4: Unit Tests & Verification (`tests/test_escrow_fsm.py`)

- [x] 4.1 Add contract validation tests in `tests/test_escrow_fsm.py` verifying `ValidationError` on unexpected extra fields, negative `amount_cents`, non-positive `principal_cents`, and immutability of `EscrowEvent` and `EscrowLedger` (REQ-01).
- [x] 4.2 Add `open_escrow` tests in `tests/test_escrow_fsm.py` verifying valid initialization (`10_000`) and `ValueError` on `0`, `-500`, `True`, and `10.5` (REQ-03, REQ-04).
- [x] 4.3 Add settlement and cent-conservation tests in `tests/test_escrow_fsm.py` covering partial `RELEASE`, partial `REFUND`, final `RELEASE` closing at `held_cents == 0`, and rejection of `amount_cents == 0` or `amount_cents > held_cents` (REQ-02, REQ-09).
- [x] 4.4 Add `FREEZE`/`UNFREEZE` lifecycle and guard tests in `tests/test_escrow_fsm.py`, verifying `FUNDED -> FROZEN -> FUNDED`, rejection of `RELEASE`/`REFUND` while `FROZEN`, and rejection of non-zero `amount_cents` or invalid source states (REQ-07, REQ-08).
- [x] 4.5 Add idempotency and `CLOSED`-state protection tests in `tests/test_escrow_fsm.py` verifying duplicate `event_id` returns the exact `EscrowLedger` unchanged in `FUNDED`, `FROZEN`, and `CLOSED` states, and unseen `event_id` in `CLOSED` raises `ValueError` (REQ-05, REQ-06).
- [x] 4.6 Add `replay_escrow_batch` tests in `tests/test_escrow_fsm.py` covering deterministic replay with duplicate events and full settlement, as well as `ValueError` propagation on invalid sequences (REQ-10).
- [x] 4.7 Run `pytest` on `tests/test_escrow_fsm.py` to confirm all tests pass without skipped or relaxed assertions.
