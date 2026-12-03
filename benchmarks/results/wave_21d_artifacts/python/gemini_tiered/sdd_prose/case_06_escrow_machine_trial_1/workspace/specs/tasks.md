# Implementation Tasks: Escrow Finite-State Machine (`escrow_fsm`)

## 1. Domain Contracts & Package Setup

- [x] 1.1 Create `src/escrow_fsm/contracts.py` defining `EscrowState(StrEnum)` (`FUNDED`, `FROZEN`, `CLOSED`) and `ActionKind(StrEnum)` (`RELEASE`, `REFUND`, `FREEZE`, `UNFREEZE`) (`REQ-001`, `REQ-002`).
- [x] 1.2 Implement `EscrowEvent(BaseModel)` in `src/escrow_fsm/contracts.py` with `ConfigDict(extra="forbid", frozen=True)`, fields `event_id: str`, `action: ActionKind`, and `amount_cents: int = Field(default=0, ge=0)`, plus strict integer validation rejecting `bool`/`float`/`str` and non-empty `event_id` validation (`REQ-003`).
- [x] 1.3 Implement `EscrowLedger(BaseModel)` in `src/escrow_fsm/contracts.py` with `ConfigDict(extra="forbid", frozen=True)`, fields `principal_cents: int = Field(gt=0)`, `held_cents: int = Field(ge=0)`, `released_cents: int = Field(ge=0)`, `refunded_cents: int = Field(ge=0)`, `state: EscrowState`, and `applied_event_ids: tuple[str, ...] = ()`, enforcing strict integer checks, cent conservation (`held_cents + released_cents + refunded_cents == principal_cents`), and `CLOSED` iff `held_cents == 0` invariants (`REQ-004`, `REQ-005`).
- [x] 1.4 Create `src/escrow_fsm/__init__.py` exporting the public package symbols (`EscrowState`, `ActionKind`, `EscrowEvent`, `EscrowLedger`, `open_escrow`, `apply_escrow_event`, `replay_escrow_batch`).

## 2. State Transition Engine

- [x] 2.1 Implement `open_escrow(principal_cents: int) -> EscrowLedger` in `src/escrow_fsm/transitions.py` validating exact integer `principal_cents >= 1` (rejecting `bool`, `float`, and non-positive values with descriptive `ValueError`) and returning a `FUNDED` `EscrowLedger` (`REQ-006`, `REQ-007`).
- [x] 2.2 Implement private transition handlers `_handle_freeze`, `_handle_unfreeze`, `_validate_funded_transfer`, `_handle_release`, and `_handle_refund` in `src/escrow_fsm/transitions.py`, returning newly validated immutable `EscrowLedger` instances with exact integer arithmetic (`REQ-010`–`REQ-016`).
- [x] 2.3 Implement `apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger` in `src/escrow_fsm/transitions.py` checking idempotency (`event.event_id in ledger.applied_event_ids`) first across all states, then guarding `EscrowState.CLOSED`, and routing via `_ACTION_HANDLERS: dict[ActionKind, _TransitionHandler]` lookup table without mutating input ledgers (`REQ-008`, `REQ-009`, `REQ-017`).

## 3. Deterministic Batch Reconciler

- [x] 3.1 Implement `replay_escrow_batch(principal_cents: int, events: tuple[EscrowEvent, ...]) -> EscrowLedger` in `src/escrow_fsm/reconciler.py` initializing via `open_escrow(principal_cents)`, applying each `EscrowEvent` sequentially via `apply_escrow_event`, and propagating any `ValueError` without swallowing errors (`REQ-018`, `REQ-019`).

## 4. Unit Tests & Verification

- [x] 4.1 Create `tests/test_escrow_fsm.py` with tests for `EscrowState`, `ActionKind`, `EscrowEvent`, and `EscrowLedger` covering defaults, immutability, extra-field rejection, strict integer validation (`bool`/`float` rejection), empty/whitespace `event_id` rejection, cent conservation, and `CLOSED`/`held_cents == 0` state consistency (`REQ-001`–`REQ-005`).
- [x] 4.2 Add unit tests in `tests/test_escrow_fsm.py` for `open_escrow` covering valid principals (`1`, `10000`) and invalid inputs (`0`, `-500`, `True`, `False`, `10.0`, `"100"`) (`REQ-006`, `REQ-007`).
- [x] 4.3 Add unit tests in `tests/test_escrow_fsm.py` for `apply_escrow_event` covering partial and full `RELEASE`/`REFUND` transitions, `FREEZE`/`UNFREEZE` round-trips, invalid state/amount error paths, immutability of input ledgers, idempotency of duplicate `event_id` across `FUNDED`/`FROZEN`/`CLOSED`, and rejection of unseen events in `CLOSED` state (`REQ-008`–`REQ-017`).
- [x] 4.4 Add unit tests in `tests/test_escrow_fsm.py` for `replay_escrow_batch` covering empty batches, mixed transitions with duplicate deliveries converging to `CLOSED`, and `ValueError` propagation on invalid principal or mid-batch invalid event (`REQ-018`, `REQ-019`).
- [x] 4.5 Run `pytest` to verify all unit tests pass with zero failures and update all checklist items in `tasks.md` to `- [x]`.
