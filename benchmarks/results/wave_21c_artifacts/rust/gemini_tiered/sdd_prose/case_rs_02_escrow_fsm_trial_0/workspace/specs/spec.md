# Specification: `escrow_rs`

## 1. Overview

`escrow_rs` is a Rust 2024 edition library crate that implements a deterministic, pure-functional escrow ledger state machine using exact integer cent arithmetic (`i64`). It tracks an escrow's principal, held, released, and refunded balances, enforces lifecycle state transitions (`Funded`, `Frozen`, `Closed`), guarantees idempotent event application via `event_id` deduplication, and returns explicit `Result<T, EscrowError>` values without panicking.

### Crate Layout
- Package name: `escrow_rs` (Rust `edition = "2024"`)
- Library module: `src/lib.rs`
- Integration test suite: `tests/escrow_test.rs`

---

## 2. Public API Specification

All public types and functions MUST be exported from `src/lib.rs` with the exact names, visibility, field names, and signatures below.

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
    InvalidState {
        state: EscrowState,
        action: ActionKind,
    },
    InvalidAmount {
        action: ActionKind,
        amount_cents: i64,
        held_cents: i64,
    },
    ArithmeticOverflow,
}

pub fn open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>;

pub fn apply_escrow_event(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError>;
```

`EscrowError` MUST implement `std::fmt::Display` and `std::error::Error`.

---

## 3. Domain Invariants

1. **Exact Integer Conservation**: For every valid `EscrowLedger`, `principal_cents > 0`, `held_cents >= 0`, `released_cents >= 0`, `refunded_cents >= 0`, and `held_cents + released_cents + refunded_cents == principal_cents`. Floating-point types (`f32`, `f64`) MUST NOT be used.
2. **Closure Condition**: `state == EscrowState::Closed` if and only if `held_cents == 0`.
3. **Purity & Immutability**: `apply_escrow_event` borrows `&EscrowLedger` and `&EscrowEvent` and returns a new `EscrowLedger` without mutating inputs.
4. **Panic-Free Library Code**: `src/lib.rs` MUST NOT use `unwrap()`, `expect()`, `panic!()`, `todo!()`, or `unimplemented!()`. All arithmetic MUST use checked `i64` operations.
5. **Precedence of Idempotency**: Duplicate `event_id` detection MUST execute before state or amount validation so replaying any previously applied event returns `Ok(ledger.clone())` in any state (`Funded`, `Frozen`, or `Closed`).

---

## 4. Persona User Stories

### US-1: Open a Funded Escrow
**As a** marketplace settlement service,
**I want** to open a new escrow ledger with a strictly positive integer cent principal,
**so that** buyer funds are tracked accurately from the start without floating-point rounding errors.

### US-2: Release and Refund Funds Incrementally
**As a** settlement operator,
**I want** to apply partial or full `Release` and `Refund` events against a `Funded` escrow,
**so that** payouts strictly conserve total cents and automatically close the escrow once `held_cents` reaches zero.

### US-3: Freeze and Unfreeze Disputed Escrows
**As a** dispute resolution officer,
**I want** to `Freeze` a `Funded` escrow to block payouts and `Unfreeze` it once resolved,
**so that** no funds can be released or refunded while a dispute is active.

### US-4: Idempotent Event Replay
**As a** distributed event consumer,
**I want** duplicate `event_id` deliveries to return the current ledger unchanged regardless of state,
**so that** at-least-once message delivery never double-spends funds or fails on replay.

### US-5: Terminal Closure Enforcement
**As a** financial auditor,
**I want** a `Closed` escrow to reject all new events,
**so that** settled escrows remain permanently immutable.

---

## 5. Functional Requirements (EARS)

### Opening an Escrow (`open_escrow`)
- **REQ-01**: WHEN `open_escrow(principal_cents)` is called with `principal_cents <= 0`, THE SYSTEM SHALL return `Err(EscrowError::InvalidPrincipal(principal_cents))`.
- **REQ-02**: WHEN `open_escrow(principal_cents)` is called with `principal_cents > 0`, THE SYSTEM SHALL return `Ok(EscrowLedger)` with `principal_cents`, `held_cents == principal_cents`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState::Funded`, and an empty `applied_event_ids` vector.

### Idempotency (`apply_escrow_event`)
- **REQ-03**: WHEN `apply_escrow_event(ledger, event)` is called and `event.event_id` is already present in `ledger.applied_event_ids`, THE SYSTEM SHALL return `Ok(ledger.clone())` unchanged regardless of `ledger.state` (`Funded`, `Frozen`, or `Closed`) and without appending a duplicate `event_id`.

### Closed State Enforcement
- **REQ-04**: WHILE `ledger.state == EscrowState::Closed`, WHEN `apply_escrow_event(ledger, event)` is called with a non-duplicate `event_id`, THE SYSTEM SHALL return `Err(EscrowError::EscrowClosed)` for every `ActionKind` (`Release`, `Refund`, `Freeze`, `Unfreeze`).

### Freeze & Unfreeze Transitions
- **REQ-05**: WHEN `apply_escrow_event(ledger, event)` is called with a non-duplicate `event_id` and `event.action` is `ActionKind::Freeze` or `ActionKind::Unfreeze` with `event.amount_cents != 0`, THE SYSTEM SHALL return `Err(EscrowError::InvalidAmount { .. })`.
- **REQ-06**: WHILE `ledger.state == EscrowState::Funded`, WHEN `apply_escrow_event(ledger, event)` is called with a non-duplicate `event_id`, `ActionKind::Freeze`, and `amount_cents == 0`, THE SYSTEM SHALL return `Ok(updated)` with `state == EscrowState::Frozen`, unchanged balances, and `event.event_id` appended to `applied_event_ids`.
- **REQ-07**: WHILE `ledger.state == EscrowState::Frozen`, WHEN `apply_escrow_event(ledger, event)` is called with a non-duplicate `event_id` and `ActionKind::Freeze`, THE SYSTEM SHALL return `Err(EscrowError::InvalidState { .. })`.
- **REQ-08**: WHILE `ledger.state == EscrowState::Frozen`, WHEN `apply_escrow_event(ledger, event)` is called with a non-duplicate `event_id`, `ActionKind::Unfreeze`, and `amount_cents == 0`, THE SYSTEM SHALL return `Ok(updated)` with `state == EscrowState::Funded`, unchanged balances, and `event.event_id` appended to `applied_event_ids`.
- **REQ-09**: WHILE `ledger.state == EscrowState::Funded`, WHEN `apply_escrow_event(ledger, event)` is called with a non-duplicate `event_id` and `ActionKind::Unfreeze`, THE SYSTEM SHALL return `Err(EscrowError::InvalidState { .. })`.

### Release & Refund Payouts
- **REQ-10**: WHILE `ledger.state == EscrowState::Frozen`, WHEN `apply_escrow_event(ledger, event)` is called with a non-duplicate `event_id` and `event.action` is `ActionKind::Release` or `ActionKind::Refund`, THE SYSTEM SHALL return `Err(EscrowError::InvalidState { .. })`.
- **REQ-11**: WHILE `ledger.state == EscrowState::Funded`, WHEN `apply_escrow_event(ledger, event)` is called with a non-duplicate `event_id`, `event.action` in `{Release, Refund}`, and `event.amount_cents < 1` or `event.amount_cents > ledger.held_cents`, THE SYSTEM SHALL return `Err(EscrowError::InvalidAmount { .. })`.
- **REQ-12**: WHILE `ledger.state == EscrowState::Funded`, WHEN `apply_escrow_event(ledger, event)` is called with a non-duplicate `event_id`, `ActionKind::Release`, and `1 <= event.amount_cents <= ledger.held_cents`, THE SYSTEM SHALL return `Ok(updated)` where `held_cents = ledger.held_cents - event.amount_cents`, `released_cents = ledger.released_cents + event.amount_cents`, `refunded_cents = ledger.refunded_cents`, `event.event_id` is appended to `applied_event_ids`, and `state` is `EscrowState::Closed` if and only if `updated.held_cents == 0` (otherwise `EscrowState::Funded`).
- **REQ-13**: WHILE `ledger.state == EscrowState::Funded`, WHEN `apply_escrow_event(ledger, event)` is called with a non-duplicate `event_id`, `ActionKind::Refund`, and `1 <= event.amount_cents <= ledger.held_cents`, THE SYSTEM SHALL return `Ok(updated)` where `held_cents = ledger.held_cents - event.amount_cents`, `refunded_cents = ledger.refunded_cents + event.amount_cents`, `released_cents = ledger.released_cents`, `event.event_id` is appended to `applied_event_ids`, and `state` is `EscrowState::Closed` if and only if `updated.held_cents == 0` (otherwise `EscrowState::Funded`).
- **REQ-14**: IF any checked integer addition or subtraction overflows `i64`, THEN THE SYSTEM SHALL return `Err(EscrowError::ArithmeticOverflow)` instead of wrapping or panicking.

---

## 6. Acceptance Scenarios

#### Scenario: Open escrow with valid positive principal
- **GIVEN** a principal amount of `10_000` cents
- **WHEN** `open_escrow(10_000)` is called
- **THEN** it returns `Ok(ledger)` with `principal_cents == 10_000`, `held_cents == 10_000`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState::Funded`, and `applied_event_ids.is_empty()`.

#### Scenario: Reject non-positive principal
- **GIVEN** a principal amount of `0` or `-500` cents
- **WHEN** `open_escrow(principal_cents)` is called
- **THEN** it returns `Err(EscrowError::InvalidPrincipal(principal_cents))`.

#### Scenario: Partial release keeps escrow funded and conserves cents
- **GIVEN** a `Funded` escrow with `principal_cents == 10_000` and `held_cents == 10_000`
- **WHEN** `apply_escrow_event` is called with `EscrowEvent { event_id: "rel-1".into(), action: ActionKind::Release, amount_cents: 4_000 }`
- **THEN** it returns `Ok(updated)` with `held_cents == 6_000`, `released_cents == 4_000`, `refunded_cents == 0`, `state == EscrowState::Funded`, and `applied_event_ids == vec!["rel-1"]`.

#### Scenario: Partial refund followed by remaining release closes escrow
- **GIVEN** a `Funded` escrow with `principal_cents == 10_000`, `held_cents == 6_000`, `released_cents == 4_000`, `refunded_cents == 0`
- **WHEN** a `Refund` of `2_500` (`"ref-1"`) is applied, followed by a `Release` of `3_500` (`"rel-2"`)
- **THEN** after the refund `held_cents == 3_500`, `refunded_cents == 2_500`, `state == EscrowState::Funded`; and after the final release `held_cents == 0`, `released_cents == 7_500`, `refunded_cents == 2_500`, `held_cents + released_cents + refunded_cents == 10_000`, and `state == EscrowState::Closed`.

#### Scenario: Freeze blocks payouts and unfreeze restores payouts
- **GIVEN** a `Funded` escrow with `held_cents == 5_000`
- **WHEN** `Freeze` (`amount_cents: 0`, `event_id: "frz-1"`) is applied
- **THEN** `state` becomes `EscrowState::Frozen` and subsequent `Release` or `Refund` events with new `event_id`s return `Err(EscrowError::InvalidState { .. })`
- **WHEN** `Unfreeze` (`amount_cents: 0`, `event_id: "unfrz-1"`) is applied
- **THEN** `state` returns to `EscrowState::Funded` and a `Refund` of `5_000` (`"ref-all"`) succeeds and transitions `state` to `EscrowState::Closed`.

#### Scenario: Freeze and unfreeze reject non-zero amounts
- **GIVEN** a `Funded` or `Frozen` escrow
- **WHEN** `Freeze` or `Unfreeze` is applied with `amount_cents == 1` or `amount_cents == -1`
- **THEN** `apply_escrow_event` returns `Err(EscrowError::InvalidAmount { .. })`.

#### Scenario: Release and refund reject out-of-bounds amounts
- **GIVEN** a `Funded` escrow with `held_cents == 1_000`
- **WHEN** `Release` or `Refund` is applied with `amount_cents == 0`, `amount_cents == -10`, or `amount_cents == 1_001`
- **THEN** `apply_escrow_event` returns `Err(EscrowError::InvalidAmount { .. })`.

#### Scenario: Duplicate event_id is idempotent in Funded, Frozen, and Closed states
- **GIVEN** an escrow that has applied `"rel-1"` (partial release), `"frz-1"` (freeze), `"unfrz-1"` (unfreeze), and `"ref-final"` (final refund closing the escrow)
- **WHEN** any previously applied `event_id` is re-submitted while the ledger is in `Funded`, `Frozen`, or `Closed`
- **THEN** `apply_escrow_event` returns `Ok(ledger.clone())` with identical balances, state, and `applied_event_ids`.

#### Scenario: Closed escrow rejects any new event
- **GIVEN** a `Closed` escrow (`held_cents == 0`)
- **WHEN** `apply_escrow_event` is called with a brand-new `event_id` for any `ActionKind` (`Release`, `Refund`, `Freeze`, `Unfreeze`)
- **THEN** it returns `Err(EscrowError::EscrowClosed)`.
