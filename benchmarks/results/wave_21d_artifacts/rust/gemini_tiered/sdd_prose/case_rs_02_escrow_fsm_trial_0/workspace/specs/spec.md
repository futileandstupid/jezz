# Specification: `escrow_rs` — Deterministic Escrow Ledger Crate

## 1. Overview

`escrow_rs` is a Rust 2024 edition library crate (`src/lib.rs`) with integration tests (`tests/escrow_test.rs`) that models an immutable, event-sourced escrow ledger using exact integer cent arithmetic (`i64`). It enforces strict monetary conservation (`held_cents + released_cents + refunded_cents == principal_cents`), idempotent event application by `event_id`, explicit state transitions across `Funded`, `Frozen`, and `Closed`, and total error handling via `Result<EscrowLedger, EscrowError>` with zero panics (`unwrap()`, `expect()`, `panic!`) in library code.

---

## 2. Public API Contract

### 2.1 Crate & File Layout
- Crate name: `escrow_rs` (Rust 2024 edition)
- Library module: `src/lib.rs`
- Test suite: `tests/escrow_test.rs`

### 2.2 Public Types & Function Signatures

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
    InvalidStateForAction { state: EscrowState, action: ActionKind },
    NonZeroAmountForStateAction { action: ActionKind, amount_cents: i64 },
    InvalidPayoutAmount { amount_cents: i64, held_cents: i64 },
    ArithmeticOverflow,
}

pub fn open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>;

