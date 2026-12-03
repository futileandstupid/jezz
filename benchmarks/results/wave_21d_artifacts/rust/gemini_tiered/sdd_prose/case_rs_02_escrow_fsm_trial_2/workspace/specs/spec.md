# Specification: `escrow_rs` Escrow Ledger Crate

## 1. Overview

`escrow_rs` is a Rust 2024 edition library crate (`src/lib.rs`) with integration tests (`tests/escrow_test.rs`) implementing a deterministic, immutable, exact-integer escrow ledger state machine. It models escrow creation, fund releases, refunds, freeze/unfreeze holds, strict cent conservation, and idempotent event replay without panics or floating-point arithmetic.

## 2. Public Module, Type, and Function Signatures

All public items MUST be exported from the crate root `src/lib.rs` with the exact names, fields, variants, and signatures below:

```rust
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum EscrowState {
    Funded,
    Frozen,
    Closed,
}

#[derive(Debug, Clone, PartialEq, Eq)]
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
    // Explicit, descriptive error variants implementing Display and std::error::Error
}

pub fn open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>;

pub fn apply_escrow_event(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError>;
```

## 3. Persona User Stories

- **US-1 (Escrow Opening):** As a marketplace payment operator, I want to open an escrow ledger with a strictly positive integer cent principal, so that funds are held safely in the `Funded` state with exact cent accounting.
- **US-2 (Releases and Refunds):** As a settlement service, I want to apply partial or full `Release` and `Refund` events to a `Funded` escrow, so that funds are disbursed accurately and the escrow automatically transitions to `Closed` when `held_cents` reaches zero.
- **US-3 (Dispute Holds):** As a trust-and-safety reviewer, I want to `Freeze` a `Funded` escrow to block payouts during a dispute and `Unfreeze` it once resolved, so that no funds can be released or refunded while frozen.
- **US-4 (Idempotent Event Processing):** As a distributed message consumer, I want duplicate `event_id` deliveries to return the unchanged ledger in any state (including `Closed`), so that at-least-once event retries never double-disburse funds or fail spuriously.
- **US-5 (Safe Error Reporting):** As a Rust library caller, I want all invalid principals, invalid amounts, disallowed state transitions, and closed-ledger writes to return descriptive `Result::Err(EscrowError)` values without panicking, so that host services remain resilient.

## 4. EARS Requirements

