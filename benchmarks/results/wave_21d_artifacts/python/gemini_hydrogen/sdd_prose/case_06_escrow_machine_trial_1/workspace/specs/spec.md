# Specification: Escrow Finite State Machine (`escrow_fsm`)

## 1. Overview & Target Files

This specification defines a deterministic, idempotent, integer-cent Escrow Finite State Machine (FSM) and batch reconciler targeting Python 3.14.

Target files:
- `src/escrow_fsm/contracts.py`
- `src/escrow_fsm/transitions.py`
- `src/escrow_fsm/reconciler.py`
- `tests/test_escrow_fsm.py`

---

## 2. Public Module, Type, and Function Signatures

### 2.1 `src/escrow_fsm/contracts.py`

- `class EscrowState(StrEnum)`:
  - `FUNDED = 'funded'`
  - `FROZEN = 'frozen'`
  - `CLOSED = 'closed'`

- `class ActionKind(StrEnum)`:
  - `RELEASE = 'release'`
  - `REFUND = 'refund'`
  - `FREEZE = 'freeze'`
  - `UNFREEZE = 'unfreeze'`

- `class EscrowEvent(BaseModel)`:
  - `event_id: str`
  - `action: ActionKind`
  - `amount_cents: int = 0` (constrained: `>= 0`)

- `class EscrowLedger(BaseModel)`:
  - `principal_cents: int` (constrained: `> 0`)
  - `held_cents: int` (constrained: `>= 0`)
  - `released_cents: int` (constrained: `>= 0`)
  - `refunded_cents: int` (constrained: `>= 0`)
  - `state: EscrowState`
  - `applied_event_ids: tuple[str, ...] = ()`

### 2.2 `src/escrow_fsm/transitions.py`

- `def open_escrow(principal_cents: int) -> EscrowLedger` (requires `principal_cents >= 1`)
- `def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger`

### 2.3 `src/escrow_fsm/reconciler.py`

- `def replay_escrow_batch(principal_cents: int, events: tuple[EscrowEvent, ...]) -> EscrowLedger`

---

## 3. Persona User Stories

1. **As a** payment platform engineer, **I want** strongly typed `EscrowState`, `ActionKind`, `EscrowEvent`, and `EscrowLedger` models using `StrEnum` and `pydantic.BaseModel`, **so that** invalid states, negative amounts, and malformed fields are rejected at the contract boundary.
2. **As a** settlement service developer, **I want** `open_escrow` and `apply_escrow_event` to enforce exact integer-cent arithmetic and strict FSM transition rules, **so that** `held_cents + released_cents + refunded_cents == principal_cents` is conserved across every transition.
3. **As a** reliability engineer, **I want** `apply_escrow_event` to treat duplicate `event_id` values as idempotent no-ops in every state (including `CLOSED`), **so that** retried webhook or message deliveries never double-release or double-refund funds.
4. **As a** compliance operator, **I want** `FREEZE` and `UNFREEZE` transitions to halt and resume fund movements without altering balances, **so that** disputed escrows can be held safely.
5. **As a** reconciliation job, **I want** `replay_escrow_batch(principal_cents, events)` to deterministically reconstruct the final `EscrowLedger` from an initial principal and an ordered tuple of `EscrowEvent` records, **so that** ledger state can be audited and verified from event logs.

---

## 4. EARS Requirements

### 4.1 Contracts (`src/escrow_fsm/contracts.py`)

- **REQ-01**: WHEN `EscrowState` is defined, THE SYSTEM SHALL implement it as `enum.StrEnum` with members `FUNDED = 'funded'`, `FROZEN = 'frozen'`, and `CLOSED = 'closed'`.
- **REQ-02**: WHEN `ActionKind` is defined, THE SYSTEM SHALL implement it as `enum.StrEnum` with members `RELEASE = 'release'`, `REFUND = 'refund'`, `FREEZE = 'freeze'`, and `UNFREEZE = 'unfreeze'`.
- **REQ-03**: WHEN an `EscrowEvent` is instantiated, THE SYSTEM SHALL validate that `event_id` is a `str`, `action` is an `ActionKind`, and `amount_cents` is an `int` defaulting to `0` with `amount_cents >= 0`, and SHALL reject unexpected or malformed fields.
- **REQ-04**: WHEN an `EscrowLedger` is instantiated, THE SYSTEM SHALL validate that `principal_cents > 0`, `held_cents >= 0`, `released_cents >= 0`, `refunded_cents >= 0`, `state` is an `EscrowState`, and `applied_event_ids` is a `tuple[str, ...]` defaulting to `()`.