pub fn apply_escrow_event(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError>;
```

`EscrowError` SHALL implement `std::fmt::Display` and `std::error::Error`.

---

## 3. Persona User Stories

### Story 1: Opening an Escrow Account
**As a** marketplace platform operator,  
**I want** to open a new escrow ledger with a strictly positive integer cent principal,  
**so that** buyer funds are held safely in the `Funded` state with exact cent accounting from the start.

### Story 2: Releasing and Refunding Funds
**As a** settlement service,  
**I want** to apply partial or full `Release` and `Refund` events against a `Funded` escrow ledger,  
**so that** funds are distributed accurately without overdrafts and the escrow automatically transitions to `Closed` once `held_cents` reaches zero.

### Story 3: Freezing and Unfreezing Disputed Escrows
**As a** dispute resolution officer,  
**I want** to `Freeze` a `Funded` escrow to block payouts and `Unfreeze` it once resolved,  
**so that** no funds can be released or refunded while a dispute is active.

### Story 4: Idempotent Event Replay
**As a** distributed event consumer,  
**I want** duplicate `event_id` deliveries to return an unchanged clone of the ledger in any state (including `Frozen` and `Closed`),  
**so that** at-least-once message delivery never double-spends funds or fails idempotent retries.

---

## 4. EARS Functional & Non-Functional Requirements

### 4.1 Opening an Escrow (`open_escrow`)
- **REQ-OPEN-01**: WHEN `open_escrow(principal_cents)` is called with `principal_cents <= 0`, THE SYSTEM SHALL return `Err(EscrowError::InvalidPrincipal { principal_cents })`.
- **REQ-OPEN-02**: WHEN `open_escrow(principal_cents)` is called with `principal_cents > 0`, THE SYSTEM SHALL return `Ok(EscrowLedger)` with `principal_cents`, `held_cents == principal_cents`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState::Funded`, and `applied_event_ids` empty.

### 4.2 Idempotency (`apply_escrow_event`)
- **REQ-IDEM-01**: WHEN `apply_escrow_event(ledger, event)` is called and `ledger.applied_event_ids` already contains `event.event_id`, THE SYSTEM SHALL return `Ok(ledger.clone())` without modifying any field, regardless of whether `ledger.state` is `Funded`, `Frozen`, or `Closed`.
- **REQ-IDEM-02**: WHEN a non-duplicate event succeeds, THE SYSTEM SHALL append `event.event_id.clone()` to the returned ledger's `applied_event_ids` and SHALL NOT mutate the input `ledger`.

### 4.3 Closed State Enforcement
- **REQ-CLOSED-01**: WHILE `ledger.state == EscrowState::Closed`, WHEN `apply_escrow_event(ledger, event)` is called with a new (non-duplicate) `event_id`, THE SYSTEM SHALL return `Err(EscrowError::EscrowClosed)` for every `ActionKind` (`Release`, `Refund`, `Freeze`, `Unfreeze`).

### 4.4 Freeze and Unfreeze Transitions
- **REQ-FREEZE-01**: WHEN `event.action` is `ActionKind::Freeze` or `ActionKind::Unfreeze` and `event.amount_cents != 0`, THE SYSTEM SHALL return `Err(EscrowError::NonZeroAmountForStateAction { action, amount_cents })`.
- **REQ-FREEZE-02**: WHILE `ledger.state == EscrowState::Funded`, WHEN `apply_escrow_event` receives a new `ActionKind::Freeze` event with `amount_cents == 0`, THE SYSTEM SHALL transition `state` to `EscrowState::Frozen` while preserving all cent balances and recording `event.event_id`.
- **REQ-FREEZE-03**: WHILE `ledger.state == EscrowState::Frozen`, WHEN `apply_escrow_event` receives a new `ActionKind::Unfreeze` event with `amount_cents == 0`, THE SYSTEM SHALL transition `state` to `EscrowState::Funded` while preserving all cent balances and recording `event.event_id`.
- **REQ-FREEZE-04**: WHILE `ledger.state == EscrowState::Frozen`, WHEN `apply_escrow_event` receives a new `ActionKind::Freeze` event with `amount_cents == 0`, THE SYSTEM SHALL return `Err(EscrowError::InvalidStateForAction { state: EscrowState::Frozen, action: ActionKind::Freeze })`.
- **REQ-FREEZE-05**: WHILE `ledger.state == EscrowState::Funded`, WHEN `apply_escrow_event` receives a new `ActionKind::Unfreeze` event with `amount_cents == 0`, THE SYSTEM SHALL return `Err(EscrowError::InvalidStateForAction { state: EscrowState::Funded, action: ActionKind::Unfreeze })`.

### 4.5 Release and Refund Payouts
- **REQ-PAY-01**: WHILE `ledger.state != EscrowState::Funded` (i.e., `Frozen` or `Closed`), WHEN `apply_escrow_event` receives a new `ActionKind::Release` or `ActionKind::Refund` event, THE SYSTEM SHALL return `Err(...)` (`EscrowClosed` when `Closed`, `InvalidStateForAction` when `Frozen`).
- **REQ-PAY-02**: WHILE `ledger.state == EscrowState::Funded`, WHEN `apply_escrow_event` receives a new `ActionKind::Release` or `ActionKind::Refund` event with `event.amount_cents < 1` or `event.amount_cents > ledger.held_cents`, THE SYSTEM SHALL return `Err(EscrowError::InvalidPayoutAmount { amount_cents, held_cents })`.
- **REQ-PAY-03**: WHILE `ledger.state == EscrowState::Funded`, WHEN `apply_escrow_event` receives a new `ActionKind::Release` event with `1 <= event.amount_cents <= ledger.held_cents`, THE SYSTEM SHALL compute `new_held = ledger.held_cents - event.amount_cents` and `new_released = ledger.released_cents + event.amount_cents` using checked integer arithmetic, preserve `principal_cents` and `refunded_cents`, set `state = EscrowState::Closed` if and only if `new_held == 0` (otherwise `EscrowState::Funded`), and append `event.event_id`.
- **REQ-PAY-04**: WHILE `ledger.state == EscrowState::Funded`, WHEN `apply_escrow_event` receives a new `ActionKind::Refund` event with `1 <= event.amount_cents <= ledger.held_cents`, THE SYSTEM SHALL compute `new_held = ledger.held_cents - event.amount_cents` and `new_refunded = ledger.refunded_cents + event.amount_cents` using checked integer arithmetic, preserve `principal_cents` and `released_cents`, set `state = EscrowState::Closed` if and only if `new_held == 0` (otherwise `EscrowState::Funded`), and append `event.event_id`.

### 4.6 Invariants & Safety
- **REQ-INV-01**: THE SYSTEM SHALL maintain exact cent conservation `held_cents + released_cents + refunded_cents == principal_cents` across all valid transitions using checked `i64` arithmetic with zero floating-point operations.
- **REQ-INV-02**: THE SYSTEM SHALL NOT use `unwrap()`, `expect()`, or `panic!` anywhere in `src/lib.rs`.

---

## 5. Acceptance Scenarios

#### Scenario: Open escrow with valid positive principal
- **GIVEN** a principal amount of `10_000` cents
- **WHEN** `open_escrow(10_000)` is called
- **THEN** it returns `Ok(ledger)` with `principal_cents == 10_000`, `held_cents == 10_000`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState::Funded`, and `applied_event_ids.is_empty()`

#### Scenario: Reject non-positive principal on open
- **GIVEN** a principal amount of `0` or `-500` cents
- **WHEN** `open_escrow(principal_cents)` is called
- **THEN** it returns `Err(EscrowError::InvalidPrincipal { principal_cents })`

#### Scenario: Partial release keeps escrow Funded and conserves cents
- **GIVEN** a `Funded` ledger with `principal_cents == 10_000` and `held_cents == 10_000`
- **WHEN** `apply_escrow_event` is called with `EscrowEvent { event_id: "rel-1", action: ActionKind::Release, amount_cents: 4_000 }`
- **THEN** it returns `Ok(next)` with `held_cents == 6_000`, `released_cents == 4_000`, `refunded_cents == 0`, `state == EscrowState::Funded`, and `applied_event_ids == vec!["rel-1"]`

#### Scenario: Final refund drains held_cents and closes escrow
- **GIVEN** a `Funded` ledger with `principal_cents == 10_000`, `held_cents == 6_000`, `released_cents == 4_000`, `refunded_cents == 0`, `applied_event_ids == vec!["rel-1"]`
- **WHEN** `apply_escrow_event` is called with `EscrowEvent { event_id: "ref-1", action: ActionKind::Refund, amount_cents: 6_000 }`
- **THEN** it returns `Ok(next)` with `held_cents == 0`, `released_cents == 4_000`, `refunded_cents == 6_000`, `state == EscrowState::Closed`, and `applied_event_ids == vec!["rel-1", "ref-1"]`

#### Scenario: Freeze blocks payouts until Unfreeze restores Funded state
- **GIVEN** a `Funded` ledger with `held_cents == 5_000`
- **WHEN** a `Freeze` event (`event_id: "frz-1"`, `amount_cents: 0`) is applied
- **THEN** the ledger transitions to `EscrowState::Frozen` with `held_cents == 5_000`
- **WHEN** a `Release` (`amount_cents: 1_000`) or `Refund` (`amount_cents: 1_000`) with a new `event_id` is applied while `Frozen`
- **THEN** `apply_escrow_event` returns `Err(EscrowError::InvalidStateForAction { .. })`
- **WHEN** an `Unfreeze` event (`event_id: "unfrz-1"`, `amount_cents: 0`) is applied
- **THEN** the ledger returns to `EscrowState::Funded` and subsequent valid payouts succeed

#### Scenario: Freeze and Unfreeze reject non-zero amounts
- **GIVEN** a `Funded` or `Frozen` ledger
- **WHEN** a `Freeze` or `Unfreeze` event with `amount_cents != 0` (e.g., `100` or `-1`) is applied
- **THEN** `apply_escrow_event` returns `Err(EscrowError::NonZeroAmountForStateAction { .. })`

#### Scenario: Release and Refund reject out-of-range amounts
- **GIVEN** a `Funded` ledger with `held_cents == 5_000`
- **WHEN** a `Release` or `Refund` event is applied with `amount_cents == 0`, `amount_cents == -10`, or `amount_cents == 5_001`
- **THEN** `apply_escrow_event` returns `Err(EscrowError::InvalidPayoutAmount { .. })`

#### Scenario: Closed escrow rejects any new event
- **GIVEN** a `Closed` ledger with `held_cents == 0`
- **WHEN** any new event (`Release`, `Refund`, `Freeze`, or `Unfreeze`) with an unseen `event_id` is applied
- **THEN** `apply_escrow_event` returns `Err(EscrowError::EscrowClosed)`

#### Scenario: Duplicate event_id is idempotent in Funded, Frozen, and Closed states
- **GIVEN** a ledger in `Funded`, `Frozen`, or `Closed` state whose `applied_event_ids` contains `"evt-1"`
- **WHEN** `apply_escrow_event` is called again with `event_id: "evt-1"`
- **THEN** it returns `Ok(ledger.clone())` completely unchanged without appending a duplicate ID or altering balances/state
