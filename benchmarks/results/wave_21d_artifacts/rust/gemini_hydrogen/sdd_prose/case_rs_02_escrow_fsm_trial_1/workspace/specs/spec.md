# Specification: `escrow_rs`

## 1. Overview

`escrow_rs` is a Rust (2024 edition) library crate located at `src/lib.rs` with integration tests at `tests/escrow_test.rs`. It implements a deterministic, integer-only escrow ledger state machine supporting idempotent event application, fund freezing/unfreezing, partial or full releases and refunds, and strict conservation of monetary cents.

## 2. Persona User Stories

- **As a** marketplace platform operator, **I want** to open an escrow ledger with a strictly positive integer cent principal, **so that** funds are tracked without floating-point rounding errors.
- **As a** payment processor, **I want** `apply_escrow_event` to be idempotent on `event_id` across all states (including `Frozen` and `Closed`), **so that** retried webhook or queue deliveries never double-spend or fail spuriously.
- **As a** compliance officer, **I want** to freeze and unfreeze an active escrow account with zero-amount control events, **so that** payouts are blocked during disputes and resumed once resolved.
- **As a** settlement engine, **I want** releases and refunds to be validated against `Funded` state and available `held_cents` and automatically transition the escrow to `Closed` when `held_cents == 0`, **so that** total principal is strictly conserved (`held_cents + released_cents + refunded_cents == principal_cents`).

## 3. Public API Signatures

Target file: `src/lib.rs` (Rust 2024 edition).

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
    InvalidPrincipal,
    EscrowClosed,
    InvalidAmount,
    InsufficientFunds,
    InvalidStateTransition,
    Overflow,
}

pub fn open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>

