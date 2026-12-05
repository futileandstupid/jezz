# Tasks: Escrow Finite State Machine (`escrow_fsm`)

## Phase 1: Data Contracts (`src/escrow_fsm/contracts.py`)

- [x] 1.1 Create `src/escrow_fsm/contracts.py` defining `EscrowState` (`FUNDED`, `FROZEN`, `CLOSED`) and `ActionKind` (`RELEASE`, `REFUND`, `FREEZE`, `UNFREEZE`) as `enum.StrEnum` subclasses with exact lowercase string values.
- [x] 1.2 Implement immutable Pydantic v2 model `EscrowEvent` in `src/escrow_fsm/contracts.py` with `ConfigDict(extra="forbid", frozen=True)`, non-empty/non-whitespace `event_id` validator, `action: ActionKind`, and strict integer `amount_cents: int = Field(default=0, ge=0, strict=True)` (REQ-01).
- [x] 1.3 Implement immutable Pydantic v2 model `EscrowLedger` in `src/escrow_fsm/contracts.py` with `ConfigDict(extra="forbid", frozen=True)`, strict integer cent fields (`principal_cents > 0`, `held_cents >= 0`, `released_cents >= 0`, `refunded_cents >= 0`), `state: EscrowState`, `applied_event_ids: tuple[str, ...] = ()`, and a post-validation `@model_validator(mode="after")` enforcing cent conservation (`held_cents + released_cents + refunded_cents == principal_cents`) and state consistency (`state == EscrowState.CLOSED` if and only if `held_cents == 0`) (REQ-02).

## Phase 2: State Machine Engine (`src/escrow_fsm/transitions.py`)

- [x] 2.1 Implement `open_escrow(principal_cents: int) -> EscrowLedger` in `src/escrow_fsm/transitions.py`, rejecting `bool`, non-`int` types (including `float`), and `principal_cents < 1` with a descriptive `ValueError`, and returning a `FUNDED` `EscrowLedger` with `held_cents=principal_cents`, `released_cents=0`, `refunded_cents=0`, and `applied_event_ids=()` (REQ-03, REQ-04).
- [x] 2.2 Implement pure transition handlers (`_handle_freeze`, `_handle_unfreeze`, `_handle_release`, `_handle_refund`) and module-level `_TRANSITION_TABLE: Final[dict[tuple[EscrowState, ActionKind], TransitionHandler]]` in `src/escrow_fsm/transitions.py` using exact integer arithmetic, validating `amount_cents == 0` for `FREEZE`/`UNFREEZE` and `1 <= amount_cents <= ledger.held_cents` for `RELEASE`/`REFUND`, and transitioning automatically to `EscrowState.CLOSED` when `new_held == 0` (REQ-07, REQ-08, REQ-09, REQ-10, REQ-11, REQ-12, REQ-13).
- [x] 2.3 Implement `apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger` in `src/escrow_fsm/transitions.py` with an upfront idempotency check (`event.event_id in ledger.applied_event_ids` returning `ledger` unchanged in any state), table lookup on `(ledger.state, event.action)`, and descriptive `ValueError` on any unmapped `(state, action)` pair including unseen events in `CLOSED` state (REQ-05, REQ-06, REQ-08, REQ-10, REQ-13).

## Phase 3: Batch Reconciler & Package Exports (`src/escrow_fsm/reconciler.py`, `src/escrow_fsm/__init__.py`)

- [x] 3.1 Implement `replay_escrow_batch(principal_cents: int, events: tuple[EscrowEvent, ...]) -> EscrowLedger` in `src/escrow_fsm/reconciler.py`, initializing via `open_escrow(principal_cents)`, sequentially applying each event via `apply_escrow_event`, returning the initial `FUNDED` ledger for empty `events`, and propagating any `ValueError` without swallowing it (REQ-14, REQ-15, REQ-16).
- [x] 3.2 Create `src/escrow_fsm/__init__.py` re-exporting `EscrowState`, `ActionKind`, `EscrowEvent`, `EscrowLedger`, `open_escrow`, `apply_escrow_event`, and `replay_escrow_batch`.

## Phase 4: Unit & Acceptance Tests (`tests/test_escrow_fsm.py`)

- [x] 4.1 Write `pytest` tests in `tests/test_escrow_fsm.py` verifying `EscrowEvent` and `EscrowLedger` validation: immutability, rejection of empty/whitespace `event_id`, negative/float/bool amounts and balances, unexpected extra fields, cent-conservation violations, and `CLOSED <-> held_cents == 0` mismatches (REQ-01, REQ-02).
- [x] 4.2 Write `pytest` tests in `tests/test_escrow_fsm.py` verifying `open_escrow` returns a valid `FUNDED` ledger for positive integer principals and raises `ValueError` for `0`, negative integers, `float`, and `bool` inputs (REQ-03, REQ-04).
- [x] 4.3 Write `pytest` tests in `tests/test_escrow_fsm.py` verifying `FREEZE` (`FUNDED -> FROZEN`) and `UNFREEZE` (`FROZEN -> FUNDED`) preserve balances and record `event_id`s, and verifying `ValueError` on non-zero `amount_cents`, `FREEZE` while `FROZEN`, or `UNFREEZE` while `FUNDED` (REQ-07, REQ-08, REQ-09, REQ-10).
- [x] 4.4 Write `pytest` tests in `tests/test_escrow_fsm.py` verifying partial and full `RELEASE` and `REFUND` transitions, automatic closure to `CLOSED` when `held_cents == 0`, exact cent conservation, and `ValueError` when `amount_cents == 0`, `amount_cents > held_cents`, or `state == FROZEN` (REQ-11, REQ-12, REQ-13).
- [x] 4.5 Write `pytest` tests in `tests/test_escrow_fsm.py` verifying idempotent duplicate `event_id` handling returns the ledger unchanged in `FUNDED`, `FROZEN`, and `CLOSED` states, and verifying any unseen `event_id` (`RELEASE`, `REFUND`, `FREEZE`, `UNFREEZE`) in `CLOSED` state raises `ValueError` (REQ-05, REQ-06).
- [x] 4.6 Write `pytest` tests in `tests/test_escrow_fsm.py` verifying `replay_escrow_batch` for empty `events`, multi-step sequences with interleaved duplicate `event_id`s closing to `CLOSED` with deduplicated `applied_event_ids`, and `ValueError` propagation on invalid principals or illegal transitions (REQ-14, REQ-15, REQ-16).

## Phase 5: Verification

- [x] 5.1 Execute `pytest` against `tests/test_escrow_fsm.py` and confirm all unit and acceptance tests pass with no floating-point arithmetic and complete Python 3.14 type annotations.
