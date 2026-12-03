# Specification: `escrow_rs` — Deterministic Escrow Ledger Crate

## 1. Overview

`escrow_rs` is a Rust (2024 edition) library crate located in `src/lib.rs` with integration tests in `tests/escrow_test.rs`. It models a deterministic, pure-functional, integer-cent escrow ledger supporting funding, partial/full releases, partial/full refunds, freeze/unfreeze holds, strict idempotency by `event_id`, and terminal closure.

### Governance & Invariants
- **Edition & Safety**: Targets Rust 2024 edition. Library code in `src/lib.rs` MUST return explicit `Result<T, EscrowError>` values and MUST NOT use `unwrap()`, `expect()`, or `panic!`.
- **Exact Integer Arithmetic**: All monetary values are represented as `i64` cents. Floating-point types MUST NOT be used. Arithmetic MUST use checked operations (`checked_add`, `checked_sub`) so that the conservation invariant `principal_cents == held_cents + released_cents + refunded_cents` holds across every valid ledger state.
- **Pure Functional Transitions**: `apply_escrow_event` takes `&EscrowLedger` and `&EscrowEvent` and returns a new `EscrowLedger` on success without mutating the caller's ledger.

---

## 2. Public Module, Type, and Function Signatures

Crate name: `escrow_rs` (`src/lib.rs`), integration tests in `tests/escrow_test.rs`.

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
    EscrowClosed,
    InvalidStateTransition { state: EscrowState, action: ActionKind },
    InvalidAmount { action: ActionKind, amount_cents: i64, held_cents: i64 },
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

## 3. Persona User Stories

### US-1: Open a Funded Escrow
**As a** settlement platform engineer,  
**I want** to open a new escrow ledger with a strictly positive integer principal in cents,  
**so that** funds start in the `Funded` state with all cents accounted for and zero-or-negative escrows are rejected.

### US-2: Release and Refund Funds with Automatic Closure
**As a** marketplace payout service,  
**I want** to apply partial or full `Release` and `Refund` events against a `Funded` escrow,  
**so that** exact cent conservation is preserved and the escrow automatically transitions to `Closed` when `held_cents` reaches `0`.

### US-3: Freeze and Unfreeze During Disputes
**As a** risk and compliance operator,  
**I want** to `Freeze` a `Funded` escrow to block payouts and `Unfreeze` it back to `Funded` once resolved,  
**so that** disputed funds cannot be released or refunded until cleared.

### US-4: Idempotent Event Replay
**As a** distributed event consumer,  
**I want** duplicate events with a previously applied `event_id` to return the current ledger unchanged regardless of state (`Funded`, `Frozen`, or `Closed`),  
**so that** at-least-once message delivery never double-spends or fails spuriously on retries.

### US-5: Terminal Immutability of Closed Escrows
**As an** auditor,  
**I want** a `Closed` escrow to reject all new (non-duplicate) events,  
**so that** finalized ledgers remain immutable once all funds have been disbursed.

---

## 4. EARS Requirements

