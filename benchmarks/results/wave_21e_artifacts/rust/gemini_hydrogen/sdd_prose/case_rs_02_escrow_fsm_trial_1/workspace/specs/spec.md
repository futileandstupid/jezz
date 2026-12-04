# Specification: escrow_rs

## 1. Overview
`escrow_rs` is a Rust (2024 edition) library crate providing deterministic, integer-cent escrow ledger management in `src/lib.rs`, with integration tests in `tests/escrow_test.rs`. All monetary amounts are represented as `i64` cents with strict conservation of principal (`principal_cents == held_cents + released_cents + refunded_cents`) and explicit `Result<T, EscrowError>` error handling without `unwrap()`, `expect()`, or `panic!` in library code.

## 2. Public API Signatures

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
    // Explicit domain error variants for invalid principal, closed state,
    // invalid state transitions, and invalid event amounts.
}

pub fn open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>

pub fn apply_escrow_event(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError>
```

## 3. User Stories

- **US-1 (Escrow Creation):** As an escrow initiator, I want to open an escrow ledger with a positive integer principal in cents, so that funds are tracked accurately from initialization without floating-point rounding errors.
- **US-2 (Idempotent Event Processing):** As a payment processor, I want duplicate event IDs to be safely ignored regardless of current escrow state, so that retried webhook or queue deliveries never double-apply payouts or fail spuriously.
- **US-3 (Partial and Full Payouts):** As an escrow arbiter, I want to release or refund portions or all of the held balance while funded, so that funds are conserved and the escrow closes automatically when the held balance reaches zero.
- **US-4 (Dispute Freeze and Unfreeze):** As a compliance officer, I want to freeze a funded escrow to block payouts and unfreeze it once resolved, so that disputed funds cannot be released or refunded until cleared.

## 4. EARS Requirements

- **REQ-1 (Open Escrow Validation):** WHEN `open_escrow(principal_cents)` is called with `principal_cents <= 0`, THE SYSTEM SHALL return `Err(EscrowError)`.
- **REQ-2 (Open Escrow Initialization):** WHEN `open_escrow(principal_cents)` is called with `principal_cents > 0`, THE SYSTEM SHALL return `Ok(EscrowLedger)` with `held_cents == principal_cents`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState::Funded`, and an empty `applied_event_ids` vector.
- **REQ-3 (Idempotency Across All States):** WHEN `apply_escrow_event(ledger, event)` is called with an `event.event_id` already present in `ledger.applied_event_ids`, THE SYSTEM SHALL return `Ok(ledger.clone())` unchanged in any `EscrowState` (`Funded`, `Frozen`, or `Closed`).
- **REQ-4 (Closed State Rejection):** WHEN `apply_escrow_event(ledger, event)` is called on a ledger in `EscrowState::Closed` with a non-duplicate `event.event_id`, THE SYSTEM SHALL return `Err(EscrowError)`.
- **REQ-5 (Freeze/Unfreeze Zero-Amount Rule):** WHEN `event.action` is `ActionKind::Freeze` or `ActionKind::Unfreeze` and `event.amount_cents != 0`, THE SYSTEM SHALL return `Err(EscrowError)`.
- **REQ-6 (Freeze Transition):** WHEN `apply_escrow_event` receives a non-duplicate `ActionKind::Freeze` with `amount_cents == 0` on a ledger in `EscrowState::Funded`, THE SYSTEM SHALL transition `state` to `EscrowState::Frozen`, append `event.event_id` to `applied_event_ids`, and preserve all cent balances; IF `ledger.state` is not `EscrowState::Funded`, THEN THE SYSTEM SHALL return `Err(EscrowError)`.
- **REQ-7 (Unfreeze Transition):** WHEN `apply_escrow_event` receives a non-duplicate `ActionKind::Unfreeze` with `amount_cents == 0` on a ledger in `EscrowState::Frozen`, THE SYSTEM SHALL transition `state` to `EscrowState::Funded`, append `event.event_id` to `applied_event_ids`, and preserve all cent balances; IF `ledger.state` is not `EscrowState::Frozen`, THEN THE SYSTEM SHALL return `Err(EscrowError)`.
- **REQ-8 (Payout State Guard):** WHEN `event.action` is `ActionKind::Release` or `ActionKind::Refund` and `ledger.state` is `EscrowState::Frozen` or `EscrowState::Closed` (for a non-duplicate `event_id`), THE SYSTEM SHALL return `Err(EscrowError)`.
- **REQ-9 (Payout Amount Bounds):** WHEN `event.action` is `ActionKind::Release` or `ActionKind::Refund` on a ledger in `EscrowState::Funded` and `event.amount_cents < 1` or `event.amount_cents > ledger.held_cents`, THE SYSTEM SHALL return `Err(EscrowError)`.
- **REQ-10 (Payout Balance Update & Auto-Close):** WHEN `apply_escrow_event` applies a valid `ActionKind::Release` or `ActionKind::Refund` on `EscrowState::Funded`, THE SYSTEM SHALL subtract `event.amount_cents` from `held_cents`, add `event.amount_cents` to `released_cents` (for `Release`) or `refunded_cents` (for `Refund`), append `event.event_id` to `applied_event_ids`, and set `state` to `EscrowState::Closed` if and only if the resulting `held_cents == 0` (otherwise keeping `EscrowState::Funded`).
- **REQ-11 (Safety & Arithmetic Conservation):** THE SYSTEM SHALL use exact `i64` integer arithmetic, conserve `principal_cents == held_cents + released_cents + refunded_cents` across all valid transitions, and avoid `unwrap()`, `expect()`, or `panic!` in `src/lib.rs`.

## 5. Acceptance Scenarios

#### Scenario: Open escrow with valid and invalid principals
- **GIVEN** a positive principal `10000` cents and non-positive principals `0` and `-500` cents
- **WHEN** `open_escrow` is called for each value
- **THEN** `open_escrow(10000)` returns `Ok(ledger)` with `principal_cents == 10000`, `held_cents == 10000`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState::Funded`, and `applied_event_ids.is_empty()`
- **AND** `open_escrow(0)` and `open_escrow(-500)` both return `Err(EscrowError)`.

#### Scenario: Partial release followed by remaining refund closes escrow
- **GIVEN** a `Funded` ledger with `principal_cents == 1000` and `held_cents == 1000`
- **WHEN** `apply_escrow_event` is called with `Release` of `400` cents (`event_id: "evt-1"`) and then `Refund` of `600` cents (`event_id: "evt-2"`)
- **THEN** after `evt-1`, `held_cents == 600`, `released_cents == 400`, `refunded_cents == 0`, `state == EscrowState::Funded`, and `applied_event_ids == vec!["evt-1"]`
- **AND** after `evt-2`, `held_cents == 0`, `released_cents == 400`, `refunded_cents == 600`, `state == EscrowState::Closed`, and `applied_event_ids == vec!["evt-1", "evt-2"]`.

#### Scenario: Duplicate event_id is idempotent in Funded, Frozen, and Closed states
- **GIVEN** a ledger that has already applied `"evt-1"` and is currently in `Funded`, `Frozen`, or `Closed` state
- **WHEN** `apply_escrow_event` is called again with `event_id: "evt-1"`
- **THEN** it returns `Ok(ledger.clone())` with no changes to balances, `state`, or `applied_event_ids`.

#### Scenario: Closed ledger rejects new events
- **GIVEN** a ledger in `EscrowState::Closed`
- **WHEN** `apply_escrow_event` is called with a new `event_id` for any `ActionKind` (`Release`, `Refund`, `Freeze`, or `Unfreeze`)
- **THEN** it returns `Err(EscrowError)`.

#### Scenario: Freeze blocks payouts until Unfreeze
- **GIVEN** a `Funded` ledger with `held_cents == 500`
- **WHEN** `Freeze` (`amount_cents: 0`) is applied
- **THEN** `state` becomes `EscrowState::Frozen`
- **AND** subsequent `Release` or `Refund` events with new `event_id`s return `Err(EscrowError)`
- **AND** when `Unfreeze` (`amount_cents: 0`) is applied, `state` returns to `EscrowState::Funded` and payouts succeed.

#### Scenario: Invalid amounts are rejected
- **GIVEN** a `Funded` ledger with `held_cents == 500`
- **WHEN** `Freeze` or `Unfreeze` is called with `amount_cents != 0`, OR `Release` or `Refund` is called with `amount_cents <= 0` or `amount_cents > 500`
- **THEN** `apply_escrow_event` returns `Err(EscrowError)` without mutating the ledger.
