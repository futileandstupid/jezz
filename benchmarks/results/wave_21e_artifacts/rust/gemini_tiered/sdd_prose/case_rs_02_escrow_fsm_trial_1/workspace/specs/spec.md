# Specification: `escrow_rs` — Deterministic Escrow Ledger Crate

## 1. Overview

`escrow_rs` is a Rust (2024 edition) library crate implementing an immutable, deterministic, integer-cent escrow ledger state machine. It provides exact financial accounting for funded escrow principals, partial and full releases or refunds, freeze/unfreeze holds, terminal closure, and strict event-level idempotency.

### Crate Layout
- Library source: `src/lib.rs`
- Integration test suite: `tests/escrow_test.rs`
- Edition: Rust `2024`

### Engineering Constitution Alignment
- **Type Safety & Fault Handling**: All fallible operations return `Result<EscrowLedger, EscrowError>`. Library code in `src/lib.rs` MUST NOT use `unwrap()`, `expect()`, or `panic!`.
- **Exact Integer Arithmetic**: All monetary amounts are represented as signed 64-bit integer cents (`i64`). Floating-point types (`f32`, `f64`) are strictly prohibited. Checked integer arithmetic MUST be used to uphold cent conservation (`principal_cents == held_cents + released_cents + refunded_cents`) without overflow.
- **Immutability**: `apply_escrow_event` takes `&EscrowLedger` and `&EscrowEvent` and returns a new `EscrowLedger` on success without mutating the input.

---

## 2. Exact Public API Signatures

All public items below MUST be exported at the crate root (`src/lib.rs`) with these exact names, visibilities, fields, and signatures:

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
    InvalidStateTransition { state: EscrowState, action: ActionKind },
    ArithmeticOverflow,
}

pub fn open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>