### 4.2 Opening an Escrow (`src/escrow_fsm/transitions.py`)

- **REQ-05**: WHEN `open_escrow(principal_cents)` is called with `principal_cents >= 1`, THE SYSTEM SHALL return an `EscrowLedger` with `principal_cents=principal_cents`, `held_cents=principal_cents`, `released_cents=0`, `refunded_cents=0`, `state=EscrowState.FUNDED`, and `applied_event_ids=()`.
- **REQ-06**: WHEN `open_escrow(principal_cents)` is called with `principal_cents < 1`, THE SYSTEM SHALL raise a descriptive `ValueError`.

### 4.3 Idempotency & Closed State (`src/escrow_fsm/transitions.py`)

- **REQ-07**: WHEN `apply_escrow_event(ledger, event)` is called and `event.event_id` is already present in `ledger.applied_event_ids` in any state (`FUNDED`, `FROZEN`, or `CLOSED`), THE SYSTEM SHALL return `ledger` unchanged without raising an error.
- **REQ-08**: WHEN `apply_escrow_event(ledger, event)` is called while `ledger.state == EscrowState.CLOSED` and `event.event_id` is not in `ledger.applied_event_ids`, THE SYSTEM SHALL raise a descriptive `ValueError`.

### 4.4 Freeze & Unfreeze Transitions (`src/escrow_fsm/transitions.py`)

- **REQ-09**: WHEN `apply_escrow_event(ledger, event)` is called with `event.action == ActionKind.FREEZE`, `ledger.state == EscrowState.FUNDED`, and `event.amount_cents == 0` for an unseen `event_id`, THE SYSTEM SHALL return a new `EscrowLedger` with `state=EscrowState.FROZEN`, unchanged balances, and `event.event_id` appended to `applied_event_ids`.
- **REQ-10**: WHEN `apply_escrow_event(ledger, event)` is called with `event.action == ActionKind.FREEZE` and either `ledger.state != EscrowState.FUNDED` or `event.amount_cents != 0` for an unseen `event_id`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-11**: WHEN `apply_escrow_event(ledger, event)` is called with `event.action == ActionKind.UNFREEZE`, `ledger.state == EscrowState.FROZEN`, and `event.amount_cents == 0` for an unseen `event_id`, THE SYSTEM SHALL return a new `EscrowLedger` with `state=EscrowState.FUNDED`, unchanged balances, and `event.event_id` appended to `applied_event_ids`.
- **REQ-12**: WHEN `apply_escrow_event(ledger, event)` is called with `event.action == ActionKind.UNFREEZE` and either `ledger.state != EscrowState.FROZEN` or `event.amount_cents != 0` for an unseen `event_id`, THE SYSTEM SHALL raise a descriptive `ValueError`.

### 4.5 Release & Refund Transitions (`src/escrow_fsm/transitions.py`)

- **REQ-13**: WHEN `apply_escrow_event(ledger, event)` is called with `event.action == ActionKind.RELEASE`, `ledger.state == EscrowState.FUNDED`, and `1 <= event.amount_cents <= ledger.held_cents` for an unseen `event_id`, THE SYSTEM SHALL return a new `EscrowLedger` where `held_cents = ledger.held_cents - event.amount_cents`, `released_cents = ledger.released_cents + event.amount_cents`, `refunded_cents = ledger.refunded_cents`, `state = EscrowState.CLOSED` iff `held_cents == 0` else `EscrowState.FUNDED`, and `event.event_id` is appended to `applied_event_ids`.
- **REQ-14**: WHEN `apply_escrow_event(ledger, event)` is called with `event.action == ActionKind.REFUND`, `ledger.state == EscrowState.FUNDED`, and `1 <= event.amount_cents <= ledger.held_cents` for an unseen `event_id`, THE SYSTEM SHALL return a new `EscrowLedger` where `held_cents = ledger.held_cents - event.amount_cents`, `refunded_cents = ledger.refunded_cents + event.amount_cents`, `released_cents = ledger.released_cents`, `state = EscrowState.CLOSED` iff `held_cents == 0` else `EscrowState.FUNDED`, and `event.event_id` is appended to `applied_event_ids`.
- **REQ-15**: WHEN `apply_escrow_event(ledger, event)` is called with `event.action in (ActionKind.RELEASE, ActionKind.REFUND)` and either `ledger.state != EscrowState.FUNDED` or `event.amount_cents < 1` or `event.amount_cents > ledger.held_cents` for an unseen `event_id`, THE SYSTEM SHALL raise a descriptive `ValueError`.