### 4.1 Escrow Opening
- **REQ-01:** WHEN `open_escrow(principal_cents)` is called with `principal_cents > 0`, THE SYSTEM SHALL return `Ok(EscrowLedger)` with `principal_cents`, `held_cents == principal_cents`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState::Funded`, and `applied_event_ids` empty.
- **REQ-02:** WHEN `open_escrow(principal_cents)` is called with `principal_cents <= 0`, THE SYSTEM SHALL return `Err(EscrowError)`.

### 4.2 Idempotency and Closed-State Enforcement
- **REQ-03:** WHEN `apply_escrow_event(ledger, event)` is called and `ledger.applied_event_ids` already contains `event.event_id`, THE SYSTEM SHALL return `Ok(ledger.clone())` unchanged regardless of whether `ledger.state` is `Funded`, `Frozen`, or `Closed`.
- **REQ-04:** WHEN `apply_escrow_event(ledger, event)` is called with a new `event.event_id` while `ledger.state == EscrowState::Closed`, THE SYSTEM SHALL return `Err(EscrowError)`.

### 4.3 Freeze and Unfreeze Transitions
- **REQ-05:** WHEN `apply_escrow_event(ledger, event)` is called with a new `event_id` and `event.action` is `ActionKind::Freeze` or `ActionKind::Unfreeze` and `event.amount_cents != 0`, THE SYSTEM SHALL return `Err(EscrowError)`.
- **REQ-06:** WHEN `apply_escrow_event(ledger, event)` is called with a new `event_id`, `ActionKind::Freeze`, `amount_cents == 0`, and `ledger.state == EscrowState::Funded`, THE SYSTEM SHALL return `Ok(updated_ledger)` with `state == EscrowState::Frozen`, unchanged cent balances, and `event.event_id` appended to `applied_event_ids`.
- **REQ-07:** WHEN `apply_escrow_event(ledger, event)` is called with a new `event_id`, `ActionKind::Freeze`, and `ledger.state != EscrowState::Funded`, THE SYSTEM SHALL return `Err(EscrowError)`.
- **REQ-08:** WHEN `apply_escrow_event(ledger, event)` is called with a new `event_id`, `ActionKind::Unfreeze`, `amount_cents == 0`, and `ledger.state == EscrowState::Frozen`, THE SYSTEM SHALL return `Ok(updated_ledger)` with `state == EscrowState::Funded`, unchanged cent balances, and `event.event_id` appended to `applied_event_ids`.
- **REQ-09:** WHEN `apply_escrow_event(ledger, event)` is called with a new `event_id`, `ActionKind::Unfreeze`, and `ledger.state != EscrowState::Frozen`, THE SYSTEM SHALL return `Err(EscrowError)`.

### 4.4 Release and Refund Payouts
- **REQ-10:** WHEN `apply_escrow_event(ledger, event)` is called with a new `event_id` and `event.action` is `ActionKind::Release` or `ActionKind::Refund` while `ledger.state != EscrowState::Funded` (i.e., `Frozen` or `Closed`), THE SYSTEM SHALL return `Err(EscrowError)`.
- **REQ-11:** WHEN `apply_escrow_event(ledger, event)` is called with a new `event_id` and `event.action` is `ActionKind::Release` or `ActionKind::Refund` with `event.amount_cents < 1` or `event.amount_cents > ledger.held_cents`, THE SYSTEM SHALL return `Err(EscrowError)`.
- **REQ-12:** WHEN `apply_escrow_event(ledger, event)` is called with a new `event_id`, `ActionKind::Release`, `ledger.state == EscrowState::Funded`, and `1 <= event.amount_cents <= ledger.held_cents`, THE SYSTEM SHALL return `Ok(updated_ledger)` with `held_cents == ledger.held_cents - event.amount_cents`, `released_cents == ledger.released_cents + event.amount_cents`, `refunded_cents == ledger.refunded_cents`, `event.event_id` appended to `applied_event_ids`, and `state == EscrowState::Closed` if and only if the new `held_cents == 0` (otherwise `EscrowState::Funded`).
- **REQ-13:** WHEN `apply_escrow_event(ledger, event)` is called with a new `event_id`, `ActionKind::Refund`, `ledger.state == EscrowState::Funded`, and `1 <= event.amount_cents <= ledger.held_cents`, THE SYSTEM SHALL return `Ok(updated_ledger)` with `held_cents == ledger.held_cents - event.amount_cents`, `refunded_cents == ledger.refunded_cents + event.amount_cents`, `released_cents == ledger.released_cents`, `event.event_id` appended to `applied_event_ids`, and `state == EscrowState::Closed` if and only if the new `held_cents == 0` (otherwise `EscrowState::Funded`).

### 4.5 Accounting Invariants, Non-Functional & Governance Constraints
- **REQ-14:** WHILE any valid `EscrowLedger` is produced by `open_escrow` or `apply_escrow_event`, THE SYSTEM SHALL strictly conserve cents using exact checked `i64` arithmetic such that `held_cents + released_cents + refunded_cents == principal_cents`, `held_cents >= 0`, `released_cents >= 0`, `refunded_cents >= 0`, and `(state == EscrowState::Closed) == (held_cents == 0)`.
- **REQ-15:** THE SYSTEM SHALL target Rust 2024 edition, avoid floating-point arithmetic, and contain no `unwrap()`, `expect()`, or `panic!()` calls in `src/lib.rs`.
- **REQ-16:** THE SYSTEM SHALL include comprehensive `#[test]` integration tests in `tests/escrow_test.rs` covering normal flows, error paths, state transitions, idempotency, and cent conservation.

## 5. Acceptance Scenarios

