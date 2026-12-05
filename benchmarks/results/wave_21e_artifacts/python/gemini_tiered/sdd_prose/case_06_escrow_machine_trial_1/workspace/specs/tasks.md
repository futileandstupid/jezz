# Implementation & Verification Tasks: Escrow Finite State Machine (`escrow_fsm`)

## Phase 1: Package Structure & Data Contracts (`src/escrow_fsm/contracts.py`)

- [x] 1.1 Set up the `src/escrow_fsm/` package directory and `src/escrow_fsm/__init__.py` package marker.
- [x] 1.2 Implement `EscrowState(StrEnum)` (`FUNDED`, `FROZEN`, `CLOSED`) and `ActionKind(StrEnum)` (`RELEASE`, `REFUND`, `FREEZE`, `UNFREEZE`) in `src/escrow_fsm/contracts.py` (REQ-01).
- [x] 1.3 Implement the frozen, strict-schema `EscrowEvent(BaseModel)` in `src/escrow_fsm/contracts.py` with `ConfigDict(frozen=True, extra='forbid')`, `event_id: str = Field(min_length=1)`, `action: ActionKind`, and `amount_cents: int = Field(default=0, ge=0, strict=True)` (REQ-02).
- [x] 1.4 Implement the frozen, strict-schema `EscrowLedger(BaseModel)` in `src/escrow_fsm/contracts.py` with `ConfigDict(frozen=True, extra='forbid')`, strict integer monetary fields (`principal_cents > 0`, `held_cents >= 0`, `released_cents >= 0`, `refunded_cents >= 0`), `state: EscrowState`, `applied_event_ids: tuple[str, ...] = ()`, and `_validate_invariants` enforcing exact integer-cent conservation (`held_cents + released_cents + refunded_cents == principal_cents`) and `CLOSED` iff `held_cents == 0` (REQ-03, REQ-04).

## Phase 2: State Machine Transitions (`src/escrow_fsm/transitions.py`)

- [x] 2.1 Implement `open_escrow(principal_cents: int) -> EscrowLedger` in `src/escrow_fsm/transitions.py`, validating strict integer `principal_cents >= 1` (raising descriptive `ValueError` on `bool`, non-int, or `< 1`) and returning a freshly funded `EscrowLedger` (REQ-05, REQ-06).
- [x] 2.2 Implement pure integer-arithmetic transition handlers (`_handle_freeze`, `_handle_unfreeze`, `_handle_release`, `_handle_refund`) in `src/escrow_fsm/transitions.py` enforcing amount preconditions (`amount_cents == 0` for freeze/unfreeze; `1 <= amount_cents <= held_cents` for release/refund), automatic transition to `EscrowState.CLOSED` when `held_cents` reaches `0`, and appending `event.event_id` to `applied_event_ids` (REQ-09, REQ-10, REQ-11, REQ-12).
- [x] 2.3 Define the `(EscrowState, ActionKind)` lookup table `_TRANSITION_HANDLERS` and implement `apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger` in `src/escrow_fsm/transitions.py`, checking idempotency (`event.event_id in ledger.applied_event_ids`) first across all states including `CLOSED` and raising descriptive `ValueError` for disallowed transitions or unseen events on `CLOSED` (REQ-07, REQ-08, REQ-13).

## Phase 3: Batch Reconciliation (`src/escrow_fsm/reconciler.py`)

- [x] 3.1 Implement `replay_escrow_batch(principal_cents: int, events: tuple[EscrowEvent, ...]) -> EscrowLedger` in `src/escrow_fsm/reconciler.py` by initializing with `open_escrow(principal_cents)` and sequentially folding `events` through `apply_escrow_event`, returning the initial `FUNDED` ledger for empty batches and propagating `ValueError` immediately on invalid events (REQ-14, REQ-15, REQ-16).

## Phase 4: Unit Testing & Verification (`tests/test_escrow_fsm.py`)

- [x] 4.1 Add `pytest` unit tests in `tests/test_escrow_fsm.py` for `contracts.py` covering enum members, `extra='forbid'`, empty `event_id`, negative/boolean/float/string monetary rejection, cent-conservation violations, and `CLOSED`/non-`CLOSED` `held_cents` consistency (REQ-01–REQ-04).
- [x] 4.2 Add `pytest` unit tests in `tests/test_escrow_fsm.py` for `open_escrow` covering valid positive `principal_cents` and `ValueError` on `0`, negative integers, `bool`, and `float` inputs (REQ-05, REQ-06).
- [x] 4.3 Add `pytest` unit tests in `tests/test_escrow_fsm.py` for `apply_escrow_event` covering partial and final `RELEASE`/`REFUND` (auto-closing to `CLOSED`), `FREEZE`/`UNFREEZE` cycles, duplicate `event_id` idempotency in `FUNDED`/`FROZEN`/`CLOSED`, and `ValueError` on invalid `(state, action)` pairs, invalid amounts, and unseen events on `CLOSED` (REQ-07–REQ-13).
- [x] 4.4 Add `pytest` unit tests in `tests/test_escrow_fsm.py` for `replay_escrow_batch` covering empty event tuples, mixed valid/duplicate sequences across all states including `CLOSED`, and immediate `ValueError` propagation when an invalid event occurs mid-batch (REQ-14–REQ-16).
- [x] 4.5 Run `pytest` to confirm all tests pass with zero errors and toggle every completed checklist item in `tasks.md` from `- [ ]` to `- [x]`.