pub fn apply_escrow_event(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError>
```

## 4. EARS Requirements

### 4.1 Escrow Initialization (`open_escrow`)
- **REQ-01**: WHEN `open_escrow(principal_cents)` is called with `principal_cents <= 0`, THE SYSTEM SHALL return `Err(EscrowError::InvalidPrincipal)`.
- **REQ-02**: WHEN `open_escrow(principal_cents)` is called with `principal_cents > 0`, THE SYSTEM SHALL return `Ok(EscrowLedger)` with `principal_cents`, `held_cents == principal_cents`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState::Funded`, and `applied_event_ids` empty.

### 4.2 Idempotency & Closed State
- **REQ-03**: WHEN `apply_escrow_event(ledger, event)` is called and `event.event_id` is already present in `ledger.applied_event_ids`, THE SYSTEM SHALL return `Ok(ledger.clone())` unchanged, regardless of whether `ledger.state` is `Funded`, `Frozen`, or `Closed`.
- **REQ-04**: WHEN `apply_escrow_event(ledger, event)` is called with a non-duplicate `event_id` and `ledger.state == EscrowState::Closed`, THE SYSTEM SHALL return `Err(EscrowError::EscrowClosed)`.

### 4.3 Freeze & Unfreeze Control Events
- **REQ-05**: WHEN `event.action` is `ActionKind::Freeze` or `ActionKind::Unfreeze` and `event.amount_cents != 0`, THE SYSTEM SHALL return `Err(EscrowError::InvalidAmount)`.
- **REQ-06**: WHEN `event.action == ActionKind::Freeze`, `event.amount_cents == 0`, and `ledger.state == EscrowState::Funded` (with non-duplicate `event_id`), THE SYSTEM SHALL return a new `EscrowLedger` with `state == EscrowState::Frozen`, unchanged balances, and `event.event_id` appended to `applied_event_ids`.
- **REQ-07**: WHEN `event.action == ActionKind::Freeze` and `ledger.state == EscrowState::Frozen` (with non-duplicate `event_id`), THE SYSTEM SHALL return `Err(EscrowError::InvalidStateTransition)`.
- **REQ-08**: WHEN `event.action == ActionKind::Unfreeze`, `event.amount_cents == 0`, and `ledger.state == EscrowState::Frozen` (with non-duplicate `event_id`), THE SYSTEM SHALL return a new `EscrowLedger` with `state == EscrowState::Funded`, unchanged balances, and `event.event_id` appended to `applied_event_ids`.
- **REQ-09**: WHEN `event.action == ActionKind::Unfreeze` and `ledger.state == EscrowState::Funded` (with non-duplicate `event_id`), THE SYSTEM SHALL return `Err(EscrowError::InvalidStateTransition)`.

### 4.4 Release & Refund Payout Events
- **REQ-10**: WHEN `event.action` is `ActionKind::Release` or `ActionKind::Refund` and `ledger.state != EscrowState::Funded` (with non-duplicate `event_id`), THE SYSTEM SHALL return `Err(...)` (`EscrowError::InvalidStateTransition` when `Frozen`, `EscrowError::EscrowClosed` when `Closed`).
- **REQ-11**: WHEN `event.action` is `ActionKind::Release` or `ActionKind::Refund` and `event.amount_cents <= 0`, THE SYSTEM SHALL return `Err(EscrowError::InvalidAmount)`.
- **REQ-12**: WHEN `event.action` is `ActionKind::Release` or `ActionKind::Refund` and `event.amount_cents > ledger.held_cents`, THE SYSTEM SHALL return `Err(EscrowError::InsufficientFunds)`.
- **REQ-13**: WHEN `event.action == ActionKind::Release`, `ledger.state == EscrowState::Funded`, and `1 <= event.amount_cents <= ledger.held_cents` (with non-duplicate `event_id`), THE SYSTEM SHALL subtract `event.amount_cents` from `held_cents`, add `event.amount_cents` to `released_cents` using checked integer arithmetic, append `event.event_id` to `applied_event_ids`, and set `state` to `EscrowState::Closed` if and only if the new `held_cents == 0` (otherwise keeping `EscrowState::Funded`).
- **REQ-14**: WHEN `event.action == ActionKind::Refund`, `ledger.state == EscrowState::Funded`, and `1 <= event.amount_cents <= ledger.held_cents` (with non-duplicate `event_id`), THE SYSTEM SHALL subtract `event.amount_cents` from `held_cents`, add `event.amount_cents` to `refunded_cents` using checked integer arithmetic, append `event.event_id` to `applied_event_ids`, and set `state` to `EscrowState::Closed` if and only if the new `held_cents == 0` (otherwise keeping `EscrowState::Funded`).

### 4.5 Safety & Invariants
- **REQ-15**: THE SYSTEM SHALL NOT use `unwrap()`, `expect()`, `panic!()`, or floating-point arithmetic anywhere in `src/lib.rs`.
- **REQ-16**: THE SYSTEM SHALL preserve `ledger.held_cents + ledger.released_cents + ledger.refunded_cents == ledger.principal_cents` after every successful operation.

## 5. Acceptance Scenarios

#### Scenario: Open escrow with valid positive principal
GIVEN a principal of `10_000` cents
WHEN `open_escrow(10_000)` is called
THEN it returns `Ok(ledger)` with `principal_cents == 10_000`, `held_cents == 10_000`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState::Funded`, and empty `applied_event_ids`.

#### Scenario: Reject non-positive principal on open
GIVEN a principal of `0` or `-500` cents
WHEN `open_escrow(principal)` is called
THEN it returns `Err(EscrowError::InvalidPrincipal)`.

#### Scenario: Partial release followed by full refund closes escrow
GIVEN a `Funded` escrow with `held_cents == 10_000`
WHEN `apply_escrow_event` is called with `Release` of `4_000` (`event_id: "e1"`) and then `Refund` of `6_000` (`event_id: "e2"`)
THEN after `e1`, `held_cents == 6_000`, `released_cents == 4_000`, `state == EscrowState::Funded`; and after `e2`, `held_cents == 0`, `refunded_cents == 6_000`, `state == EscrowState::Closed`, and `applied_event_ids == vec!["e1", "e2"]`.

#### Scenario: Duplicate event_id is idempotent in any state including Closed
GIVEN a `Closed` escrow whose `applied_event_ids` contains `"e2"`
WHEN `apply_escrow_event` is called again with `event_id: "e2"`
THEN it returns `Ok(ledger.clone())` without error and without modifying balances or `applied_event_ids`.

#### Scenario: Closed escrow rejects new events
GIVEN a `Closed` escrow
WHEN `apply_escrow_event` is called with a new `event_id: "e3"`
THEN it returns `Err(EscrowError::EscrowClosed)`.

#### Scenario: Freeze blocks payouts until Unfreeze
GIVEN a `Funded` escrow with `held_cents == 5_000`
WHEN `Freeze` (`amount_cents: 0`, `event_id: "f1"`) is applied
THEN `state` becomes `EscrowState::Frozen`; a subsequent `Release` (`event_id: "r1"`) returns `Err(EscrowError::InvalidStateTransition)`; and after `Unfreeze` (`amount_cents: 0`, `event_id: "u1"`), `state` returns to `EscrowState::Funded` and `Release` (`event_id: "r2"`) succeeds.

#### Scenario: Freeze or Unfreeze with non-zero amount fails
GIVEN a `Funded` escrow
WHEN `Freeze` is called with `amount_cents: 100`
THEN it returns `Err(EscrowError::InvalidAmount)`.

#### Scenario: Payout exceeding held_cents or non-positive fails
GIVEN a `Funded` escrow with `held_cents == 5_000`
WHEN `Release` is called with `amount_cents: 5_001` or `amount_cents: 0`
THEN it returns `Err(EscrowError::InsufficientFunds)` for `5_001` and `Err(EscrowError::InvalidAmount)` for `0`.
