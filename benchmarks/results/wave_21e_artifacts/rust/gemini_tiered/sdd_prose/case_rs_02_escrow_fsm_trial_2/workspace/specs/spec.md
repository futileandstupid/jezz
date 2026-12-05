# Specification: `escrow_rs` Escrow Ledger Crate

## 1. Overview

`escrow_rs` is a Rust 2024 edition library crate (`src/lib.rs`) with an integration test suite (`tests/escrow_test.rs`) that models an immutable, event-driven financial escrow ledger using exact integer cent arithmetic (`i64`). It enforces strict monetary conservation (`principal_cents == held_cents + released_cents + refunded_cents`), idempotent event application by `event_id`, explicit state transitions (`Funded`, `Frozen`, `Closed`), and panic-free `Result<T, EscrowError>` error handling.

---

## 2. Public API Contract

Crate name: `escrow_rs`  
Library root: `src/lib.rs`  
Integration tests: `tests/escrow_test.rs`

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
    InvalidAmount { action: ActionKind, amount_cents: i64, held_cents: i64 },
    EscrowClosed,
    EscrowFrozen { action: ActionKind },
    InvalidStateTransition { state: EscrowState, action: ActionKind },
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

### US-1: Opening an Escrow Account
**As an** escrow platform operator,  
**I want** to open a new escrow ledger with a strictly positive integer principal in cents,  
**so that** funds are initialized in the `Funded` state with exact cent conservation and zero prior disbursements.

### US-2: Releasing and Refunding Held Funds
**As a** settlement processor,  
**I want** to apply `Release` and `Refund` events for exact integer cent amounts against a `Funded` escrow,  
**so that** payouts reduce `held_cents`, credit `released_cents` or `refunded_cents`, and automatically close the escrow once `held_cents` reaches zero.

### US-3: Freezing and Unfreezing an Escrow
**As a** dispute resolution specialist,  
**I want** to freeze a `Funded` escrow to block payouts and later unfreeze it back to `Funded`,  
**so that** disputed funds cannot be released or refunded until the hold is lifted.

### US-4: Idempotent Event Replay
**As an** event-driven payment worker,  
**I want** re-applying an event with an already-recorded `event_id` to return the unchanged ledger in any state,  
**so that** network retries and duplicate message deliveries never double-spend funds or fail spuriously.

### US-5: Terminal Closure Enforcement
**As an** audit and compliance engineer,  
**I want** a `Closed` escrow to reject all new (non-duplicate) events,  
**so that** settled escrows remain immutable once all funds are disbursed.

---

## 4. EARS Requirements

