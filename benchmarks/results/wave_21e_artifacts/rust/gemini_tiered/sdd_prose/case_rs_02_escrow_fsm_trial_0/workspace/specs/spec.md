# Specification: `escrow_rs` Escrow Ledger Crate

## 1. Overview

`escrow_rs` is a Rust 2024 library crate (`src/lib.rs`) with integration tests (`tests/escrow_test.rs`) that models a deterministic, pure-functional escrow ledger using exact integer cent arithmetic (`i64`). It enforces strict monetary conservation (`held_cents + released_cents + refunded_cents == principal_cents`), idempotent event application by `event_id`, freeze/unfreeze lifecycle controls, and automatic transition to `Closed` when held funds reach zero.

---

## 2. Public API Contract

Crate name: `escrow_rs`  
Library root: `src/lib.rs`  
Integration test suite: `tests/escrow_test.rs`  
Edition: Rust 2024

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
    EscrowFrozen,
    InvalidAmount(i64),
    ArithmeticOverflow,
}

pub fn open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>;

pub fn apply_escrow_event(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError>;
```

`EscrowError` MUST implement `std::fmt::Display` and `std::error::Error`. Library code in `src/lib.rs` MUST NOT use `unwrap()`, `expect()`, or `panic!`, and MUST NOT use floating-point arithmetic.

---

## 3. Persona User Stories

### US-1: Open an Escrow Ledger
**As a** marketplace settlement service,  
**I want** to open a new escrow ledger funded with a positive integer principal in cents,  
**so that** buyer funds are held safely in an initial `Funded` state with zero released and zero refunded cents.

### US-2: Release and Refund Funds with Exact Conservation
**As a** payout orchestrator,  
**I want** to apply partial or full `Release` and `Refund` events against a `Funded` escrow ledger,  
**so that** every cent of the original principal is strictly accounted for and the escrow closes automatically once `held_cents` reaches `0`.

### US-3: Freeze and Unfreeze Disputed Escrows
**As a** risk and dispute operator,  
**I want** to freeze an open escrow to block payouts and unfreeze it once the dispute is resolved,  
**so that** funds cannot be released or refunded while a hold is active.

### US-4: Idempotent Event Replay
**As an** event-driven ledger consumer,  
**I want** re-delivering an `EscrowEvent` with a previously applied `event_id` to return the unchanged ledger in any state,  
**so that** at-least-once message delivery never double-spends or errors on duplicate events.

### US-5: Terminal Closed Enforcement
**As a** compliance auditor,  
**I want** any new (non-duplicate) event targeting a `Closed` escrow to be rejected with an explicit `EscrowError`,  
**so that** finalized escrows remain immutable.

---

## 4. EARS Requirements

### 4.1 Escrow Creation (`open_escrow`)
- **REQ-01**: WHEN `open_escrow(principal_cents)` is called with `principal_cents <= 0`, THE SYSTEM SHALL return `Err(EscrowError)` without creating a ledger.
- **REQ-02**: WHEN `open_escrow(principal_cents)` is called with `principal_cents > 0`, THE SYSTEM SHALL return `Ok(EscrowLedger)` with `principal_cents == principal_cents`, `held_cents == principal_cents`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState::Funded`, and an empty `applied_event_ids` vector.

### 4.2 Idempotency (`apply_escrow_event`)
- **REQ-03**: WHEN `apply_escrow_event(ledger, event)` is called and `ledger.applied_event_ids` already contains `event.event_id`, THE SYSTEM SHALL return `Ok(ledger.clone())` unchanged regardless of whether `ledger.state` is `Funded`, `Frozen`, or `Closed` and regardless of `event.action` or `event.amount_cents`.

### 4.3 Closed State Enforcement
- **REQ-04**: WHEN `apply_escrow_event(ledger, event)` is called with a non-duplicate `event_id` and `ledger.state == EscrowState::Closed`, THE SYSTEM SHALL return `Err(EscrowError)` for all `ActionKind` variants (`Release`, `Refund`, `Freeze`, `Unfreeze`).

### 4.4 Freeze and Unfreeze Transitions
- **REQ-05**: WHEN `apply_escrow_event(ledger, event)` is called with a non-duplicate `event_id`, `ledger.state != EscrowState::Closed`, and `event.action` is `ActionKind::Freeze` or `ActionKind::Unfreeze` with `event.amount_cents != 0`, THE SYSTEM SHALL return `Err(EscrowError)`.
- **REQ-06**: WHEN `apply_escrow_event(ledger, event)` is called with a non-duplicate `event_id`, `ledger.state != EscrowState::Closed`, `event.action == ActionKind::Freeze`, and `event.amount_cents == 0`, THE SYSTEM SHALL return `Ok(next_ledger)` with `next_ledger.state == EscrowState::Frozen`, unchanged cent balances, and `event.event_id` appended to `applied_event_ids`.
- **REQ-07**: WHEN `apply_escrow_event(ledger, event)` is called with a non-duplicate `event_id`, `ledger.state != EscrowState::Closed`, `event.action == ActionKind::Unfreeze`, and `event.amount_cents == 0`, THE SYSTEM SHALL return `Ok(next_ledger)` with `next_ledger.state == EscrowState::Funded`, unchanged cent balances, and `event.event_id` appended to `applied_event_ids`.

### 4.5 Release and Refund Payouts
- **REQ-08**: WHEN `apply_escrow_event(ledger, event)` is called with a non-duplicate `event_id` and `event.action` is `ActionKind::Release` or `ActionKind::Refund` while `ledger.state != EscrowState::Funded` (`Frozen` or `Closed`), THE SYSTEM SHALL return `Err(EscrowError)`.
- **REQ-09**: WHEN `apply_escrow_event(ledger, event)` is called with a non-duplicate `event_id`, `ledger.state == EscrowState::Funded`, and `event.action` is `ActionKind::Release` or `ActionKind::Refund` with `event.amount_cents < 1` or `event.amount_cents > ledger.held_cents`, THE SYSTEM SHALL return `Err(EscrowError)`.
- **REQ-10**: WHEN `apply_escrow_event(ledger, event)` is called with a non-duplicate `event_id`, `ledger.state == EscrowState::Funded`, `event.action == ActionKind::Release`, and `1 <= event.amount_cents <= ledger.held_cents`, THE SYSTEM SHALL return `Ok(next_ledger)` where `next_ledger.held_cents == ledger.held_cents - event.amount_cents`, `next_ledger.released_cents == ledger.released_cents + event.amount_cents`, `next_ledger.refunded_cents == ledger.refunded_cents`, `next_ledger.state == EscrowState::Closed` iff `next_ledger.held_cents == 0` (otherwise `EscrowState::Funded`), and `event.event_id` is appended to `applied_event_ids`.
- **REQ-11**: WHEN `apply_escrow_event(ledger, event)` is called with a non-duplicate `event_id`, `ledger.state == EscrowState::Funded`, `event.action == ActionKind::Refund`, and `1 <= event.amount_cents <= ledger.held_cents`, THE SYSTEM SHALL return `Ok(next_ledger)` where `next_ledger.held_cents == ledger.held_cents - event.amount_cents`, `next_ledger.refunded_cents == ledger.refunded_cents + event.amount_cents`, `next_ledger.released_cents == ledger.released_cents`, `next_ledger.state == EscrowState::Closed` iff `next_ledger.held_cents == 0` (otherwise `EscrowState::Funded`), and `event.event_id` is appended to `applied_event_ids`.

### 4.6 Invariants & Safety
- **REQ-12**: THE SYSTEM SHALL preserve the monetary conservation invariant `held_cents + released_cents + refunded_cents == principal_cents` across every successful `open_escrow` and `apply_escrow_event` call using exact checked `i64` arithmetic.
- **REQ-13**: THE SYSTEM SHALL NOT mutate the input `&EscrowLedger` and SHALL NOT panic (`unwrap`, `expect`, `panic!`) on any input.

---

## 5. Acceptance Scenarios

#### Scenario: Open escrow with valid positive principal
- **GIVEN** a positive `principal_cents` of `10_000`
- **WHEN** `open_escrow(10_000)` is called
- **THEN** it returns `Ok(ledger)` with `principal_cents == 10_000`, `held_cents == 10_000`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState::Funded`, and `applied_event_ids.is_empty()`

#### Scenario: Reject escrow creation with zero or negative principal
- **GIVEN** a `principal_cents` of `0` or `-500`
- **WHEN** `open_escrow(principal_cents)` is called
- **THEN** it returns `Err(EscrowError)`

#### Scenario: Partial release keeps escrow Funded
- **GIVEN** a `Funded` escrow ledger with `principal_cents == 10_000` and `held_cents == 10_000`
- **WHEN** `apply_escrow_event` is called with `EscrowEvent { event_id: "evt-1", action: ActionKind::Release, amount_cents: 4_000 }`
- **THEN** it returns `Ok(next)` with `held_cents == 6_000`, `released_cents == 4_000`, `refunded_cents == 0`, `state == EscrowState::Funded`, and `applied_event_ids == vec!["evt-1"]`

#### Scenario: Full payout transitions escrow to Closed
- **GIVEN** a `Funded` escrow ledger with `principal_cents == 10_000`, `held_cents == 6_000`, and `released_cents == 4_000`
- **WHEN** `apply_escrow_event` is called with `EscrowEvent { event_id: "evt-2", action: ActionKind::Refund, amount_cents: 6_000 }`
- **THEN** it returns `Ok(next)` with `held_cents == 0`, `released_cents == 4_000`, `refunded_cents == 6_000`, `state == EscrowState::Closed`, and `held_cents + released_cents + refunded_cents == principal_cents`

#### Scenario: Reject payout with non-positive or excessive amount
- **GIVEN** a `Funded` escrow ledger with `held_cents == 5_000`
- **WHEN** `apply_escrow_event` is called with `Release` or `Refund` and `amount_cents` equal to `0`, `-100`, or `5_001`
- **THEN** it returns `Err(EscrowError)`

#### Scenario: Freeze blocks payouts until Unfreeze
- **GIVEN** a `Funded` escrow ledger with `held_cents == 5_000`
- **WHEN** `apply_escrow_event` is called with `Freeze` (`amount_cents == 0`), then `Release` (`amount_cents == 1_000`), then `Unfreeze` (`amount_cents == 0`), then `Release` (`amount_cents == 1_000`)
- **THEN** the `Freeze` succeeds with `state == EscrowState::Frozen`, the `Release` while frozen returns `Err(EscrowError)`, the `Unfreeze` succeeds with `state == EscrowState::Funded`, and the subsequent `Release` succeeds with `held_cents == 4_000` and `released_cents == 1_000`

#### Scenario: Reject Freeze or Unfreeze with non-zero amount
- **GIVEN** an open (`Funded` or `Frozen`) escrow ledger
- **WHEN** `apply_escrow_event` is called with `ActionKind::Freeze` or `ActionKind::Unfreeze` and `amount_cents == 100` or `-1`
- **THEN** it returns `Err(EscrowError)`

#### Scenario: Reject new events on Closed escrow
- **GIVEN** a `Closed` escrow ledger with `held_cents == 0`
- **WHEN** `apply_escrow_event` is called with a new `event_id` for any `ActionKind` (`Release`, `Refund`, `Freeze`, or `Unfreeze`)
- **THEN** it returns `Err(EscrowError)`

#### Scenario: Duplicate event_id is idempotent in Funded, Frozen, and Closed states
- **GIVEN** an escrow ledger in `Funded`, `Frozen`, or `Closed` state whose `applied_event_ids` contains `"evt-1"`
- **WHEN** `apply_escrow_event` is called again with `event_id == "evt-1"`
- **THEN** it returns `Ok(ledger.clone())` with identical balances, state, and `applied_event_ids`
