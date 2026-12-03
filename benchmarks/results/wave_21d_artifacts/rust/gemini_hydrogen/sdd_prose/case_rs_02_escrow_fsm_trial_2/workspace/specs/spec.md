# Specification: `escrow_rs`

## 1. Overview

`escrow_rs` is a Rust 2024 edition library crate (`src/lib.rs`) with an integration test suite (`tests/escrow_test.rs`) that models a deterministic, idempotent, integer-cent escrow ledger. All monetary amounts are represented as exact `i64` cents with strict conservation (`principal_cents == held_cents + released_cents + refunded_cents`) and explicit `Result<T, EscrowError>` error handling without `unwrap()`, `expect()`, or `panic!` in library code.

---

## 2. Public API Signatures

Crate: `escrow_rs` (`src/lib.rs`)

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
    ClosedLedger,
    InvalidStateForAction { state: EscrowState, action: ActionKind },
    InvalidAmount { action: ActionKind, amount_cents: i64, held_cents: i64 },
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
As a **marketplace platform**, I want to open an escrow ledger with a strictly positive principal amount in integer cents, so that funds are held safely in a `Funded` state with zero released or refunded cents.

### US-2: Idempotent Event Application
As a **payment webhook processor**, I want duplicate `event_id` deliveries to return the existing ledger unchanged in any state (`Funded`, `Frozen`, or `Closed`), so that retried messages never double-apply payouts or fail spuriously.

### US-3: Releasing and Refunding Funds
As an **escrow operator**, I want to release or refund partial or full held amounts while the ledger is `Funded`, so that funds are accurately conserved and the ledger automatically transitions to `Closed` if and only if `held_cents` reaches `0`.

### US-4: Freezing and Unfreezing Disputes
As a **dispute resolution officer**, I want to freeze a `Funded` escrow and later unfreeze a `Frozen` escrow with `amount_cents == 0`, so that payouts are blocked during an active dispute and can resume once resolved.

### US-5: Terminal Closed Enforcement
As an **auditor**, I want a `Closed` escrow ledger to reject all new (non-duplicate) events, so that settled ledgers remain immutable.

---

## 4. EARS Requirements

- **REQ-01 (Open Escrow Validation):** WHEN `open_escrow(principal_cents)` is called with `principal_cents <= 0`, THE SYSTEM SHALL return `Err(EscrowError::InvalidPrincipal { principal_cents })`.
- **REQ-02 (Open Escrow Initialization):** WHEN `open_escrow(principal_cents)` is called with `principal_cents > 0`, THE SYSTEM SHALL return `Ok(EscrowLedger)` with `held_cents == principal_cents`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState::Funded`, and an empty `applied_event_ids` vector.
- **REQ-03 (Idempotent Duplicate Handling):** WHEN `apply_escrow_event(ledger, event)` is called with an `event.event_id` already present in `ledger.applied_event_ids`, THE SYSTEM SHALL return `Ok(ledger.clone())` unchanged regardless of whether `ledger.state` is `Funded`, `Frozen`, or `Closed`.
- **REQ-04 (Closed Ledger Rejection):** WHEN `apply_escrow_event(ledger, event)` is called on a ledger in `EscrowState::Closed` with a non-duplicate `event.event_id`, THE SYSTEM SHALL return `Err(EscrowError::ClosedLedger)`.
- **REQ-05 (Freeze/Unfreeze Zero-Amount Rule):** WHEN `apply_escrow_event(ledger, event)` is called with `ActionKind::Freeze` or `ActionKind::Unfreeze` and `event.amount_cents != 0` (for a non-duplicate event on a non-closed ledger), THE SYSTEM SHALL return `Err(EscrowError::InvalidAmount { .. })`.
- **REQ-06 (Freeze State Transition):** WHEN `apply_escrow_event(ledger, event)` is called with `ActionKind::Freeze`, `event.amount_cents == 0`, and `ledger.state == EscrowState::Funded` (non-duplicate), THE SYSTEM SHALL transition `state` to `EscrowState::Frozen`, append `event.event_id` to `applied_event_ids`, and return `Ok(new_ledger)`. WHEN `ledger.state == EscrowState::Frozen`, THE SYSTEM SHALL return `Err(EscrowError::InvalidStateForAction { .. })`.
- **REQ-07 (Unfreeze State Transition):** WHEN `apply_escrow_event(ledger, event)` is called with `ActionKind::Unfreeze`, `event.amount_cents == 0`, and `ledger.state == EscrowState::Frozen` (non-duplicate), THE SYSTEM SHALL transition `state` to `EscrowState::Funded`, append `event.event_id` to `applied_event_ids`, and return `Ok(new_ledger)`. WHEN `ledger.state == EscrowState::Funded`, THE SYSTEM SHALL return `Err(EscrowError::InvalidStateForAction { .. })`.
- **REQ-08 (Payout State Restriction):** WHEN `apply_escrow_event(ledger, event)` is called with `ActionKind::Release` or `ActionKind::Refund` on a `Frozen` ledger (non-duplicate), THE SYSTEM SHALL return `Err(EscrowError::InvalidStateForAction { .. })`.
- **REQ-09 (Payout Amount Bounds):** WHEN `apply_escrow_event(ledger, event)` is called with `ActionKind::Release` or `ActionKind::Refund` on a `Funded` ledger (non-duplicate) and `event.amount_cents < 1` or `event.amount_cents > ledger.held_cents`, THE SYSTEM SHALL return `Err(EscrowError::InvalidAmount { .. })`.
- **REQ-10 (Release Accounting & Auto-Close):** WHEN `apply_escrow_event(ledger, event)` is called with `ActionKind::Release` on a `Funded` ledger (non-duplicate) with `1 <= event.amount_cents <= ledger.held_cents`, THE SYSTEM SHALL subtract `event.amount_cents` from `held_cents`, add `event.amount_cents` to `released_cents`, append `event.event_id` to `applied_event_ids`, and set `state` to `EscrowState::Closed` if and only if the resulting `held_cents == 0` (otherwise keeping `EscrowState::Funded`).
- **REQ-11 (Refund Accounting & Auto-Close):** WHEN `apply_escrow_event(ledger, event)` is called with `ActionKind::Refund` on a `Funded` ledger (non-duplicate) with `1 <= event.amount_cents <= ledger.held_cents`, THE SYSTEM SHALL subtract `event.amount_cents` from `held_cents`, add `event.amount_cents` to `refunded_cents`, append `event.event_id` to `applied_event_ids`, and set `state` to `EscrowState::Closed` if and only if the resulting `held_cents == 0` (otherwise keeping `EscrowState::Funded`).
- **REQ-12 (Conservation & Error-Safety):** THE SYSTEM SHALL preserve `principal_cents == held_cents + released_cents + refunded_cents` across all valid operations using exact `i64` integer arithmetic and SHALL NOT use `unwrap()`, `expect()`, or `panic!` in `src/lib.rs`.

---

## 5. Acceptance Scenarios

#### Scenario: Open escrow with valid positive principal
- **GIVEN** a positive principal of `10_000` cents
- **WHEN** `open_escrow(10_000)` is called
- **THEN** it returns `Ok(ledger)` with `principal_cents == 10_000`, `held_cents == 10_000`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState::Funded`, and `applied_event_ids.is_empty()`.