### REQ-1: Escrow Creation (`open_escrow`)
- **REQ-1.1**: WHEN `open_escrow(principal_cents)` is called with `principal_cents > 0`, THE SYSTEM SHALL return `Ok(EscrowLedger)` with `principal_cents`, `held_cents == principal_cents`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState::Funded`, and `applied_event_ids` empty.
- **REQ-1.2**: WHEN `open_escrow(principal_cents)` is called with `principal_cents <= 0`, THE SYSTEM SHALL return `Err(EscrowError)`.

### REQ-2: Idempotent Duplicate Handling (`apply_escrow_event`)
- **REQ-2.1**: WHEN `apply_escrow_event(ledger, event)` is called and `event.event_id` is already present in `ledger.applied_event_ids`, THE SYSTEM SHALL return `Ok(ledger.clone())` unchanged, regardless of whether `ledger.state` is `Funded`, `Frozen`, or `Closed`, and regardless of other fields on `event`.

### REQ-3: Closed State Rejection
- **REQ-3.1**: WHILE `ledger.state == EscrowState::Closed`, WHEN `apply_escrow_event(ledger, event)` is called with an `event.event_id` not in `ledger.applied_event_ids`, THE SYSTEM SHALL return `Err(EscrowError)`.

### REQ-4: Freeze and Unfreeze Controls
- **REQ-4.1**: WHEN `event.action` is `ActionKind::Freeze` or `ActionKind::Unfreeze` and `event.amount_cents != 0`, THE SYSTEM SHALL return `Err(EscrowError)`.
- **REQ-4.2**: WHILE `ledger.state == EscrowState::Funded`, WHEN `apply_escrow_event` receives a new `ActionKind::Freeze` event with `amount_cents == 0`, THE SYSTEM SHALL return `Ok(next)` with `next.state == EscrowState::Frozen`, unchanged cent balances, and `event.event_id` appended to `next.applied_event_ids`.
- **REQ-4.3**: WHILE `ledger.state == EscrowState::Frozen`, WHEN `apply_escrow_event` receives a new `ActionKind::Freeze` event, THE SYSTEM SHALL return `Err(EscrowError)`.
- **REQ-4.4**: WHILE `ledger.state == EscrowState::Frozen`, WHEN `apply_escrow_event` receives a new `ActionKind::Unfreeze` event with `amount_cents == 0`, THE SYSTEM SHALL return `Ok(next)` with `next.state == EscrowState::Funded`, unchanged cent balances, and `event.event_id` appended to `next.applied_event_ids`.
- **REQ-4.5**: WHILE `ledger.state == EscrowState::Funded`, WHEN `apply_escrow_event` receives a new `ActionKind::Unfreeze` event, THE SYSTEM SHALL return `Err(EscrowError)`.

### REQ-5: Release and Refund Payouts
- **REQ-5.1**: WHILE `ledger.state != EscrowState::Funded` (i.e., `Frozen` or `Closed`), WHEN `apply_escrow_event` receives a new `ActionKind::Release` or `ActionKind::Refund` event, THE SYSTEM SHALL return `Err(EscrowError)`.
- **REQ-5.2**: WHILE `ledger.state == EscrowState::Funded`, WHEN `apply_escrow_event` receives a new `ActionKind::Release` or `ActionKind::Refund` event with `amount_cents < 1` or `amount_cents > ledger.held_cents`, THE SYSTEM SHALL return `Err(EscrowError)`.
- **REQ-5.3**: WHILE `ledger.state == EscrowState::Funded`, WHEN `apply_escrow_event` receives a new `ActionKind::Release` event with `1 <= amount_cents <= ledger.held_cents`, THE SYSTEM SHALL compute `next.held_cents = ledger.held_cents - amount_cents` and `next.released_cents = ledger.released_cents + amount_cents` using checked integer arithmetic, preserve `principal_cents` and `refunded_cents`, append `event.event_id` to `applied_event_ids`, and set `next.state = EscrowState::Closed` if and only if `next.held_cents == 0` (otherwise `EscrowState::Funded`).
- **REQ-5.4**: WHILE `ledger.state == EscrowState::Funded`, WHEN `apply_escrow_event` receives a new `ActionKind::Refund` event with `1 <= amount_cents <= ledger.held_cents`, THE SYSTEM SHALL compute `next.held_cents = ledger.held_cents - amount_cents` and `next.refunded_cents = ledger.refunded_cents + amount_cents` using checked integer arithmetic, preserve `principal_cents` and `released_cents`, append `event.event_id` to `applied_event_ids`, and set `next.state = EscrowState::Closed` if and only if `next.held_cents == 0` (otherwise `EscrowState::Funded`).

### REQ-6: Conservation & Error Safety
- **REQ-6.1**: FOR EVERY `Ok(ledger)` returned by `open_escrow` or `apply_escrow_event`, THE SYSTEM SHALL maintain `ledger.principal_cents == ledger.held_cents + ledger.released_cents + ledger.refunded_cents`, `ledger.held_cents >= 0`, `ledger.released_cents >= 0`, and `ledger.refunded_cents >= 0`.
- **REQ-6.2**: IF checked integer arithmetic overflows or underflows, THEN THE SYSTEM SHALL return `Err(EscrowError)` rather than panicking.

---

## 5. Acceptance Scenarios

#### Scenario: Open escrow with positive principal
- **GIVEN** a positive principal of `10_000` cents
- **WHEN** `open_escrow(10_000)` is called
- **THEN** it returns `Ok(ledger)` with `principal_cents == 10_000`, `held_cents == 10_000`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState::Funded`, and `applied_event_ids.is_empty()`.

