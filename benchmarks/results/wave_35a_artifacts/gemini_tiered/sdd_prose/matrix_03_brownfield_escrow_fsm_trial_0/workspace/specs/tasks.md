# Tasks: Deterministic Escrow Finite State Machine (`escrow_fsm`)

## Phase 1: Domain Contracts & Validation (`src/escrow_fsm/contracts.py`)

- [x] 1.1 Create `src/escrow_fsm/contracts.py` defining `EscrowState(StrEnum)` (`FUNDED = "funded"`, `FROZEN = "frozen"`, `CLOSED = "closed"`) and `ActionKind(StrEnum)` (`RELEASE = "release"`, `REFUND = "refund"`, `FREEZE = "freeze"`, `UNFREEZE = "unfreeze"`).
- [x] 1.2 Implement `_require_strict_int(value: Any) -> int` in `src/escrow_fsm/contracts.py` to reject booleans, floats, and non-integer inputs before Pydantic coercion with a descriptive `ValueError`.
- [x] 1.3 Implement frozen `EscrowEvent(BaseModel)` (`ConfigDict(frozen=True, extra="forbid")`) with `event_id: str = Field(min_length=1)`, `action: ActionKind`, and `amount_cents: int = Field(default=0, ge=0)` guarded by a `mode="before"` strict-int field validator.
- [x] 1.4 Implement frozen `EscrowLedger(BaseModel)` (`ConfigDict(frozen=True, extra="forbid")`) with `principal_cents: int = Field(gt=0)`, `held_cents: int = Field(ge=0)`, `released_cents: int = Field(ge=0)`, `refunded_cents: int = Field(ge=0)`, `state: EscrowState`, `applied_event_ids: tuple[str, ...] = ()`, strict-int field validators on all cent fields, and an after-model validator `_validate_invariants` enforcing `held_cents + released_cents + refunded_cents == principal_cents` and `state == EscrowState.CLOSED` if and only if `held_cents == 0`.

## Phase 2: Pure FSM Transitions & Dispatch Table (`src/escrow_fsm/transitions.py`)

- [x] 2.1 Replace the legacy `legacy_apply` implementation in `src/escrow_fsm/transitions.py` (removing untyped dicts, `if/elif` chains, and `except Exception: pass`) and implement `open_escrow(principal_cents: int) -> EscrowLedger` with strict integer `>= 1` validation returning a `FUNDED` ledger with full `held_cents` and `applied_event_ids=()`.
- [x] 2.2 Implement pure transition helpers `_handle_freeze`, `_handle_unfreeze`, `_validate_disbursement_amount`, `_handle_release`, and `_handle_refund` using exact integer arithmetic, returning new `EscrowLedger` instances with `event.event_id` appended, auto-transitioning to `EscrowState.CLOSED` when `held_cents == 0`, and raising descriptive `ValueError`s on non-zero freeze/unfreeze amounts or out-of-range disbursement amounts.
- [x] 2.3 Define the read-only `MappingProxyType` dispatch table `_TRANSITION_TABLE` keyed by `(EscrowState, ActionKind)` and implement `apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger` with idempotency short-circuiting (`event.event_id in ledger.applied_event_ids`) before dispatch lookup and descriptive `ValueError` on disallowed `(state, action)` pairs (including unseen events in `CLOSED`).

## Phase 3: Deterministic Batch Reconciler (`src/escrow_fsm/reconciler.py`)

- [x] 3.1 Create `src/escrow_fsm/reconciler.py` implementing `replay_escrow_batch(principal_cents: int, events: tuple[EscrowEvent, ...]) -> EscrowLedger` by initializing the ledger via `open_escrow(principal_cents)` and sequentially folding `events` through `apply_escrow_event` without swallowing exceptions.

## Phase 4: Unit Testing & Verification (`tests/test_escrow_fsm.py`)

- [x] 4.1 Create `tests/test_escrow_fsm.py` with contract and validation tests covering `EscrowState`/`ActionKind` values, model immutability, `extra="forbid"` rejection, strict integer validation (`float` and `bool` rejection), and `EscrowLedger` invariant enforcement (cent conservation and `CLOSED` iff `held_cents == 0`).
- [x] 4.2 Add unit tests for `open_escrow` (positive integer success; zero, negative, `float`, and `bool` rejection) and `FREEZE`/`UNFREEZE` transitions (`FUNDED -> FROZEN -> FUNDED`, non-zero amount rejection, and wrong-state rejection).
- [x] 4.3 Add unit tests for `RELEASE`/`REFUND` transitions covering partial disbursements, exact full disbursement auto-closing to `EscrowState.CLOSED`, cent conservation, rejection of `amount_cents == 0` and over-disbursement (`amount_cents > held_cents`), and rejection of disbursements while `FROZEN`.
- [x] 4.4 Add unit tests for idempotency and terminal state behavior verifying duplicate `event_id` returns the ledger unchanged in `FUNDED`, `FROZEN`, and `CLOSED` states without duplicating IDs, and unseen `event_id` on a `CLOSED` ledger raises `ValueError` for all `ActionKind`s.
- [x] 4.5 Add unit tests for `replay_escrow_batch` covering empty batch `()`, deterministic multi-step reconciliation with duplicate `FREEZE` and `RELEASE` events ending in `CLOSED`, and immediate `ValueError` propagation on invalid events.
- [x] 4.6 Execute `pytest` on `tests/test_escrow_fsm.py` and verify all tests pass with zero warnings or skipped requirements.
