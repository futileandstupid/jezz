# Specification: `escrow_rs` Crate

## 1. Overview

The `escrow_rs` crate implements a deterministic, integer-exact escrow state machine and ledger in Rust (2024 edition) located in `src/lib.rs` with integration tests in `tests/escrow_test.rs`. All monetary values are represented in integer cents (`i64`) so that principal conservation (`held_cents + released_cents + refunded_cents == principal_cents`) holds across every valid transition without floating-point arithmetic or panics.

---

## 2. Public API & Signatures

All public items are exported from `src/lib.rs` of crate `escrow_rs`:

```rust
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum EscrowState {
    Funded,
    Frozen,
    Closed,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ActionKind {
    Release,
    Refund,
    Freeze,
    Unfreeze,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct EscrowEvent {
    pub event_id: String,
    pub action: ActionKind,
    pub amount_cents: i64,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct EscrowLedger {
    pub principal_cents: i64,
    pub held_cents: i64,
    pub released_cents: i64,
    pub refunded_cents: i64,
    pub state: EscrowState,
    pub applied_event_ids: Vec<String>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum EscrowError {
    InvalidPrincipal(i64),
    EscrowClosed,
    EscrowFrozen,
    InvalidStateTransition {
        state: EscrowState,
        action: ActionKind,
    },
    InvalidAmount(i64),
    InsufficientHeldFunds {
        requested_cents: i64,
        held_cents: i64,
    },
}

pub fn open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>

pub fn apply_escrow_event(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError>
```

*(Note: `EscrowError` MUST implement `Debug`, `Clone`, `PartialEq`, `Eq`, `std::fmt::Display`, and `std::error::Error`. Library code MUST NOT use `unwrap()`, `expect()`, or `panic!`.)*

---

## 3. Persona User Stories

### Story 1: Opening an Escrow Account
- **As a** marketplace platform operator,
- **I want** to open a new escrow ledger with a strictly positive integer cent principal,
- **so that** buyer funds are tracked with exact cent conservation from initialization.

### Story 2: Idempotent Event Replay
- **As a** distributed payment processor,
- **I want** replaying an `EscrowEvent` with an already-applied `event_id` to return the unchanged ledger in `Ok(...)` regardless of current state,
- **so that** at-least-once message delivery never double-counts payouts or fails on already-settled escrows.

### Story 3: Partial and Full Payouts (Release / Refund)
- **As a** settlement coordinator,
- **I want** to release funds to the seller or refund funds to the buyer in integer cents while the escrow is `Funded`,
- **so that** payouts never exceed `held_cents` and the escrow automatically transitions to `Closed` when `held_cents` reaches `0`.

### Story 4: Dispute Freeze and Unfreeze
- **As a** compliance and dispute officer,
- **I want** to freeze a `Funded` escrow to block payouts and later unfreeze it back to `Funded`,
- **so that** disputed funds are safeguarded without altering balances.

### Story 5: Terminal Closed Enforcement
- **As an** audit and ledger integrity engineer,
- **I want** a `Closed` escrow to reject any new (non-duplicate) events,
- **so that** settled ledgers remain immutable.

---

## 4. EARS Requirements

