# Specification: `escrow_rs`

## 1. Overview

`escrow_rs` is a Rust 2024 edition library crate implementing a deterministic, integer-cent escrow ledger state machine. It provides idempotent event application, strict state transition guards (`Funded`, `Frozen`, `Closed`), exact `i64` cent conservation, and explicit `Result<T, EscrowError>` error handling without `unwrap()`, `expect()`, or `panic!` in library code.

## 2. Target Layout & Public API Signatures

- Crate name: `escrow_rs`
- Library root: `src/lib.rs`
- Integration tests: `tests/escrow_test.rs`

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
    // Explicit error variants for invalid principal, closed ledger, invalid state,
    // invalid amount, and insufficient held funds.
}

pub fn open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>

pub fn apply_escrow_event(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError>
```

## 3. User Stories

### US-1: Open an Escrow Ledger
As a platform settlement service, I want to initialize an `EscrowLedger` with a positive integer `principal_cents`, so that held funds are tracked in exact cents starting in the `Funded` state.

### US-2: Idempotent Event Application
As an event-driven payment processor, I want duplicate `event_id` deliveries to return the existing `EscrowLedger` unchanged in any state, so that at-least-once message delivery never double-applies payouts or state changes.

### US-3: Release and Refund Payouts
As an escrow coordinator, I want to apply `Release` and `Refund` events while the ledger is `Funded`, so that partial or full payouts conserve `principal_cents == held_cents + released_cents + refunded_cents` and automatically transition the ledger to `Closed` when `held_cents` reaches `0`.

### US-4: Freeze and Unfreeze Controls
As a compliance officer, I want to `Freeze` a `Funded` escrow and later `Unfreeze` a `Frozen` escrow using zero-amount control events, so that payouts are blocked during disputes without altering held balances.

### US-5: Terminal Closed Enforcement
As an auditor, I want a `Closed` escrow ledger to reject all new (non-duplicate) events, so that settled escrows remain immutable.

## 4. Functional Requirements (EARS)

- **REQ-1 (Open Escrow — Valid Principal):** WHEN `open_escrow(principal_cents)` is called with `principal_cents > 0`, THE SYSTEM SHALL return `Ok(EscrowLedger)` with `principal_cents` set to the given value, `held_cents == principal_cents`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState::Funded`, and `applied_event_ids` empty.
- **REQ-2 (Open Escrow — Non-Positive Principal):** WHEN `open_escrow(principal_cents)` is called with `principal_cents <= 0`, THE SYSTEM SHALL return `Err(EscrowError)`.
- **REQ-3 (Idempotency Across All States):** WHEN `apply_escrow_event(ledger, event)` is called and `event.event_id` is already present in `ledger.applied_event_ids`, THE SYSTEM SHALL return `Ok(ledger.clone())` unchanged regardless of whether `ledger.state` is `Funded`, `Frozen`, or `Closed`.
- **REQ-4 (Closed Ledger Rejection):** WHEN `apply_escrow_event(ledger, event)` is called with a new `event_id` while `ledger.state == EscrowState::Closed`, THE SYSTEM SHALL return `Err(EscrowError)`.
- **REQ-5 (Control Event Amount Validation):** WHEN `apply_escrow_event(ledger, event)` is called with a new `event_id` and `event.action` is `ActionKind::Freeze` or `ActionKind::Unfreeze` with `event.amount_cents != 0`, THE SYSTEM SHALL return `Err(EscrowError)`.
- **REQ-6 (Freeze Transition):** WHEN `apply_escrow_event(ledger, event)` is called with a new `event_id`, `event.action == ActionKind::Freeze`, `event.amount_cents == 0`, and `ledger.state == EscrowState::Funded`, THE SYSTEM SHALL return `Ok(updated_ledger)` with `state == EscrowState::Frozen`, unchanged balances, and `event.event_id` appended to `applied_event_ids`. IF `ledger.state != EscrowState::Funded`, THE SYSTEM SHALL return `Err(EscrowError)`.
- **REQ-7 (Unfreeze Transition):** WHEN `apply_escrow_event(ledger, event)` is called with a new `event_id`, `event.action == ActionKind::Unfreeze`, `event.amount_cents == 0`, and `ledger.state == EscrowState::Frozen`, THE SYSTEM SHALL return `Ok(updated_ledger)` with `state == EscrowState::Funded`, unchanged balances, and `event.event_id` appended to `applied_event_ids`. IF `ledger.state != EscrowState::Frozen`, THE SYSTEM SHALL return `Err(EscrowError)`.
- **REQ-8 (Payout State Guard):** WHEN `apply_escrow_event(ledger, event)` is called with a new `event_id` and `event.action` is `ActionKind::Release` or `ActionKind::Refund` while `ledger.state` is `Frozen` or `Closed`, THE SYSTEM SHALL return `Err(EscrowError)`.
- **REQ-9 (Payout Amount Bounds & Conservation):** WHEN `apply_escrow_event(ledger, event)` is called with a new `event_id`, `event.action` is `ActionKind::Release` or `ActionKind::Refund`, and `ledger.state == EscrowState::Funded`, THE SYSTEM SHALL require `1 <= event.amount_cents <= ledger.held_cents` (returning `Err(EscrowError)` otherwise), subtract `event.amount_cents` from `held_cents`, add `event.amount_cents` to `released_cents` (for `Release`) or `refunded_cents` (for `Refund`), append `event.event_id` to `applied_event_ids`, and set `state` to `EscrowState::Closed` if and only if the resulting `held_cents == 0` (otherwise keeping `EscrowState::Funded`).
- **REQ-10 (Exact Arithmetic & Error Safety):** THE SYSTEM SHALL perform all monetary calculations using exact `i64` integer arithmetic without floating-point types and SHALL NOT use `unwrap()`, `expect()`, or `panic!` in `src/lib.rs`.

## 5. Acceptance Scenarios

#### Scenario: Open escrow with positive principal
GIVEN a positive `principal_cents` of `10_000`
WHEN `open_escrow(10_000)` is called
THEN it returns `Ok(ledger)` with `principal_cents == 10_000`, `held_cents == 10_000`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState::Funded`, and `applied_event_ids.is_empty()`.

#### Scenario: Reject zero or negative principal
GIVEN `principal_cents` is `0` or `-500`
WHEN `open_escrow(principal_cents)` is called
THEN it returns `Err(EscrowError)`.

#### Scenario: Partial release keeps ledger Funded and conserves cents
GIVEN a `Funded` ledger with `held_cents == 10_000`
WHEN `apply_escrow_event` is called with a new `event_id`, `ActionKind::Release`, and `amount_cents == 4_000`
THEN it returns `Ok(updated)` with `held_cents == 6_000`, `released_cents == 4_000`, `refunded_cents == 0`, `state == EscrowState::Funded`, and `event_id` recorded in `applied_event_ids`.

#### Scenario: Full payout transitions ledger to Closed
GIVEN a `Funded` ledger with `held_cents == 6_000` and `released_cents == 4_000`
WHEN `apply_escrow_event` is called with a new `event_id`, `ActionKind::Refund`, and `amount_cents == 6_000`
THEN it returns `Ok(updated)` with `held_cents == 0`, `released_cents == 4_000`, `refunded_cents == 6_000`, and `state == EscrowState::Closed`.

#### Scenario: Duplicate event_id is idempotent in any state
GIVEN a ledger in `Funded`, `Frozen`, or `Closed` whose `applied_event_ids` already contains `"evt-1"`
WHEN `apply_escrow_event` is called with an `EscrowEvent` having `event_id == "evt-1"`
THEN it returns `Ok(ledger.clone())` with no balance or state changes.

#### Scenario: Freeze and Unfreeze transitions require zero amount
GIVEN a `Funded` ledger
WHEN `apply_escrow_event` is called with `ActionKind::Freeze` and `amount_cents == 0`
THEN it returns `Ok(frozen)` with `state == EscrowState::Frozen`; AND WHEN `ActionKind::Unfreeze` with `amount_cents == 0` is applied to `frozen`, it returns `Ok(unfrozen)` with `state == EscrowState::Funded`; AND WHEN `Freeze` or `Unfreeze` is called with `amount_cents != 0`, it returns `Err(EscrowError)`.

#### Scenario: Frozen ledger rejects Release and Refund payouts
GIVEN a `Frozen` ledger
WHEN `apply_escrow_event` is called with a new `event_id` and `ActionKind::Release` or `ActionKind::Refund`
THEN it returns `Err(EscrowError)`.

#### Scenario: Closed ledger rejects new events
GIVEN a `Closed` ledger
WHEN `apply_escrow_event` is called with any new `event_id` (`Release`, `Refund`, `Freeze`, or `Unfreeze`)
THEN it returns `Err(EscrowError)`.

#### Scenario: Payout rejects non-positive or excessive amount
GIVEN a `Funded` ledger with `held_cents == 5_000`
WHEN `apply_escrow_event` is called with a new `event_id` and `ActionKind::Release` or `ActionKind::Refund` with `amount_cents == 0`, `-100`, or `5_001`
THEN it returns `Err(EscrowError)`.
