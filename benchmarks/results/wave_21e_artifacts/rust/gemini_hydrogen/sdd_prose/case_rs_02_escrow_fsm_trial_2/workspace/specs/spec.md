# Specification: `escrow_rs` Escrow Ledger Crate

## Overview

`escrow_rs` is a Rust 2024 edition library crate (`src/lib.rs`) with integration tests (`tests/escrow_test.rs`) that manages an immutable-style, event-driven escrow ledger using exact integer cent arithmetic (`i64`) and explicit `Result<T, EscrowError>` error handling without `unwrap()`, `expect()`, or `panic!` in library code.

## Public API & Signatures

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
    // Explicit error variants for invalid principal, closed ledger, invalid state transition,
    // invalid amount, and arithmetic overflow.
}

pub fn open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>

pub fn apply_escrow_event(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError>
```

## User Stories

### Story 1: Opening an Escrow Account
As an escrow platform operator, I want to initialize an escrow ledger with a strictly positive principal in integer cents, so that funds are accurately tracked from creation with conservation of cents.

### Story 2: Releasing and Refunding Held Funds
As an escrow settlement service, I want to apply partial or full `Release` and `Refund` events against a `Funded` escrow, so that payouts never exceed held funds and the escrow automatically transitions to `Closed` when `held_cents` reaches `0`.

### Story 3: Freezing and Unfreezing an Escrow
As a compliance or dispute-resolution officer, I want to freeze a `Funded` escrow and unfreeze a `Frozen` escrow using zero-amount control events, so that payouts are blocked during disputes without altering held balances.

### Story 4: Idempotent Event Application and Closed-State Protection
As a distributed payment processor, I want duplicate `event_id` submissions to return the existing ledger unchanged in any state and new events on a `Closed` ledger to be rejected, so that retries are safe and finalized escrows remain immutable.

## EARS Requirements

1. **REQ-1 (Opening Escrow - Valid Principal):** WHEN `open_escrow(principal_cents)` is called with `principal_cents > 0`, THE SYSTEM SHALL return `Ok(EscrowLedger)` with `principal_cents`, `held_cents == principal_cents`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState::Funded`, and `applied_event_ids` empty.
2. **REQ-2 (Opening Escrow - Invalid Principal):** WHEN `open_escrow(principal_cents)` is called with `principal_cents <= 0`, THE SYSTEM SHALL return `Err(EscrowError)`.
3. **REQ-3 (Idempotent Duplicate Event):** WHEN `apply_escrow_event(ledger, event)` is called and `event.event_id` is already present in `ledger.applied_event_ids` in any `EscrowState` (`Funded`, `Frozen`, or `Closed`), THE SYSTEM SHALL return `Ok(ledger.clone())` without modifying balances, state, or `applied_event_ids`.
4. **REQ-4 (Closed Ledger Rejection):** WHEN `apply_escrow_event(ledger, event)` is called with a non-duplicate `event_id` and `ledger.state == EscrowState::Closed`, THE SYSTEM SHALL return `Err(EscrowError)`.
5. **REQ-5 (Zero-Amount Control Events):** WHEN `apply_escrow_event(ledger, event)` is called with `ActionKind::Freeze` or `ActionKind::Unfreeze` and `event.amount_cents != 0`, THE SYSTEM SHALL return `Err(EscrowError)`.
6. **REQ-6 (Freeze Transition):** WHEN `apply_escrow_event(ledger, event)` is called with a non-duplicate `event_id`, `ActionKind::Freeze`, `event.amount_cents == 0`, and `ledger.state == EscrowState::Funded`, THE SYSTEM SHALL return `Ok` with `state == EscrowState::Frozen`, unchanged balances, and `event.event_id` appended to `applied_event_ids`.
7. **REQ-7 (Unfreeze Transition):** WHEN `apply_escrow_event(ledger, event)` is called with a non-duplicate `event_id`, `ActionKind::Unfreeze`, `event.amount_cents == 0`, and `ledger.state == EscrowState::Frozen`, THE SYSTEM SHALL return `Ok` with `state == EscrowState::Funded`, unchanged balances, and `event.event_id` appended to `applied_event_ids`.
8. **REQ-8 (Invalid Freeze/Unfreeze State):** WHEN `apply_escrow_event(ledger, event)` is called with a non-duplicate `event_id` for `ActionKind::Freeze` while `ledger.state == EscrowState::Frozen`, OR `ActionKind::Unfreeze` while `ledger.state == EscrowState::Funded`, THE SYSTEM SHALL return `Err(EscrowError)`.
9. **REQ-9 (Payout State Restriction):** WHEN `apply_escrow_event(ledger, event)` is called with a non-duplicate `event_id` and `ActionKind::Release` or `ActionKind::Refund` while `ledger.state != EscrowState::Funded` (`Frozen` or `Closed`), THE SYSTEM SHALL return `Err(EscrowError)`.
10. **REQ-10 (Payout Amount Bounds):** WHEN `apply_escrow_event(ledger, event)` is called on a `Funded` ledger with `ActionKind::Release` or `ActionKind::Refund` and `event.amount_cents < 1` or `event.amount_cents > ledger.held_cents`, THE SYSTEM SHALL return `Err(EscrowError)`.
11. **REQ-11 (Payout Balance Conservation & Auto-Close):** WHEN `apply_escrow_event(ledger, event)` is called on a `Funded` ledger with a non-duplicate `event_id`, `ActionKind::Release` or `ActionKind::Refund`, and `1 <= event.amount_cents <= ledger.held_cents`, THE SYSTEM SHALL subtract `event.amount_cents` from `held_cents`, add `event.amount_cents` to `released_cents` (for `Release`) or `refunded_cents` (for `Refund`), append `event.event_id` to `applied_event_ids`, set `state` to `EscrowState::Closed` if and only if the new `held_cents == 0` (otherwise keeping `EscrowState::Funded`), and preserve `held_cents + released_cents + refunded_cents == principal_cents`.
12. **REQ-12 (Safety & Panics):** THE SYSTEM SHALL perform all arithmetic using checked integer operations and SHALL NOT use `unwrap()`, `expect()`, or `panic!` in `src/lib.rs`.

## Acceptance Scenarios

#### Scenario: Open escrow with positive principal
- GIVEN a principal of `10_000` cents
- WHEN `open_escrow(10_000)` is called
- THEN it returns `Ok(ledger)` with `principal_cents == 10_000`, `held_cents == 10_000`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState::Funded`, and `applied_event_ids.is_empty()`.

#### Scenario: Reject non-positive principal on open
- GIVEN a principal of `0` or `-500` cents
- WHEN `open_escrow(principal)` is called
- THEN it returns `Err(EscrowError)`.

#### Scenario: Partial release followed by full refund closes escrow
- GIVEN a `Funded` ledger with `principal_cents == 10_000` and `held_cents == 10_000`
- WHEN a `Release` event `"evt-1"` for `4_000` cents is applied, followed by a `Refund` event `"evt-2"` for `6_000` cents
- THEN after `"evt-1"`, `held_cents == 6_000`, `released_cents == 4_000`, `refunded_cents == 0`, and `state == EscrowState::Funded`
- AND after `"evt-2"`, `held_cents == 0`, `released_cents == 4_000`, `refunded_cents == 6_000`, `state == EscrowState::Closed`, and `applied_event_ids == vec!["evt-1", "evt-2"]`.

#### Scenario: Freeze blocks payouts until unfrozen
- GIVEN a `Funded` ledger with `held_cents == 5_000`
- WHEN a `Freeze` event `"evt-f1"` with `amount_cents == 0` is applied
- THEN `state` becomes `EscrowState::Frozen`
- WHEN a `Release` event `"evt-r1"` for `1_000` cents is applied while `Frozen`
- THEN it returns `Err(EscrowError)`
- WHEN an `Unfreeze` event `"evt-u1"` with `amount_cents == 0` is applied
- THEN `state` returns to `EscrowState::Funded` and `"evt-r1"` can subsequently succeed.

#### Scenario: Control events reject non-zero amounts
- GIVEN a `Funded` or `Frozen` ledger
- WHEN a `Freeze` or `Unfreeze` event is applied with `amount_cents != 0`
- THEN it returns `Err(EscrowError)`.

#### Scenario: Payout rejects out-of-bounds amounts
- GIVEN a `Funded` ledger with `held_cents == 5_000`
- WHEN a `Release` or `Refund` event is applied with `amount_cents == 0`, `amount_cents == -100`, or `amount_cents == 5_001`
- THEN it returns `Err(EscrowError)`.

#### Scenario: Duplicate event_id is idempotent in any state
- GIVEN a ledger in `Funded`, `Frozen`, or `Closed` state where `"evt-dup"` is already in `applied_event_ids`
- WHEN `apply_escrow_event(ledger, event)` is called with `event.event_id == "evt-dup"`
- THEN it returns `Ok(ledger.clone())` unchanged.

#### Scenario: Closed ledger rejects new events
- GIVEN a `Closed` ledger
- WHEN `apply_escrow_event(ledger, event)` is called with a new `event_id` not in `applied_event_ids`
- THEN it returns `Err(EscrowError)`.