#### Scenario: Reject non-positive principal on open
- **GIVEN** a principal of `0` cents or `-500` cents
- **WHEN** `open_escrow(principal_cents)` is called
- **THEN** it returns `Err(EscrowError)`.

#### Scenario: Partial release keeps escrow Funded
- **GIVEN** a `Funded` escrow with `principal_cents == 10_000` and `held_cents == 10_000`
- **WHEN** `apply_escrow_event` is called with `EscrowEvent { event_id: "evt-1".into(), action: ActionKind::Release, amount_cents: 4_000 }`
- **THEN** it returns `Ok(next)` with `held_cents == 6_000`, `released_cents == 4_000`, `refunded_cents == 0`, `state == EscrowState::Funded`, and `applied_event_ids == vec!["evt-1"]`.

#### Scenario: Mixed partial release and remaining refund closes escrow
- **GIVEN** a `Funded` escrow with `principal_cents == 10_000`, `held_cents == 6_000`, `released_cents == 4_000`, `refunded_cents == 0`
- **WHEN** `apply_escrow_event` is called with `EscrowEvent { event_id: "evt-2".into(), action: ActionKind::Refund, amount_cents: 6_000 }`
- **THEN** it returns `Ok(next)` with `held_cents == 0`, `released_cents == 4_000`, `refunded_cents == 6_000`, `state == EscrowState::Closed`, and `applied_event_ids` ending with `"evt-2"`.

#### Scenario: Reject release or refund with out-of-range amount
- **GIVEN** a `Funded` escrow with `held_cents == 5_000`
- **WHEN** `apply_escrow_event` is called with `ActionKind::Release` or `ActionKind::Refund` and `amount_cents` equal to `0`, `-100`, or `5_001`
- **THEN** it returns `Err(EscrowError)`.

#### Scenario: Freeze blocks payouts until Unfreeze
- **GIVEN** a `Funded` escrow with `held_cents == 5_000`
- **WHEN** a `Freeze` event with `amount_cents == 0` is applied
- **THEN** the ledger transitions to `EscrowState::Frozen` with `held_cents == 5_000`
- **AND WHEN** a new `Release` or `Refund` event is applied while `Frozen`
- **THEN** `apply_escrow_event` returns `Err(EscrowError)`
- **AND WHEN** an `Unfreeze` event with `amount_cents == 0` is applied
- **THEN** the ledger transitions back to `EscrowState::Funded` and subsequent valid payouts succeed.

#### Scenario: Reject Freeze or Unfreeze with non-zero amount
- **GIVEN** a `Funded` or `Frozen` escrow
- **WHEN** `apply_escrow_event` is called with `ActionKind::Freeze` or `ActionKind::Unfreeze` and `amount_cents != 0` (e.g., `1` or `-1`)
- **THEN** it returns `Err(EscrowError)`.

#### Scenario: Reject invalid Freeze/Unfreeze state transitions
- **GIVEN** a `Funded` escrow
- **WHEN** a new `ActionKind::Unfreeze` event with `amount_cents == 0` is applied
- **THEN** it returns `Err(EscrowError)`
- **GIVEN** a `Frozen` escrow
- **WHEN** a new `ActionKind::Freeze` event with `amount_cents == 0` is applied
- **THEN** it returns `Err(EscrowError)`.

#### Scenario: Duplicate event_id is idempotent in any state
- **GIVEN** a ledger in `Funded`, `Frozen`, or `Closed` state whose `applied_event_ids` contains `"evt-dup"`
- **WHEN** `apply_escrow_event` is called again with an `EscrowEvent` having `event_id == "evt-dup"`
- **THEN** it returns `Ok(ledger.clone())` completely unchanged, even if the escrow is `Frozen` or `Closed`.

#### Scenario: Closed escrow rejects any new event
- **GIVEN** a `Closed` escrow
- **WHEN** `apply_escrow_event` is called with any unseen `event_id` and any `ActionKind` (`Release`, `Refund`, `Freeze`, or `Unfreeze`)
- **THEN** it returns `Err(EscrowError)`.