### REQ-1: Escrow Initialization
- **REQ-1.1:** WHEN `open_escrow(principal_cents)` is called with `principal_cents > 0`, THE SYSTEM SHALL return `Ok(EscrowLedger)` with `principal_cents`, `held_cents == principal_cents`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState::Funded`, and an empty `applied_event_ids` vector.
- **REQ-1.2:** WHEN `open_escrow(principal_cents)` is called with `principal_cents <= 0`, THE SYSTEM SHALL return `Err(EscrowError::InvalidPrincipal { principal_cents })`.

### REQ-2: Idempotent Duplicate Event Handling
- **REQ-2.1:** WHEN `apply_escrow_event(ledger, event)` is called with an `event.event_id` already present in `ledger.applied_event_ids`, THE SYSTEM SHALL return `Ok(ledger.clone())` without modifying balances, state, or `applied_event_ids`, regardless of whether `ledger.state` is `Funded`, `Frozen`, or `Closed`.

### REQ-3: Closed State Rejection
- **REQ-3.1:** WHEN `apply_escrow_event(ledger, event)` is called with a non-duplicate `event.event_id` while `ledger.state == EscrowState::Closed`, THE SYSTEM SHALL return `Err(EscrowError::EscrowClosed)`.

### REQ-4: Freeze and Unfreeze Transitions
- **REQ-4.1:** WHEN `apply_escrow_event(ledger, event)` is called with a non-duplicate `ActionKind::Freeze` or `ActionKind::Unfreeze` event and `event.amount_cents != 0`, THE SYSTEM SHALL return `Err(EscrowError::InvalidAmount { action: event.action, amount_cents: event.amount_cents, held_cents: ledger.held_cents })`.
- **REQ-4.2:** WHEN `apply_escrow_event(ledger, event)` is called with a non-duplicate `ActionKind::Freeze` event, `event.amount_cents == 0`, and `ledger.state == EscrowState::Funded`, THE SYSTEM SHALL return `Ok(new_ledger)` with `state == EscrowState::Frozen`, unchanged cent balances, and `event.event_id` appended to `applied_event_ids`.
- **REQ-4.3:** WHEN `apply_escrow_event(ledger, event)` is called with a non-duplicate `ActionKind::Freeze` event while `ledger.state == EscrowState::Frozen`, THE SYSTEM SHALL return `Err(EscrowError::InvalidStateTransition { state: EscrowState::Frozen, action: ActionKind::Freeze })`.
- **REQ-4.4:** WHEN `apply_escrow_event(ledger, event)` is called with a non-duplicate `ActionKind::Unfreeze` event, `event.amount_cents == 0`, and `ledger.state == EscrowState::Frozen`, THE SYSTEM SHALL return `Ok(new_ledger)` with `state == EscrowState::Funded`, unchanged cent balances, and `event.event_id` appended to `applied_event_ids`.
- **REQ-4.5:** WHEN `apply_escrow_event(ledger, event)` is called with a non-duplicate `ActionKind::Unfreeze` event while `ledger.state == EscrowState::Funded`, THE SYSTEM SHALL return `Err(EscrowError::InvalidStateTransition { state: EscrowState::Funded, action: ActionKind::Unfreeze })`.

### REQ-5: Release and Refund Payouts
- **REQ-5.1:** WHEN `apply_escrow_event(ledger, event)` is called with a non-duplicate `ActionKind::Release` or `ActionKind::Refund` event while `ledger.state == EscrowState::Frozen`, THE SYSTEM SHALL return `Err(EscrowError::EscrowFrozen { action: event.action })`.
- **REQ-5.2:** WHEN `apply_escrow_event(ledger, event)` is called with a non-duplicate `ActionKind::Release` or `ActionKind::Refund` event while `ledger.state == EscrowState::Funded` and `event.amount_cents < 1` or `event.amount_cents > ledger.held_cents`, THE SYSTEM SHALL return `Err(EscrowError::InvalidAmount { action: event.action, amount_cents: event.amount_cents, held_cents: ledger.held_cents })`.
- **REQ-5.3:** WHEN `apply_escrow_event(ledger, event)` is called with a non-duplicate `ActionKind::Release` event while `ledger.state == EscrowState::Funded` and `1 <= event.amount_cents <= ledger.held_cents`, THE SYSTEM SHALL return `Ok(new_ledger)` with `held_cents == ledger.held_cents - event.amount_cents`, `released_cents == ledger.released_cents + event.amount_cents`, `refunded_cents == ledger.refunded_cents`, `event.event_id` appended to `applied_event_ids`, and `state == EscrowState::Closed` if and only if `new_ledger.held_cents == 0` (otherwise `EscrowState::Funded`).
- **REQ-5.4:** WHEN `apply_escrow_event(ledger, event)` is called with a non-duplicate `ActionKind::Refund` event while `ledger.state == EscrowState::Funded` and `1 <= event.amount_cents <= ledger.held_cents`, THE SYSTEM SHALL return `Ok(new_ledger)` with `held_cents == ledger.held_cents - event.amount_cents`, `refunded_cents == ledger.refunded_cents + event.amount_cents`, `released_cents == ledger.released_cents`, `event.event_id` appended to `applied_event_ids`, and `state == EscrowState::Closed` if and only if `new_ledger.held_cents == 0` (otherwise `EscrowState::Funded`).

### REQ-6: Arithmetic Safety, Conservation, and Purity
- **REQ-6.1:** THE SYSTEM SHALL perform all balance updates using exact `i64` checked integer arithmetic (`checked_sub` / `checked_add`), returning `Err(EscrowError::ArithmeticOverflow)` on overflow and never using floating-point arithmetic.
- **REQ-6.2:** THE SYSTEM SHALL maintain the conservation invariant `principal_cents == held_cents + released_cents + refunded_cents` after every valid `open_escrow` and `apply_escrow_event` call.
- **REQ-6.3:** THE SYSTEM SHALL NOT use `unwrap()`, `expect()`, or `panic!()` in `src/lib.rs`, and `apply_escrow_event` SHALL return a new `EscrowLedger` without mutating the input reference.

---

## 5. Acceptance Scenarios

#### Scenario: Open escrow with valid positive principal
- **GIVEN** a principal amount of `10_000` cents
- **WHEN** `open_escrow(10_000)` is called
- **THEN** it returns `Ok(ledger)` with `principal_cents == 10_000`, `held_cents == 10_000`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState::Funded`, and `applied_event_ids.is_empty()`

