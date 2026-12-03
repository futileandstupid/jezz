# Tasks: Escrow Finite-State Machine (`escrow_fsm`)

## 1. Package Setup & Data Contracts (`src/escrow_fsm/contracts.py`)

- [x] 1.1 Create the `src/escrow_fsm/` package directory and `src/escrow_fsm/__init__.py` without introducing circular imports.
- [x] 1.2 Implement `_require_exact_int(value: Any) -> int` in `src/escrow_fsm/contracts.py` to reject `bool`, `float`, and any non-`int` inputs with a descriptive `ValueError` (REQ-2, REQ-3, REQ-5).
- [x] 1.3 Define `EscrowState(StrEnum)` (`FUNDED = "funded"`, `FROZEN = "frozen"`, `CLOSED = "closed"`) and `ActionKind(StrEnum)` (`RELEASE = "release"`, `REFUND = "refund"`, `FREEZE = "freeze"`, `UNFREEZE = "unfreeze"`) in `src/escrow_fsm/contracts.py` (REQ-1).
- [x] 1.4 Implement immutable Pydantic model `EscrowEvent` with `ConfigDict(frozen=True, extra="forbid")`, fields `event_id: str = Field(min_length=1)`, `action: ActionKind`, `amount_cents: int = Field(default=0, ge=0)`, and `mode="before"` exact-int validation on `amount_cents` (REQ-2, REQ-4, REQ-5).
- [x] 1.5 Implement immutable Pydantic model `EscrowLedger` with `ConfigDict(frozen=True, extra="forbid")`, fields `principal_cents: int = Field(gt=0)`, `held_cents: int = Field(ge=0)`, `released_cents: int = Field(ge=0)`, `refunded_cents: int = Field(ge=0)`, `state: EscrowState`, `applied_event_ids: tuple[str, ...] = ()`, `mode="before"` exact-int validation on all cent fields, and `mode="after"` cent conservation validator enforcing `held_cents + released_cents + refunded_cents == principal_cents` (REQ-3, REQ-4, REQ-5).

## 2. Escrow Opening & FSM Transitions (`src/escrow_fsm/transitions.py`)

- [x] 2.1 Implement `open_escrow(principal_cents: int) -> EscrowLedger` in `src/escrow_fsm/transitions.py`, validating exact integer `principal_cents >= 1` (rejecting `bool`, `float`, `0`, and negative integers with descriptive `ValueError`) and returning an initialized `FUNDED` `EscrowLedger` with `held_cents=principal_cents`, `released_cents=0`, `refunded_cents=0`, and `applied_event_ids=()` (REQ-6, REQ-7).
- [x] 2.2 Implement private control transition handlers `_handle_freeze` and `_handle_unfreeze` enforcing `FUNDED -> FROZEN` and `FROZEN -> FUNDED` with `amount_cents == 0`, preserving cent balances, appending `event.event_id` to `applied_event_ids`, and raising descriptive `ValueError` on invalid state or non-zero amount (REQ-10, REQ-11, REQ-12, REQ-13).
- [x] 2.3 Implement shared monetary validation helper `_validate_funded_monetary_event` and private handlers `_handle_release` and `_handle_refund` enforcing `ledger.state == EscrowState.FUNDED` and `1 <= event.amount_cents <= ledger.held_cents`, updating exact integer balances, transitioning to `EscrowState.CLOSED` iff `new_held == 0` (else `EscrowState.FUNDED`), appending `event.event_id`, and raising descriptive `ValueError` on violations (REQ-14, REQ-15, REQ-16, REQ-17).
- [x] 2.4 Define the `_ACTION_HANDLERS: dict[ActionKind, _TransitionHandler]` lookup table and implement `apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger` with: (1) global idempotency check returning `ledger` unchanged if `event.event_id in ledger.applied_event_ids` in any state including `FROZEN` and `CLOSED`; (2) terminal `CLOSED` state guard raising `ValueError` for unseen events; and (3) lookup-table dispatch by `event.action` (REQ-8, REQ-9, REQ-18).

## 3. Deterministic Batch Reconciliation (`src/escrow_fsm/reconciler.py`)

- [x] 3.1 Implement `replay_escrow_batch(principal_cents: int, events: tuple[EscrowEvent, ...]) -> EscrowLedger` in `src/escrow_fsm/reconciler.py` by initializing via `open_escrow(principal_cents)`, iterating once over `events` in tuple order via `apply_escrow_event`, handling empty `()` batches, and propagating any `ValueError` without swallowing exceptions (REQ-19, REQ-20, REQ-21).

## 4. Unit & Acceptance Tests (`tests/test_escrow_fsm.py`)

- [x] 4.1 Add contract unit tests in `tests/test_escrow_fsm.py` verifying `EscrowState` and `ActionKind` values, model immutability (`frozen=True`), rejection of extra fields (`extra="forbid"`), empty `event_id`, negative amounts, `bool`/`float` cent inputs, and `EscrowLedger` cent conservation invariant violations (REQ-1 through REQ-5).
- [x] 4.2 Add `open_escrow` unit tests verifying valid positive principals and `ValueError` rejection for `0`, negative integers, `bool`, and `float` inputs (REQ-6, REQ-7).
- [x] 4.3 Add `apply_escrow_event` unit tests covering partial/full `RELEASE` and `REFUND` with automatic `CLOSED` transition at `held_cents == 0`, `FREEZE`/`UNFREEZE` round-trip, immutability of prior ledger instances, and `ValueError` rejection for all invalid state/action/amount combinations (REQ-9 through REQ-18).
- [x] 4.4 Add idempotency unit tests confirming duplicate `event_id` deliveries are no-ops returning the ledger unchanged across `FUNDED`, `FROZEN`, and `CLOSED` states, while unseen `event_id`s in `CLOSED` state raise `ValueError` (REQ-8, REQ-9).
- [x] 4.5 Add `replay_escrow_batch` unit tests covering empty batch `()`, mixed `FREEZE`/`UNFREEZE`/`RELEASE`/`REFUND` batches with interleaved duplicate events conserving exact cents to `CLOSED`, and `ValueError` propagation for invalid principal or mid-batch invalid events (REQ-19, REQ-20, REQ-21).

## 5. Verification & Completion

- [x] 5.1 Run `pytest` on `tests/test_escrow_fsm.py` and confirm all unit and acceptance tests pass with zero warnings or failures.
- [x] 5.2 Audit `src/escrow_fsm/` for Python 3.14 type annotations, absence of floating-point arithmetic, lookup-table dispatch (no `if/elif` action chain), and strict adherence to all `spec.md` signatures and `tasks.md` items.