#### Scenario: Reject non-positive principal on open
- **GIVEN** a principal of `0` or `-500` cents
- **WHEN** `open_escrow(principal)` is called
- **THEN** it returns `Err(EscrowError::InvalidPrincipal { .. })`.

#### Scenario: Partial release followed by full refund closes escrow
- **GIVEN** a `Funded` ledger with `principal_cents == 10_000` and `held_cents == 10_000`
- **WHEN** a `Release` event of `4_000` cents (`evt-1`) is applied, followed by a `Refund` event of `6_000` cents (`evt-2`)
- **THEN** after `evt-1`, `held_cents == 6_000`, `released_cents == 4_000`, `refunded_cents == 0`, and `state == EscrowState::Funded`; after `evt-2`, `held_cents == 0`, `released_cents == 4_000`, `refunded_cents == 6_000`, `state == EscrowState::Closed`, and `applied_event_ids == vec!["evt-1", "evt-2"]`.

#### Scenario: Duplicate event_id is idempotent in Funded, Frozen, and Closed states
- **GIVEN** a ledger where `evt-1` has already been applied, and the ledger is in `Funded`, `Frozen`, or `Closed` state
- **WHEN** `apply_escrow_event` is called again with `event_id == "evt-1"` (even if `state == EscrowState::Closed`)
- **THEN** it returns `Ok(ledger.clone())` with all fields and `applied_event_ids` unchanged.

#### Scenario: Closed ledger rejects new events
- **GIVEN** a ledger in `EscrowState::Closed`
- **WHEN** `apply_escrow_event` is called with a new `event_id` not in `applied_event_ids`
- **THEN** it returns `Err(EscrowError::ClosedLedger)`.

#### Scenario: Freeze blocks payouts until Unfreeze
- **GIVEN** a `Funded` ledger with `held_cents == 5_000`
- **WHEN** `Freeze` (`amount_cents: 0`) is applied, then `Release` (`amount_cents: 1_000`) is attempted, then `Unfreeze` (`amount_cents: 0`) is applied, then `Release` (`amount_cents: 1_000`) is applied
- **THEN** `Freeze` transitions state to `Frozen`, the `Release` while `Frozen` returns `Err`, `Unfreeze` transitions state back to `Funded`, and the subsequent `Release` succeeds with `held_cents == 4_000` and `released_cents == 1_000`.

#### Scenario: Freeze or Unfreeze with non-zero amount fails
- **GIVEN** a `Funded` or `Frozen` ledger
- **WHEN** `Freeze` or `Unfreeze` is applied with `amount_cents != 0`
- **THEN** it returns `Err(EscrowError::InvalidAmount { .. })`.

#### Scenario: Release or Refund out of bounds fails
- **GIVEN** a `Funded` ledger with `held_cents == 5_000`
- **WHEN** `Release` or `Refund` is called with `amount_cents == 0`, `amount_cents == -100`, or `amount_cents == 5_001`
- **THEN** it returns `Err(EscrowError::InvalidAmount { .. })`.
