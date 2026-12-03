# Implementation & Verification Tasks (`escrow_fsm`)

## Phase 1: Package Structure & Domain Contracts (`src/escrow_fsm/contracts.py`)

- [x] 1.1 Create the `src/escrow_fsm/` package directory and `src/escrow_fsm/__init__.py` re-exporting `EscrowState`, `ActionKind`, `EscrowEvent`, `EscrowLedger`, `open_escrow`, `apply_escrow_event`, and `replay_escrow_batch`.
- [x] 1.2 Define `EscrowState` (`FUNDED = "funded"`, `FROZEN = "frozen"`, `CLOSED = "closed"`) and `ActionKind` (`RELEASE = "release"`, `REFUND = "refund"`, `FREEZE = "freeze"`, `UNFREEZE = "unfreeze"`) as `enum.StrEnum` classes in `src/escrow_fsm/contracts.py`.
- [x] 1.3 Implement `_require_strict_int` (rejecting `bool`, `float`, `str`, and non-`int` values) and the frozen `EscrowEvent(BaseModel)` (`ConfigDict(frozen=True, extra="forbid")`, `event_id: str = Field(min_length=1)`, `action: ActionKind`, `amount_cents: int = Field(default=0, ge=0)`) with a `mode="before"` validator on `amount_cents` (REQ-01).
- [x] 1.4 Implement the frozen `EscrowLedger(BaseModel)` (`ConfigDict(frozen=True, extra="forbid")`, `principal_cents: int = Field(gt=0)`, `held_cents: int = Field(ge=0)`, `released_cents: int = Field(ge=0)`, `refunded_cents: int = Field(ge=0)`, `state: EscrowState`, `applied_event_ids: tuple[str, ...] = ()`) with `mode="before"` strict integer validation on cent fields and a `mode="after"` model validator enforcing `held_cents + released_cents + refunded_cents == principal_cents` and `state == EscrowState.CLOSED` if and only if `held_cents == 0` (REQ-02).

## Phase 2: State Machine Transitions (`src/escrow_fsm/transitions.py`)

- [x] 2.1 Implement `open_escrow(principal_cents: int) -> EscrowLedger` in `src/escrow_fsm/transitions.py`, validating strict integer `principal_cents >= 1` (raising `ValueError` for `< 1`, `bool`, `float`, or non-`int`) and returning a `FUNDED` `EscrowLedger` with `held_cents=principal_cents`, `released_cents=0`, `refunded_cents=0`, and `applied_event_ids=()` (REQ-03, REQ-04).
- [x] 2.2 Implement private transition handlers `_apply_freeze`, `_apply_unfreeze`, `_apply_release`, and `_apply_refund` using exact integer arithmetic, validating `amount_cents == 0` for `FREEZE`/`UNFREEZE` and `1 <= amount_cents <= ledger.held_cents` for `RELEASE`/`REFUND`, transitioning to `EscrowState.CLOSED` when `new_held == 0`, and appending `event.event_id` to `applied_event_ids` without mutating the input ledger (REQ-07, REQ-08, REQ-09, REQ-10, REQ-11, REQ-12, REQ-13, REQ-14).
- [x] 2.3 Define the `_TRANSITION_TABLE: dict[tuple[EscrowState, ActionKind], TransitionHandler]` dispatch table and implement `apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger` with an upfront idempotency check (`if event.event_id in ledger.applied_event_ids: return ledger`) followed by lookup-table dispatch that raises a descriptive `ValueError` on disallowed `(state, action)` pairs including any unseen event in `CLOSED` state (REQ-05, REQ-06, REQ-08, REQ-10, REQ-13).

## Phase 3: Batch Reconciliation (`src/escrow_fsm/reconciler.py`)

- [x] 3.1 Implement `replay_escrow_batch(principal_cents: int, events: tuple[EscrowEvent, ...]) -> EscrowLedger` in `src/escrow_fsm/reconciler.py`, opening the ledger with `open_escrow(principal_cents)` and sequentially folding `events` through `apply_escrow_event` in a single bounded pass with fail-fast `ValueError` propagation (REQ-15, REQ-16, REQ-17).

## Phase 4: Unit Testing & Verification (`tests/test_escrow_fsm.py`)

- [x] 4.1 Add `pytest` unit tests in `tests/test_escrow_fsm.py` verifying `EscrowEvent` and `EscrowLedger` validation: empty `event_id`, unknown `action`, negative amounts, `bool`/`float`/`str` cent values, extra fields (`extra="forbid"`), immutability (`frozen=True`), cent conservation violations, and `CLOSED <=> held_cents == 0` violations (REQ-01, REQ-02).
- [x] 4.2 Add `pytest` unit tests for `open_escrow`: valid positive integer opening and `ValueError` rejection for `0`, negative integers, `bool`, and `float` inputs (REQ-03, REQ-04).
- [x] 4.3 Add `pytest` unit tests for valid `apply_escrow_event` transitions: partial and full `RELEASE`, partial and full `REFUND`, mixed `RELEASE` + `REFUND` auto-closing to `CLOSED`, `FREEZE`/`UNFREEZE` round-trip, input ledger immutability, and exact integer cent conservation (REQ-07, REQ-09, REQ-11, REQ-12, REQ-14).
- [x] 4.4 Add `pytest` unit tests for `apply_escrow_event` idempotency and error edge cases: duplicate `event_id` no-op across `FUNDED`, `FROZEN`, and `CLOSED` states; unseen events of every `ActionKind` rejected in `CLOSED`; invalid `FREEZE`/`UNFREEZE` states and non-zero amounts; and invalid `RELEASE`/`REFUND` while `FROZEN`, with `amount_cents == 0`, or with `amount_cents > held_cents` (REQ-05, REQ-06, REQ-08, REQ-10, REQ-13).
- [x] 4.5 Add `pytest` unit tests for `replay_escrow_batch`: empty tuple returning a `FUNDED` ledger, mixed event sequence with duplicate `event_id` entries reconciling deterministically to `CLOSED` with deduplicated `applied_event_ids`, and fail-fast `ValueError` on invalid `principal_cents` or an illegal mid-batch event (REQ-15, REQ-16, REQ-17).
- [x] 4.6 Execute `pytest` to verify all unit tests pass and update all checklist items in `tasks.md` from `- [ ]` to `- [x]` upon completion.