pub fn apply_escrow_event(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError>
```

`EscrowError` MUST implement `std::fmt::Display` and `std::error::Error`.

---

## 3. Persona User Stories

### US-1: Escrow Opening
**As a** marketplace settlement service,  
**I want** to open a new escrow ledger with a strictly positive integer-cent principal,  
**so that** funds are initialized in the `Funded` state with zero released/refunded cents and an empty event history.

### US-2: Partial and Full Payouts (Release & Refund)
**As a** payment orchestrator,  
**I want** to apply `Release` and `Refund` events for exact integer-cent amounts while an escrow is `Funded`,  
**so that** funds are transferred out accurately, total cents are strictly conserved, and the escrow automatically transitions to `Closed` if and only if `held_cents` reaches `0`.

### US-3: Dispute Freeze and Unfreeze
**As a** risk and compliance operator,  
**I want** to `Freeze` a `Funded` escrow to block payouts during a dispute and `Unfreeze` it once resolved,  
**so that** no `Release` or `Refund` payouts can occur while `Frozen` and normal payouts resume once `Funded` again.

### US-4: Terminal Closure Enforcement
**As an** accounting auditor,  
**I want** any `Closed` escrow to reject all new events,  
**so that** finalized ledgers remain immutable and cannot be altered after all funds are disbursed.

### US-5: Idempotent Event Replay
**As a** distributed event consumer handling at-least-once delivery,  
**I want** replaying an `EscrowEvent` with an already-applied `event_id` to return `Ok(ledger.clone())` unchanged regardless of the current `EscrowState`,  
**so that** network retries never double-spend funds or produce spurious errors even after the escrow is frozen or closed.

---

## 4. EARS Requirements

### REQ-1: Escrow Initialization (`open_escrow`)
- **REQ-1.1**: WHEN `open_escrow(principal_cents)` is called with `principal_cents <= 0`, THE SYSTEM SHALL return `Err(EscrowError::InvalidPrincipal { principal_cents })`.
- **REQ-1.2**: WHEN `open_escrow(principal_cents)` is called with `principal_cents > 0`, THE SYSTEM SHALL return `Ok(EscrowLedger)` with `principal_cents`, `held_cents == principal_cents`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState::Funded`, and `applied_event_ids == Vec::new()`.

### REQ-2: Event Idempotency (`apply_escrow_event`)
- **REQ-2.1**: WHEN `apply_escrow_event(ledger, event)` is called AND `ledger.applied_event_ids` already contains `event.event_id`, THE SYSTEM SHALL return `Ok(ledger.clone())` unchanged in any `EscrowState` (`Funded`, `Frozen`, or `Closed`), prior to evaluating state or amount validations.

### REQ-3: Closed State Rejection
- **REQ-3.1**: WHILE `ledger.state == EscrowState::Closed`, WHEN `apply_escrow_event(ledger, event)` is called with an `event.event_id` not present in `ledger.applied_event_ids`, THE SYSTEM SHALL return `Err(EscrowError::EscrowClosed)`.

### REQ-4: Freeze and Unfreeze Transitions
- **REQ-4.1**: WHEN `apply_escrow_event(ledger, event)` is called with a new `event_id` and `event.action` in `{ActionKind::Freeze, ActionKind::Unfreeze}` AND `event.amount_cents != 0`, THE SYSTEM SHALL return `Err(EscrowError::InvalidAmount { .. })`.
- **REQ-4.2**: WHILE `ledger.state == EscrowState::Funded`, WHEN `apply_escrow_event` receives a new `ActionKind::Freeze` event with `amount_cents == 0`, THE SYSTEM SHALL return `Ok(new_ledger)` with `state == EscrowState::Frozen`, unchanged cent balances, and `event.event_id` appended to `applied_event_ids`.
- **REQ-4.3**: WHILE `ledger.state == EscrowState::Frozen`, WHEN `apply_escrow_event` receives a new `ActionKind::Freeze` event, THE SYSTEM SHALL return `Err(EscrowError::InvalidStateTransition { state: EscrowState::Frozen, action: ActionKind::Freeze })`.
- **REQ-4.4**: WHILE `ledger.state == EscrowState::Frozen`, WHEN `apply_escrow_event` receives a new `ActionKind::Unfreeze` event with `amount_cents == 0`, THE SYSTEM SHALL return `Ok(new_ledger)` with `state == EscrowState::Funded`, unchanged cent balances, and `event.event_id` appended to `applied_event_ids`.
- **REQ-4.5**: WHILE `ledger.state == EscrowState::Funded`, WHEN `apply_escrow_event` receives a new `ActionKind::Unfreeze` event, THE SYSTEM SHALL return `Err(EscrowError::InvalidStateTransition { state: EscrowState::Funded, action: ActionKind::Unfreeze })`.

### REQ-5: Release and Refund Payouts
- **REQ-5.1**: WHILE `ledger.state == EscrowState::Frozen`, WHEN `apply_escrow_event` receives a new `ActionKind::Release` or `ActionKind::Refund` event, THE SYSTEM SHALL return `Err(EscrowError::InvalidStateTransition { state: EscrowState::Frozen, action: event.action })`.
- **REQ-5.2**: WHILE `ledger.state == EscrowState::Funded`, WHEN `apply_escrow_event` receives a new `ActionKind::Release` or `ActionKind::Refund` event with `event.amount_cents < 1` OR `event.amount_cents > ledger.held_cents`, THE SYSTEM SHALL return `Err(EscrowError::InvalidAmount { .. })`.
- **REQ-5.3**: WHILE `ledger.state == EscrowState::Funded`, WHEN `apply_escrow_event` receives a new `ActionKind::Release` event with `1 <= event.amount_cents <= ledger.held_cents`, THE SYSTEM SHALL return `Ok(new_ledger)` with `held_cents = ledger.held_cents - event.amount_cents`, `released_cents = ledger.released_cents + event.amount_cents`, `refunded_cents = ledger.refunded_cents`, and `event.event_id` appended to `applied_event_ids`.
- **REQ-5.4**: WHILE `ledger.state == EscrowState::Funded`, WHEN `apply_escrow_event` receives a new `ActionKind::Refund` event with `1 <= event.amount_cents <= ledger.held_cents`, THE SYSTEM SHALL return `Ok(new_ledger)` with `held_cents = ledger.held_cents - event.amount_cents`, `refunded_cents = ledger.refunded_cents + event.amount_cents`, `released_cents = ledger.released_cents`, and `event.event_id` appended to `applied_event_ids`.
- **REQ-5.5**: WHEN a `Release` or `Refund` event succeeds, THE SYSTEM SHALL set `new_ledger.state = EscrowState::Closed` if and only if `new_ledger.held_cents == 0`; otherwise THE SYSTEM SHALL keep `new_ledger.state = EscrowState::Funded`.

### REQ-6: Conservation, Arithmetic Safety & Purity
- **REQ-6.1**: THE SYSTEM SHALL preserve the accounting invariant `principal_cents == held_cents + released_cents + refunded_cents` with `held_cents >= 0`, `released_cents >= 0`, and `refunded_cents >= 0` across all valid transitions.
- **REQ-6.2**: IF any checked integer addition or subtraction overflows `i64`, THEN THE SYSTEM SHALL return `Err(EscrowError::ArithmeticOverflow)` rather than panicking or wrapping.
- **REQ-6.3**: THE SYSTEM SHALL NOT invoke `unwrap()`, `expect()`, or `panic!` anywhere in `src/lib.rs`.

---

## 5. State Transition Summary

| Current State | Duplicate `event_id` | `Release` (`1..=held`) | `Refund` (`1..=held`) | `Freeze` (`amount == 0`) | `Unfreeze` (`amount == 0`) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `Funded` | `Ok(ledger.clone())` | `Funded` if `new_held > 0`, else `Closed` | `Funded` if `new_held > 0`, else `Closed` | `Frozen` | `Err` |
| `Frozen` | `Ok(ledger.clone())` | `Err` | `Err` | `Err` | `Funded` |
| `Closed` | `Ok(ledger.clone())` | `Err` | `Err` | `Err` | `Err` |

---

## 6. Acceptance Scenarios

#### Scenario: Open escrow with valid positive principal
- **GIVEN** a principal amount of `10_000` cents
- **WHEN** `open_escrow(10_000)` is called
- **THEN** it returns `Ok(ledger)` with `principal_cents == 10_000`, `held_cents == 10_000`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState::Funded`, and `applied_event_ids.is_empty()`.

#### Scenario: Reject non-positive principal on open
- **GIVEN** a principal amount of `0` or `-500` cents
- **WHEN** `open_escrow(0)` and `open_escrow(-500)` are called
- **THEN** both calls return `Err(EscrowError::InvalidPrincipal { .. })`.

#### Scenario: Partial release keeps escrow Funded and conserves cents
- **GIVEN** a `Funded` escrow with `principal_cents == 10_000` and `held_cents == 10_000`
- **WHEN** `apply_escrow_event` is called with `EscrowEvent { event_id: "rel-1".into(), action: ActionKind::Release, amount_cents: 4_000 }`
- **THEN** it returns `Ok(next)` with `held_cents == 6_000`, `released_cents == 4_000`, `refunded_cents == 0`, `state == EscrowState::Funded`, and `applied_event_ids == vec!["rel-1"]`.

#### Scenario: Remaining refund depletes held cents and closes escrow
- **GIVEN** a `Funded` escrow with `principal_cents == 10_000`, `held_cents == 6_000`, `released_cents == 4_000`, `refunded_cents == 0`, and `applied_event_ids == vec!["rel-1"]`
- **WHEN** `apply_escrow_event` is called with `EscrowEvent { event_id: "ref-1".into(), action: ActionKind::Refund, amount_cents: 6_000 }`
- **THEN** it returns `Ok(next)` with `held_cents == 0`, `released_cents == 4_000`, `refunded_cents == 6_000`, `state == EscrowState::Closed`, and `applied_event_ids == vec!["rel-1", "ref-1"]`.

#### Scenario: Reject out-of-bounds payout amounts
- **GIVEN** a `Funded` escrow with `held_cents == 5_000`
- **WHEN** `apply_escrow_event` is called with `Release` or `Refund` and `amount_cents` equal to `0`, `-100`, or `5_001`
- **THEN** each call returns `Err(EscrowError::InvalidAmount { .. })`.

#### Scenario: Freeze blocks payouts and Unfreeze restores Funded state
- **GIVEN** a `Funded` escrow with `held_cents == 5_000`
- **WHEN** a `Freeze` event (`event_id: "frz-1"`, `amount_cents: 0`) is applied
- **THEN** the ledger transitions to `EscrowState::Frozen` with unchanged balances and `applied_event_ids == vec!["frz-1"]`
- **WHEN** a `Release` event (`event_id: "rel-2"`, `amount_cents: 1_000`) or `Refund` event (`event_id: "ref-2"`, `amount_cents: 1_000`) is applied while `Frozen`
- **THEN** both calls return `Err(EscrowError::InvalidStateTransition { .. })`
- **WHEN** an `Unfreeze` event (`event_id: "unfrz-1"`, `amount_cents: 0`) is applied
- **THEN** the ledger transitions back to `EscrowState::Funded` with `applied_event_ids == vec!["frz-1", "unfrz-1"]`, and subsequent valid payouts succeed.

#### Scenario: Reject non-zero amount on Freeze or Unfreeze
- **GIVEN** a `Funded` escrow (for `Freeze`) and a `Frozen` escrow (for `Unfreeze`)
- **WHEN** `Freeze` or `Unfreeze` is applied with `amount_cents == 100` or `amount_cents == -1`
- **THEN** `apply_escrow_event` returns `Err(EscrowError::InvalidAmount { .. })`.

#### Scenario: Reject invalid Freeze/Unfreeze state transitions
- **GIVEN** a `Funded` escrow and a `Frozen` escrow
- **WHEN** `Unfreeze` (`amount_cents: 0`) is applied to the `Funded` escrow, or `Freeze` (`amount_cents: 0`) is applied to the `Frozen` escrow
- **THEN** both calls return `Err(EscrowError::InvalidStateTransition { .. })`.

#### Scenario: Closed escrow rejects any new event
- **GIVEN** a `Closed` escrow with `held_cents == 0`
- **WHEN** `apply_escrow_event` is called with any new `event_id` for `Release`, `Refund`, `Freeze`, or `Unfreeze`
- **THEN** every call returns `Err(EscrowError::EscrowClosed)`.

#### Scenario: Duplicate event_id is idempotent in Funded, Frozen, and Closed states
- **GIVEN** an escrow that has applied `"ev-1"` (while `Funded`), then `"ev-freeze"` (now `Frozen`), and later after unfreezing and full release is `Closed`
- **WHEN** `apply_escrow_event` is called with a duplicate `event_id` (`"ev-1"` or `"ev-freeze"`) while the ledger is in `Funded`, `Frozen`, or `Closed`
- **THEN** in every state, `apply_escrow_event` returns `Ok(ledger.clone())` with all fields completely unchanged and without appending a duplicate ID to `applied_event_ids`.