#### Scenario: Open escrow with valid positive principal
- **GIVEN** a principal amount of `10_000` cents
- **WHEN** `open_escrow(10_000)` is called
- **THEN** it returns `Ok(ledger)` with `principal_cents == 10_000`, `held_cents == 10_000`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState::Funded`, and `applied_event_ids.is_empty()`.

#### Scenario: Reject non-positive principal on open
- **GIVEN** a principal amount of `0` or `-500` cents
- **WHEN** `open_escrow(principal)` is called
- **THEN** it returns `Err(EscrowError)`.

#### Scenario: Partial release keeps escrow Funded
- **GIVEN** a `Funded` escrow with `held_cents == 10_000`
- **WHEN** `apply_escrow_event` is called with `EscrowEvent { event_id: "evt-1", action: ActionKind::Release, amount_cents: 4_000 }`
- **THEN** it returns `Ok(updated)` with `held_cents == 6_000`, `released_cents == 4_000`, `refunded_cents == 0`, `state == EscrowState::Funded`, and `applied_event_ids == vec!["evt-1"]`.

#### Scenario: Mixed release and final refund closes escrow
- **GIVEN** a `Funded` escrow with `principal_cents == 10_000`, `held_cents == 6_000`, `released_cents == 4_000`, and `applied_event_ids == vec!["evt-1"]`
- **WHEN** `apply_escrow_event` is called with `EscrowEvent { event_id: "evt-2", action: ActionKind::Refund, amount_cents: 6_000 }`
- **THEN** it returns `Ok(updated)` with `held_cents == 0`, `released_cents == 4_000`, `refunded_cents == 6_000`, `state == EscrowState::Closed`, and `applied_event_ids == vec!["evt-1", "evt-2"]`.

#### Scenario: Freeze blocks payouts until Unfreeze
- **GIVEN** a `Funded` escrow with `held_cents == 5_000`
- **WHEN** `ActionKind::Freeze` (`event_id: "frz-1"`, `amount_cents: 0`) is applied
- **THEN** `state` becomes `EscrowState::Frozen` and balances are unchanged
- **WHEN** `ActionKind::Release` (`event_id: "rel-1"`, `amount_cents: 1_000`) or `ActionKind::Refund` (`event_id: "ref-1"`, `amount_cents: 1_000`) is attempted while `Frozen`
- **THEN** `apply_escrow_event` returns `Err(EscrowError)`
- **WHEN** `ActionKind::Unfreeze` (`event_id: "unfrz-1"`, `amount_cents: 0`) is applied
- **THEN** `state` returns to `EscrowState::Funded` and subsequent valid payouts succeed.

#### Scenario: Freeze and Unfreeze reject non-zero amounts
- **GIVEN** a `Funded` escrow (for `Freeze`) or `Frozen` escrow (for `Unfreeze`)
- **WHEN** `apply_escrow_event` is called with `amount_cents: 100` or `amount_cents: -1`
- **THEN** it returns `Err(EscrowError)`.

#### Scenario: Release and Refund reject out-of-range amounts
- **GIVEN** a `Funded` escrow with `held_cents == 5_000`
- **WHEN** `ActionKind::Release` or `ActionKind::Refund` is called with `amount_cents: 0`, `-10`, or `5_001`
- **THEN** `apply_escrow_event` returns `Err(EscrowError)`.

#### Scenario: Duplicate event_id is idempotent in any state
- **GIVEN** an escrow in `Funded`, `Frozen`, or `Closed` state whose `applied_event_ids` contains `"evt-1"`
- **WHEN** `apply_escrow_event` is called again with `event_id: "evt-1"` (even if the ledger is now `Closed` or `Frozen`)
- **THEN** it returns `Ok(ledger.clone())` with identical balances, state, and `applied_event_ids`.

#### Scenario: Closed escrow rejects any new event
- **GIVEN** a `Closed` escrow with `held_cents == 0`
- **WHEN** `apply_escrow_event` is called with any unseen `event_id` (`Release`, `Refund`, `Freeze`, or `Unfreeze`)
- **THEN** it returns `Err(EscrowError)`.
