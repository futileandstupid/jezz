# Implementation & Verification Tasks: Escrow Finite State Machine (`escrow_fsm`)

## Phase 1: Domain Contracts & Data Modeling (`src/escrow_fsm/contracts.py`)

- [x] 1.1 Define `EscrowState(StrEnum)` (`FUNDED = "funded"`, `FROZEN = "frozen"`, `CLOSED = "closed"`) and `ActionKind(StrEnum)` (`RELEASE = "release"`, `REFUND = "refund"`, `FREEZE = "freeze"`, `UNFREEZE = "unfreeze"`) in `src/escrow_fsm/contracts.py` (REQ-01, REQ-02).
- [x] 1.2 Implement `_validate_exact_int(value: Any) -> int` in `src/escrow_fsm/contracts.py` to reject `bool`, `float`, and non-`int` values with a descriptive `ValueError` (REQ-05).
- [x] 1.3 Define immutable `EscrowEvent(BaseModel)` with `ConfigDict(extra="forbid", frozen=True)`, fields `event_id: str`, `action: ActionKind`, `amount_cents: int = Field(default=0, ge=0)`, and a `mode="before"` validator enforcing exact `int` on `amount_cents` (REQ-03, REQ-05).
- [x] 1.4 Define immutable `EscrowLedger(BaseModel)` with `ConfigDict(extra="forbid", frozen=True)`, fields `principal_cents: int = Field(gt=0)`, `held_cents: int = Field(ge=0)`, `released_cents: int = Field(ge=0)`, `refunded_cents: int = Field(ge=0)`, `state: EscrowState`, `applied_event_ids: tuple[str, ...] = ()`, `mode="before"` exact-`int` validators on all cent fields, and a `mode="after"` model validator enforcing `held_cents + released_cents + refunded_cents == principal_cents` (REQ-04, REQ-05).

## Phase 2: Escrow Opening & FSM Transitions (`src/escrow_fsm/transitions.py`)

- [x] 2.1 Implement `open_escrow(principal_cents: int) -> EscrowLedger` in `src/escrow_fsm/transitions.py`, rejecting non-`int`, `bool`, or `principal_cents < 1` with a descriptive `ValueError`, and returning an initial `EscrowState.FUNDED` ledger with `held_cents=principal_cents`, `released_cents=0`, `refunded_cents=0`, and `applied_event_ids=()` (REQ-06, REQ-07).
- [x] 2.2 Implement pure transition handlers `_handle_freeze` and `_handle_unfreeze` enforcing `FUNDED`/`FROZEN` state guards and `event.amount_cents == 0`, raising descriptive `ValueError` on violations, and returning new `EscrowLedger` instances with `event.event_id` appended to `applied_event_ids` (REQ-10, REQ-11, REQ-14).
- [x] 2.3 Implement pure disbursement handlers `_handle_release` and `_handle_refund` (with shared disbursement guard logic) enforcing `ledger.state == EscrowState.FUNDED` and `1 <= event.amount_cents <= ledger.held_cents`, updating `held_cents` and `released_cents`/`refunded_cents` with exact integer arithmetic, transitioning to `EscrowState.CLOSED` when `new_held == 0` (else `EscrowState.FUNDED`), and appending `event.event_id` to `applied_event_ids` (REQ-12, REQ-13, REQ-14).
- [x] 2.4 Define the static lookup table `_ACTION_HANDLERS: dict[ActionKind, _TransitionHandler]` and implement `apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger` executing: (1) idempotent no-op when `event.event_id in ledger.applied_event_ids` across all states, (2) `ValueError` guard when `ledger.state == EscrowState.CLOSED`, and (3) table-driven dispatch without mutating the input `ledger` (REQ-08, REQ-09, REQ-14).

## Phase 3: Batch Reconciliation & Package Exports (`src/escrow_fsm/reconciler.py`, `src/escrow_fsm/__init__.py`)

- [x] 3.1 Implement `replay_escrow_batch(principal_cents: int, events: tuple[EscrowEvent, ...]) -> EscrowLedger` in `src/escrow_fsm/reconciler.py` by initializing via `open_escrow(principal_cents)`, sequentially folding `events` through `apply_escrow_event`, returning the opened `FUNDED` ledger for empty `events`, and propagating `ValueError` without swallowing exceptions (REQ-15, REQ-16, REQ-17).
- [x] 3.2 Configure `src/escrow_fsm/__init__.py` with `__all__` exporting `ActionKind`, `EscrowEvent`, `EscrowLedger`, `EscrowState`, `apply_escrow_event`, `open_escrow`, and `replay_escrow_batch`.

## Phase 4: Unit Testing & Verification (`tests/test_escrow_fsm.py`)

- [x] 4.1 Add `pytest` tests in `tests/test_escrow_fsm.py` verifying `EscrowState` and `ActionKind` values, `EscrowEvent` defaults and immutability, `EscrowLedger` conservation invariant enforcement, `extra="forbid"` rejection of unexpected fields, and rejection of negative amounts, `float`, `bool`, and numeric string inputs (REQ-01–REQ-05).
- [x] 4.2 Add `pytest` tests verifying `open_escrow` with valid positive principals (`1`, `10000`) and verifying `ValueError` for `0`, negative integers, `True`, `False`, and `float` principals (REQ-06–REQ-07).
- [x] 4.3 Add `pytest` tests verifying partial and exact-balance `RELEASE` and `REFUND` transitions, automatic transition to `CLOSED` when `held_cents == 0`, strict balance conservation, immutability of the input `EscrowLedger`, and `ValueError` for `amount_cents == 0` or `amount_cents > held_cents` (REQ-12–REQ-14).
- [x] 4.4 Add `pytest` tests verifying `FREEZE` (`FUNDED -> FROZEN`) and `UNFREEZE` (`FROZEN -> FUNDED`) with `amount_cents == 0`, `ValueError` on non-zero amounts or illegal states (`UNFREEZE` in `FUNDED`; `FREEZE`/`RELEASE`/`REFUND` in `FROZEN`), idempotent duplicate `event_id` handling in `FUNDED`, `FROZEN`, and `CLOSED`, and `ValueError` for unseen events in `CLOSED` (REQ-08–REQ-11).
- [x] 4.5 Add `pytest` tests verifying `replay_escrow_batch` for empty event tuples `()`, multi-step batches containing duplicates, freeze/unfreeze, release, and refund converging deterministically to `CLOSED`, and fail-fast `ValueError` propagation when an invalid event occurs mid-batch (REQ-15–REQ-17).
- [x] 4.6 Execute `pytest` on `tests/test_escrow_fsm.py` and confirm all test cases pass and all checklist items in `tasks.md` are marked `- [x]`.