#### Scenario: Reject escrow opening with zero or negative principal
- **GIVEN** a principal amount of `0` or `-500` cents
- **WHEN** `open_escrow(principal_cents)` is called
- **THEN** it returns `Err(EscrowError::InvalidPrincipal { principal_cents })`

#### Scenario: Partial release keeps escrow funded
- **GIVEN** a `Funded` escrow with `principal_cents == 10_000` and `held_cents == 10_000`
- **WHEN** `apply_escrow_event` is called with `EscrowEvent { event_id: "rel-1".into(), action: ActionKind::Release, amount_cents: 4_000 }`
- **THEN** it returns `Ok(next)` with `held_cents == 6_000`, `released_cents == 4_000`, `refunded_cents == 0`, `state == EscrowState::Funded`, and `applied_event_ids == vec!["rel-1"]`

#### Scenario: Final refund draining held_cents closes escrow
- **GIVEN** a `Funded` escrow with `principal_cents == 10_000`, `held_cents == 6_000`, `released_cents == 4_000`, and `refunded_cents == 0`
- **WHEN** `apply_escrow_event` is called with `EscrowEvent { event_id: "ref-1".into(), action: ActionKind::Refund, amount_cents: 6_000 }`
- **THEN** it returns `Ok(next)` with `held_cents == 0`, `released_cents == 4_000`, `refunded_cents == 6_000`, `state == EscrowState::Closed`, and `applied_event_ids` ending in `"ref-1"`

#### Scenario: Freeze blocks payouts until unfrozen
- **GIVEN** a `Funded` escrow with `held_cents == 5_000`
- **WHEN** `Freeze` with `amount_cents == 0` is applied, followed by `Release` with `amount_cents == 1_000`, followed by `Refund` with `amount_cents == 1_000`, followed by `Unfreeze` with `amount_cents == 0`, followed by `Release` with `amount_cents == 1_000`
- **THEN** `Freeze` succeeds and sets `state == EscrowState::Frozen`; both `Release` and `Refund` while `Frozen` return `Err(EscrowError::EscrowFrozen { .. })`; `Unfreeze` succeeds and restores `state == EscrowState::Funded`; and the final `Release` succeeds with `held_cents == 4_000` and `released_cents == 1_000`

#### Scenario: Freeze and Unfreeze reject non-zero amounts
- **GIVEN** a `Funded` escrow (for `Freeze`) or a `Frozen` escrow (for `Unfreeze`)
- **WHEN** `apply_escrow_event` is called with `amount_cents == 100` or `amount_cents == -1`
- **THEN** it returns `Err(EscrowError::InvalidAmount { .. })`

#### Scenario: Release and Refund reject out-of-range amounts
- **GIVEN** a `Funded` escrow with `held_cents == 5_000`
- **WHEN** `apply_escrow_event` is called with `ActionKind::Release` or `ActionKind::Refund` and `amount_cents` equal to `0`, `-10`, or `5_001`
- **THEN** it returns `Err(EscrowError::InvalidAmount { .. })`

#### Scenario: Duplicate event_id is idempotent in Funded, Frozen, and Closed states
- **GIVEN** an escrow in `Funded`, `Frozen`, or `Closed` state whose `applied_event_ids` already contains `"evt-1"`
- **WHEN** `apply_escrow_event` is called again with `event_id == "evt-1"`
- **THEN** it returns `Ok(ledger.clone())` with identical balances, state, and `applied_event_ids`

#### Scenario: Closed escrow rejects any new event
- **GIVEN** a `Closed` escrow with `held_cents == 0`
- **WHEN** `apply_escrow_event` is called with a previously unseen `event_id` for any `ActionKind` (`Release`, `Refund`, `Freeze`, or `Unfreeze`)
- **THEN** it returns `Err(EscrowError::EscrowClosed)`