### 4.6 Batch Reconciliation (`src/escrow_fsm/reconciler.py`)

- **REQ-16**: WHEN `replay_escrow_batch(principal_cents, events)` is called, THE SYSTEM SHALL initialize the ledger via `open_escrow(principal_cents)` and sequentially apply every `EscrowEvent` in `events` via `apply_escrow_event`, returning the final `EscrowLedger`.

### 4.7 Arithmetic & Invariants

- **REQ-17**: WHEN any escrow operation is performed, THE SYSTEM SHALL use exact integer arithmetic (`int`) with zero floating-point operations and SHALL preserve `held_cents + released_cents + refunded_cents == principal_cents`.

---

## 5. Acceptance Scenarios

#### Scenario: Open escrow with valid principal
- **GIVEN** a valid `principal_cents` of `10000`
- **WHEN** `open_escrow(10000)` is called
- **THEN** it returns an `EscrowLedger` with `principal_cents == 10000`, `held_cents == 10000`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState.FUNDED`, and `applied_event_ids == ()`.

#### Scenario: Reject non-positive principal on open
- **GIVEN** an invalid `principal_cents` of `0` or `-500`
- **WHEN** `open_escrow(principal_cents)` is called
- **THEN** a `ValueError` is raised.

#### Scenario: Partial release keeps escrow funded
- **GIVEN** a `FUNDED` ledger with `principal_cents=10000`, `held_cents=10000`
- **WHEN** `apply_escrow_event` is called with `EscrowEvent(event_id='ev-1', action=ActionKind.RELEASE, amount_cents=4000)`
- **THEN** it returns a ledger with `held_cents == 6000`, `released_cents == 4000`, `refunded_cents == 0`, `state == EscrowState.FUNDED`, and `applied_event_ids == ('ev-1',)`.

#### Scenario: Full remaining refund closes escrow
- **GIVEN** a `FUNDED` ledger with `principal_cents=10000`, `held_cents=6000`, `released_cents=4000`
- **WHEN** `apply_escrow_event` is called with `EscrowEvent(event_id='ev-2', action=ActionKind.REFUND, amount_cents=6000)`
- **THEN** it returns a ledger with `held_cents == 0`, `released_cents == 4000`, `refunded_cents == 6000`, `state == EscrowState.CLOSED`, and `applied_event_ids == ('ev-1', 'ev-2')`.

#### Scenario: Duplicate event_id is idempotent in any state
- **GIVEN** a ledger in `FUNDED`, `FROZEN`, or `CLOSED` state where `'ev-1'` is already in `applied_event_ids`
- **WHEN** `apply_escrow_event` is called with an `EscrowEvent` having `event_id='ev-1'`
- **THEN** the exact same `ledger` is returned unchanged and no exception is raised.

#### Scenario: Unseen event rejected when ledger is CLOSED
- **GIVEN** a ledger in `EscrowState.CLOSED`
- **WHEN** `apply_escrow_event` is called with an unseen `event_id`
- **THEN** a `ValueError` is raised.

#### Scenario: Freeze and unfreeze cycle
- **GIVEN** a `FUNDED` ledger with `held_cents=5000`
- **WHEN** `FREEZE` with `amount_cents=0` is applied, followed by `UNFREEZE` with `amount_cents=0`
- **THEN** the state transitions `FUNDED -> FROZEN -> FUNDED`, `held_cents` remains `5000`, and both event IDs are recorded.

#### Scenario: Reject release/refund while FROZEN or with out-of-bounds amount
- **GIVEN** a `FROZEN` ledger or a `FUNDED` ledger with `held_cents=5000`
- **WHEN** `RELEASE` or `REFUND` is attempted while `FROZEN`, or with `amount_cents=0`, or with `amount_cents=5001`
- **THEN** a `ValueError` is raised.

#### Scenario: Reject freeze/unfreeze with non-zero amount or wrong state
- **GIVEN** a `FUNDED` ledger
- **WHEN** `FREEZE` is called with `amount_cents=100`, or `UNFREEZE` is called while `FUNDED`
- **THEN** a `ValueError` is raised.

#### Scenario: Replay escrow batch reconciles events
- **GIVEN** `principal_cents=10000` and a tuple of valid events including a duplicate `event_id`, a `FREEZE`, an `UNFREEZE`, a partial `RELEASE`, and a final `REFUND`
- **WHEN** `replay_escrow_batch(10000, events)` is called
- **THEN** it returns the final `CLOSED` `EscrowLedger` with `held_cents == 0`, `released_cents + refunded_cents == 10000`, and deduplicated `applied_event_ids`.