- **REQ-1 (Valid Escrow Opening):** WHEN `open_escrow(principal_cents)` is called with `principal_cents > 0`, THE SYSTEM SHALL return `Ok(EscrowLedger)` with `principal_cents`, `held_cents == principal_cents`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState::Funded`, and `applied_event_ids` empty.
- **REQ-2 (Invalid Principal Rejection):** WHEN `open_escrow(principal_cents)` is called with `principal_cents <= 0`, THE SYSTEM SHALL return `Err(EscrowError)` without panicking.
- **REQ-3 (Idempotent Duplicate Event Handling):** WHEN `apply_escrow_event(ledger, event)` is called and `ledger.applied_event_ids` already contains `event.event_id`, THE SYSTEM SHALL return `Ok(ledger.clone())` unchanged, regardless of whether `ledger.state` is `Funded`, `Frozen`, or `Closed`.
- **REQ-4 (Closed State Rejection):** WHEN `apply_escrow_event(ledger, event)` is called on a ledger with `ledger.state == EscrowState::Closed` and a non-duplicate `event.event_id`, THE SYSTEM SHALL return `Err(EscrowError)`.
- **REQ-5 (Zero-Amount Freeze / Unfreeze):** WHEN `apply_escrow_event(ledger, event)` is called with `ActionKind::Freeze` or `ActionKind::Unfreeze` and a non-duplicate `event_id`, THE SYSTEM SHALL require `event.amount_cents == 0` and return `Err(EscrowError)` if `event.amount_cents != 0`.
- **REQ-6 (Freeze Transition):** WHEN `apply_escrow_event(ledger, event)` is called with `ActionKind::Freeze`, `amount_cents == 0`, a non-duplicate `event_id`, and `ledger.state == EscrowState::Funded`, THE SYSTEM SHALL return `Ok(new_ledger)` with `state == EscrowState::Frozen`, unchanged balances, and `event.event_id` appended to `applied_event_ids`.
- **REQ-7 (Unfreeze Transition):** WHEN `apply_escrow_event(ledger, event)` is called with `ActionKind::Unfreeze`, `amount_cents == 0`, a non-duplicate `event_id`, and `ledger.state == EscrowState::Frozen`, THE SYSTEM SHALL return `Ok(new_ledger)` with `state == EscrowState::Funded`, unchanged balances, and `event.event_id` appended to `applied_event_ids`.
- **REQ-8 (Invalid Freeze/Unfreeze State):** WHEN `apply_escrow_event(ledger, event)` is called with `ActionKind::Freeze` while `state == EscrowState::Frozen` or `ActionKind::Unfreeze` while `state == EscrowState::Funded`, THE SYSTEM SHALL return `Err(EscrowError)`.
- **REQ-9 (Payouts Require Funded State):** WHEN `apply_escrow_event(ledger, event)` is called with `ActionKind::Release` or `ActionKind::Refund` and a non-duplicate `event_id` while `ledger.state` is `EscrowState::Frozen` or `EscrowState::Closed`, THE SYSTEM SHALL return `Err(EscrowError)`.
- **REQ-10 (Payout Amount Bounds):** WHEN `apply_escrow_event(ledger, event)` is called with `ActionKind::Release` or `ActionKind::Refund` in `EscrowState::Funded` and `event.amount_cents < 1` or `event.amount_cents > ledger.held_cents`, THE SYSTEM SHALL return `Err(EscrowError)`.
- **REQ-11 (Payout Balance Update & Auto-Close):** WHEN `apply_escrow_event(ledger, event)` is called with `ActionKind::Release` or `ActionKind::Refund` in `EscrowState::Funded` with `1 <= event.amount_cents <= ledger.held_cents` and a non-duplicate `event_id`, THE SYSTEM SHALL subtract `event.amount_cents` from `held_cents`, add `event.amount_cents` to `released_cents` (for `Release`) or `refunded_cents` (for `Refund`), append `event.event_id` to `applied_event_ids`, and set `state` to `EscrowState::Closed` if and only if the new `held_cents == 0` (otherwise keeping `EscrowState::Funded`).
- **REQ-12 (Strict Cent Conservation & No Panics):** WHEN any valid sequence of operations is executed, THE SYSTEM SHALL maintain `held_cents + released_cents + refunded_cents == principal_cents` using exact `i64` arithmetic and SHALL NOT invoke `unwrap()`, `expect()`, or `panic!` in library code.

---

## 5. Acceptance Scenarios

#### Scenario: Open escrow with positive principal
- **GIVEN** a positive principal amount `principal_cents = 10_000`
- **WHEN** `open_escrow(10_000)` is called
- **THEN** it returns `Ok(ledger)` with `principal_cents == 10_000`, `held_cents == 10_000`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState::Funded`, and `applied_event_ids.is_empty()`.

#### Scenario: Reject non-positive principal
- **GIVEN** a principal amount `principal_cents = 0` or `principal_cents = -500`
- **WHEN** `open_escrow(principal_cents)` is called
- **THEN** it returns `Err(EscrowError)`.

#### Scenario: Partial release followed by refund closes escrow
- **GIVEN** a `Funded` escrow with `held_cents = 10_000`
- **WHEN** a `Release` event `"ev-1"` for `6_000` cents is applied, followed by a `Refund` event `"ev-2"` for `4_000` cents
- **THEN** after `"ev-1"`, `held_cents == 4_000`, `released_cents == 6_000`, `refunded_cents == 0`, and `state == EscrowState::Funded`; after `"ev-2"`, `held_cents == 0`, `released_cents == 6_000`, `refunded_cents == 4_000`, `state == EscrowState::Closed`, and `applied_event_ids == vec!["ev-1", "ev-2"]`.

#### Scenario: Duplicate event_id is idempotent in any state
- **GIVEN** an escrow in `Funded`, `Frozen`, or `Closed` state where `"ev-1"` is already in `applied_event_ids`
- **WHEN** `apply_escrow_event` is called with an `EscrowEvent` having `event_id == "ev-1"`
- **THEN** it returns `Ok(ledger.clone())` with identical balances, state, and `applied_event_ids`.

#### Scenario: Freeze blocks payouts until unfrozen
- **GIVEN** a `Funded` escrow with `held_cents = 5_000`
- **WHEN** a `Freeze` event with `amount_cents == 0` is applied, then a `Release` event for `1_000` is attempted, then an `Unfreeze` event with `amount_cents == 0` is applied, and then the `Release` event for `1_000` is applied
- **THEN** `Freeze` transitions state to `Frozen`, the `Release` while `Frozen` returns `Err(EscrowError)` leaving balances unchanged, `Unfreeze` transitions state back to `Funded`, and the subsequent `Release` succeeds with `held_cents == 4_000` and `released_cents == 1_000`.

#### Scenario: Freeze or Unfreeze with non-zero amount fails
- **GIVEN** a `Funded` or `Frozen` escrow
- **WHEN** `Freeze` or `Unfreeze` is applied with `amount_cents != 0` and a new `event_id`
- **THEN** `apply_escrow_event` returns `Err(EscrowError)`.

#### Scenario: Closed escrow rejects new events
- **GIVEN** a `Closed` escrow
- **WHEN** any new `EscrowEvent` with a non-duplicate `event_id` is applied
- **THEN** `apply_escrow_event` returns `Err(EscrowError)`.

#### Scenario: Payout out of bounds fails
- **GIVEN** a `Funded` escrow with `held_cents = 5_000`
- **WHEN** a `Release` or `Refund` event is applied with `amount_cents <= 0` or `amount_cents > 5_000`
- **THEN** `apply_escrow_event` returns `Err(EscrowError)` and the ledger remains unchanged.
