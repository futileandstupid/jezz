# Specification: `escrow_rs` Crate

## 1. Overview

`escrow_rs` is a Rust (2024 edition) library crate implementing an immutable, idempotent, integer-cent escrow ledger state machine. It provides deterministic state transitions (`Funded`, `Frozen`, `Closed`), strict conservation of monetary cents (`principal_cents == held_cents + released_cents + refunded_cents`), and explicit `Result<T, EscrowError>` error handling without `unwrap()`, `expect()`, or `panic!` in library code.

Target files:
- `src/lib.rs` — public types, error enum, and state-transition functions
- `tests/escrow_test.rs` — integration test suite covering normal flows, idempotency, state guards, and edge cases

---

## 2. Exact Public API Signatures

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
    InvalidPrincipal { principal_cents: i64 },
    EscrowClosed,
    EscrowFrozen,
    InvalidAmount { action: ActionKind, amount_cents: i64, held_cents: i64 },
    InvalidStateTransition { state: EscrowState, action: ActionKind },
}

pub fn open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>

pub fn apply_escrow_event(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError>
```

*(Note: `EscrowError` implements `std::fmt::Display` and `std::error::Error`.)*

---

## 3. Persona User Stories

### US-1: Opening a Funded Escrow
**As a** marketplace platform operator,
**I want** to open an escrow ledger with a strictly positive principal amount in integer cents,
**so that** funds are accurately tracked in a `Funded` state from inception without floating-point rounding errors.

### US-2: Releasing and Refunding Held Funds
**As a** settlement service,
**I want** to apply partial or full `Release` and `Refund` events against a `Funded` escrow,
**so that** payouts are bounded by `held_cents`, total cents remain strictly conserved, and the escrow automatically transitions to `Closed` when `held_cents` reaches zero.

### US-3: Freezing and Unfreezing an Escrow
**As a** dispute resolution officer,
**I want** to `Freeze` a `Funded` escrow and later `Unfreeze` a `Frozen` escrow using zero-amount control events,
**so that** payouts are blocked during disputes without altering held balances.

### US-4: Idempotent Event Replay
**As a** distributed event consumer,
**I want** duplicate `event_id` deliveries to return the unchanged ledger in any state,
**so that** at-least-once message delivery never double-applies payouts or fails on already-processed events.

---

## 4. EARS Requirements

### REQ-1: Escrow Creation (`open_escrow`)
- **REQ-1.1:** WHEN `open_escrow(principal_cents)` is called with `principal_cents <= 0`, THE SYSTEM SHALL return `Err(EscrowError::InvalidPrincipal { principal_cents })`.
- **REQ-1.2:** WHEN `open_escrow(principal_cents)` is called with `principal_cents > 0`, THE SYSTEM SHALL return `Ok(EscrowLedger)` with `principal_cents`, `held_cents == principal_cents`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState::Funded`, and `applied_event_ids` empty.

### REQ-2: Idempotency (`apply_escrow_event`)
- **REQ-2.1:** WHEN `apply_escrow_event(ledger, event)` is called and `event.event_id` is already present in `ledger.applied_event_ids` (regardless of whether `ledger.state` is `Funded`, `Frozen`, or `Closed`), THE SYSTEM SHALL return `Ok(ledger.clone())` without modifying any field.

### REQ-3: Closed State Guard
- **REQ-3.1:** WHEN `apply_escrow_event(ledger, event)` is called with a non-duplicate `event_id` and `ledger.state == EscrowState::Closed`, THE SYSTEM SHALL return `Err(EscrowError::EscrowClosed)`.

### REQ-4: Freeze and Unfreeze Transitions
- **REQ-4.1:** WHEN `event.action` is `ActionKind::Freeze` or `ActionKind::Unfreeze` and `event.amount_cents != 0`, THE SYSTEM SHALL return `Err(EscrowError::InvalidAmount { ... })`.
- **REQ-4.2:** WHEN `ledger.state == EscrowState::Funded`, `event.action == ActionKind::Freeze`, and `event.amount_cents == 0`, THE SYSTEM SHALL return a new `EscrowLedger` with `state == EscrowState::Frozen`, unchanged balances, and `event.event_id` appended to `applied_event_ids`.
- **REQ-4.3:** WHEN `ledger.state == EscrowState::Frozen`, `event.action == ActionKind::Unfreeze`, and `event.amount_cents == 0`, THE SYSTEM SHALL return a new `EscrowLedger` with `state == EscrowState::Funded`, unchanged balances, and `event.event_id` appended to `applied_event_ids`.
- **REQ-4.4:** WHEN `ledger.state == EscrowState::Frozen` and `event.action == ActionKind::Freeze`, OR `ledger.state == EscrowState::Funded` and `event.action == ActionKind::Unfreeze`, THE SYSTEM SHALL return `Err(EscrowError::InvalidStateTransition { ... })`.

### REQ-5: Release and Refund Payouts
- **REQ-5.1:** WHEN `event.action` is `ActionKind::Release` or `ActionKind::Refund` and `ledger.state == EscrowState::Frozen`, THE SYSTEM SHALL return `Err(EscrowError::EscrowFrozen)`.
- **REQ-5.2:** WHEN `event.action` is `ActionKind::Release` or `ActionKind::Refund`, `ledger.state == EscrowState::Funded`, and `event.amount_cents < 1 || event.amount_cents > ledger.held_cents`, THE SYSTEM SHALL return `Err(EscrowError::InvalidAmount { ... })`.
- **REQ-5.3:** WHEN `event.action == ActionKind::Release`, `ledger.state == EscrowState::Funded`, and `1 <= event.amount_cents <= ledger.held_cents`, THE SYSTEM SHALL return a new `EscrowLedger` with `held_cents = ledger.held_cents - event.amount_cents`, `released_cents = ledger.released_cents + event.amount_cents`, `event.event_id` appended to `applied_event_ids`, and `state = EscrowState::Closed` iff the new `held_cents == 0` (otherwise `EscrowState::Funded`).
- **REQ-5.4:** WHEN `event.action == ActionKind::Refund`, `ledger.state == EscrowState::Funded`, and `1 <= event.amount_cents <= ledger.held_cents`, THE SYSTEM SHALL return a new `EscrowLedger` with `held_cents = ledger.held_cents - event.amount_cents`, `refunded_cents = ledger.refunded_cents + event.amount_cents`, `event.event_id` appended to `applied_event_ids`, and `state = EscrowState::Closed` iff the new `held_cents == 0` (otherwise `EscrowState::Funded`).

### REQ-6: Financial Conservation & Safety
- **REQ-6.1:** THE SYSTEM SHALL strictly conserve integer cents across every valid transition such that `principal_cents == held_cents + released_cents + refunded_cents` using checked integer arithmetic.
- **REQ-6.2:** THE SYSTEM SHALL NOT use `unwrap()`, `expect()`, or `panic!` anywhere in `src/lib.rs`.

---

## 5. Acceptance Scenarios

#### Scenario: Open escrow with valid positive principal
GIVEN a principal of `10_000` cents
WHEN `open_escrow(10_000)` is called
THEN it returns `Ok(ledger)` with `principal_cents == 10_000`, `held_cents == 10_000`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState::Funded`, and `applied_event_ids.is_empty()`.

#### Scenario: Reject non-positive principal on open
GIVEN a principal of `0` or `-500` cents
WHEN `open_escrow(principal)` is called
THEN it returns `Err(EscrowError::InvalidPrincipal { .. })`.

#### Scenario: Partial release and partial refund followed by full settlement
GIVEN a `Funded` escrow with `held_cents == 10_000`
WHEN a `Release` of `4_000` cents is applied, then a `Refund` of `2_000` cents is applied, then a `Release` of `4_000` cents is applied
THEN after the first two events `state == EscrowState::Funded` with `held_cents == 4_000`, and after the third event `held_cents == 0`, `released_cents == 8_000`, `refunded_cents == 2_000`, and `state == EscrowState::Closed`.

#### Scenario: Duplicate event_id is idempotent in any state
GIVEN an `EscrowLedger` in `Funded`, `Frozen`, or `Closed` state where `event_id` `"evt-1"` is already in `applied_event_ids`
WHEN `apply_escrow_event` is called again with `event_id == "evt-1"`
THEN it returns `Ok(ledger.clone())` with identical balances, state, and `applied_event_ids`.

#### Scenario: Closed escrow rejects new events
GIVEN an `EscrowLedger` in `EscrowState::Closed`
WHEN `apply_escrow_event` is called with a new `event_id` (for any `ActionKind`)
THEN it returns `Err(EscrowError::EscrowClosed)`.

#### Scenario: Freeze and Unfreeze require zero amount and block payouts while Frozen
GIVEN a `Funded` escrow with `held_cents == 5_000`
WHEN `Freeze` with `amount_cents == 100` is applied
THEN it returns `Err(EscrowError::InvalidAmount { .. })`;
AND WHEN `Freeze` with `amount_cents == 0` is applied
THEN `state` becomes `EscrowState::Frozen`;
AND WHEN `Release` or `Refund` is applied while `Frozen`
THEN it returns `Err(EscrowError::EscrowFrozen)`;
AND WHEN `Unfreeze` with `amount_cents == 0` is applied
THEN `state` returns to `EscrowState::Funded`.

#### Scenario: Payout out of bounds is rejected
GIVEN a `Funded` escrow with `held_cents == 5_000`
WHEN `Release` or `Refund` is applied with `amount_cents == 0` or `amount_cents == 5_001`
THEN it returns `Err(EscrowError::InvalidAmount { .. })`.
