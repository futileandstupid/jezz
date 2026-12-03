# Specification: `escrow_rs` — Deterministic Integer-Cent Escrow Ledger

## 1. Overview & Governance

This specification defines the Rust crate `escrow_rs` targeting **Rust 2024 edition**, implemented in `src/lib.rs` with integration tests in `tests/escrow_test.rs`. The crate provides a pure, deterministic, integer-cent escrow state machine and ledger that strictly conserves funds, enforces idempotent event application, and prevents invalid state transitions or payouts without using floating-point arithmetic, `unwrap()`, `expect()`, or `panic!` in library code.

### Crate Layout
- `Cargo.toml` — package `name = "escrow_rs"`, `edition = "2024"`
- `src/lib.rs` — public domain types, error enum, `open_escrow`, and `apply_escrow_event`
- `tests/escrow_test.rs` — comprehensive `#[test]` verification suite

---

## 2. Public API Signatures (Authoritative)

All public names, variants, field names, types, and function signatures below MUST be preserved verbatim:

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
    LedgerClosed,
    InvalidAmount { action: ActionKind, amount_cents: i64, held_cents: i64 },
    InvalidStateTransition { state: EscrowState, action: ActionKind },
    ArithmeticOverflow,
}

pub fn open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>;

pub fn apply_escrow_event(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError>;
```

`EscrowError` MUST also implement `std::fmt::Display` and `std::error::Error`.

---

## 3. Persona User Stories

### US-1: Open a Funded Escrow Ledger
- **As a** payment platform operator,
- **I want** to open an escrow ledger with a strictly positive integer principal in cents,
- **so that** every escrow begins in a valid `Funded` state with exact cent accounting and zero released or refunded funds.

### US-2: Idempotent Event Replay
- **As a** distributed messaging consumer,
- **I want** replaying an `EscrowEvent` with an already-applied `event_id` to return the exact unchanged ledger in any state (including `Funded`, `Frozen`, and `Closed`),
- **so that** at-least-once event delivery never double-releases, double-refunds, or spuriously fails on retries.

### US-3: Partial and Full Payouts (Release / Refund)
- **As an** escrow settlement service,
- **I want** to apply `Release` and `Refund` events with positive integer amounts up to `held_cents` while the escrow is `Funded`,
- **so that** funds are strictly conserved and the escrow automatically transitions to `Closed` if and only if `held_cents` reaches `0`.

### US-4: Freeze and Unfreeze Controls
- **As a** risk and dispute reviewer,
- **I want** to `Freeze` a `Funded` escrow and `Unfreeze` a `Frozen` escrow using zero-cent control events,
- **so that** payouts are blocked while a dispute is active and can resume once resolved.

### US-5: Terminal Closed Enforcement
- **As an** accounting auditor,
- **I want** a `Closed` escrow ledger to reject all new (non-duplicate) events,
- **so that** finalized escrows remain immutable after full disbursement.

---

## 4. EARS Functional & Non-Functional Requirements

### 4.1 Escrow Initialization (`open_escrow`)
- **REQ-01**: WHEN `open_escrow(principal_cents)` is called with `principal_cents <= 0`, THE SYSTEM SHALL return `Err(EscrowError::InvalidPrincipal(principal_cents))`.
- **REQ-02**: WHEN `open_escrow(principal_cents)` is called with `principal_cents > 0`, THE SYSTEM SHALL return `Ok(EscrowLedger)` with `principal_cents`, `held_cents == principal_cents`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState::Funded`, and `applied_event_ids` empty.

### 4.2 Idempotency (`apply_escrow_event`)
- **REQ-03**: WHEN `apply_escrow_event(ledger, event)` is called and `ledger.applied_event_ids` already contains `event.event_id`, THE SYSTEM SHALL immediately return `Ok(ledger.clone())` unchanged, regardless of whether `ledger.state` is `Funded`, `Frozen`, or `Closed`.

### 4.3 Closed State Guard
- **REQ-04**: WHEN `apply_escrow_event(ledger, event)` is called with a non-duplicate `event_id` and `ledger.state == EscrowState::Closed`, THE SYSTEM SHALL return `Err(EscrowError::LedgerClosed)`.

### 4.4 Freeze & Unfreeze Actions
- **REQ-05**: WHEN `apply_escrow_event(ledger, event)` is called with a non-duplicate `event_id` and `event.action` is `ActionKind::Freeze` or `ActionKind::Unfreeze` with `event.amount_cents != 0`, THE SYSTEM SHALL return `Err(EscrowError::InvalidAmount { .. })`.
- **REQ-06**: WHEN `apply_escrow_event(ledger, event)` is called with a non-duplicate `event_id`, `event.action == ActionKind::Freeze`, `event.amount_cents == 0`, and `ledger.state == EscrowState::Funded`, THE SYSTEM SHALL return `Ok(next_ledger)` with `state == EscrowState::Frozen`, unchanged cent balances, and `event.event_id` appended to `applied_event_ids`.
- **REQ-07**: WHEN `apply_escrow_event(ledger, event)` is called with a non-duplicate `event_id`, `event.action == ActionKind::Freeze`, `event.amount_cents == 0`, and `ledger.state == EscrowState::Frozen`, THE SYSTEM SHALL return `Err(EscrowError::InvalidStateTransition { state: EscrowState::Frozen, action: ActionKind::Freeze })`.
- **REQ-08**: WHEN `apply_escrow_event(ledger, event)` is called with a non-duplicate `event_id`, `event.action == ActionKind::Unfreeze`, `event.amount_cents == 0`, and `ledger.state == EscrowState::Frozen`, THE SYSTEM SHALL return `Ok(next_ledger)` with `state == EscrowState::Funded`, unchanged cent balances, and `event.event_id` appended to `applied_event_ids`.
- **REQ-09**: WHEN `apply_escrow_event(ledger, event)` is called with a non-duplicate `event_id`, `event.action == ActionKind::Unfreeze`, `event.amount_cents == 0`, and `ledger.state == EscrowState::Funded`, THE SYSTEM SHALL return `Err(EscrowError::InvalidStateTransition { state: EscrowState::Funded, action: ActionKind::Unfreeze })`.

### 4.5 Release & Refund Actions
- **REQ-10**: WHEN `apply_escrow_event(ledger, event)` is called with a non-duplicate `event_id`, `event.action` is `ActionKind::Release` or `ActionKind::Refund`, and `ledger.state != EscrowState::Funded` (i.e., `Frozen` or `Closed`), THE SYSTEM SHALL return `Err` (`EscrowError::InvalidStateTransition` for `Frozen`, `EscrowError::LedgerClosed` for `Closed`).
- **REQ-11**: WHEN `apply_escrow_event(ledger, event)` is called with a non-duplicate `event_id`, `event.action` is `ActionKind::Release` or `ActionKind::Refund`, `ledger.state == EscrowState::Funded`, and `event.amount_cents < 1 || event.amount_cents > ledger.held_cents`, THE SYSTEM SHALL return `Err(EscrowError::InvalidAmount { .. })`.
- **REQ-12**: WHEN `apply_escrow_event(ledger, event)` is called with a non-duplicate `event_id`, `event.action == ActionKind::Release`, `ledger.state == EscrowState::Funded`, and `1 <= event.amount_cents <= ledger.held_cents`, THE SYSTEM SHALL deduct `event.amount_cents` from `held_cents` and add `event.amount_cents` to `released_cents` using checked integer arithmetic, append `event.event_id` to `applied_event_ids`, and set `state = EscrowState::Closed` if and only if the new `held_cents == 0` (otherwise `EscrowState::Funded`).
- **REQ-13**: WHEN `apply_escrow_event(ledger, event)` is called with a non-duplicate `event_id`, `event.action == ActionKind::Refund`, `ledger.state == EscrowState::Funded`, and `1 <= event.amount_cents <= ledger.held_cents`, THE SYSTEM SHALL deduct `event.amount_cents` from `held_cents` and add `event.amount_cents` to `refunded_cents` using checked integer arithmetic, append `event.event_id` to `applied_event_ids`, and set `state = EscrowState::Closed` if and only if the new `held_cents == 0` (otherwise `EscrowState::Funded`).

### 4.6 Invariants & Safety
- **REQ-14**: THE SYSTEM SHALL preserve exact integer cent conservation across every valid state transition such that `held_cents + released_cents + refunded_cents == principal_cents` and `held_cents >= 0`, `released_cents >= 0`, `refunded_cents >= 0`.
- **REQ-15**: THE SYSTEM SHALL perform all arithmetic using checked integer operations (`checked_sub`, `checked_add`) with zero floating-point types and zero `unwrap()`, `expect()`, or `panic!` calls in library code.
- **REQ-16**: THE SYSTEM SHALL keep `apply_escrow_event` pure with respect to its `&EscrowLedger` input, never mutating the caller's ledger on either `Ok` or `Err`.

---

## 5. Acceptance Scenarios

#### Scenario: Open escrow with positive principal
- **GIVEN** a positive principal amount of `10_000` cents
- **WHEN** `open_escrow(10_000)` is called
- **THEN** it returns `Ok(ledger)` with `principal_cents == 10_000`, `held_cents == 10_000`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState::Funded`, and `applied_event_ids.is_empty()`.

#### Scenario: Reject non-positive principal on open
- **GIVEN** a principal amount of `0` or `-500` cents
- **WHEN** `open_escrow(principal_cents)` is called
- **THEN** it returns `Err(EscrowError::InvalidPrincipal(principal_cents))`.

#### Scenario: Partial release followed by remaining refund closes escrow
- **GIVEN** a `Funded` escrow opened with `1_000` cents
- **WHEN** `Release` event `"ev-1"` for `400` cents is applied, followed by `Refund` event `"ev-2"` for `600` cents
- **THEN** after `"ev-1"`, `held_cents == 600`, `released_cents == 400`, `refunded_cents == 0`, and `state == EscrowState::Funded`; after `"ev-2"`, `held_cents == 0`, `released_cents == 400`, `refunded_cents == 600`, `state == EscrowState::Closed`, and `applied_event_ids == vec!["ev-1", "ev-2"]`.

#### Scenario: Duplicate event_id is idempotent in Funded, Frozen, and Closed states
- **GIVEN** an escrow ledger that has already applied `"ev-1"` (whether currently `Funded`, `Frozen`, or `Closed`)
- **WHEN** `apply_escrow_event` is called again with an `EscrowEvent` having `event_id == "ev-1"`
- **THEN** it returns `Ok(ledger.clone())` with identical balances, state, and `applied_event_ids`.

#### Scenario: Freeze blocks payouts until Unfreeze restores Funded state
- **GIVEN** a `Funded` escrow with `held_cents == 500`
- **WHEN** `Freeze` (`amount_cents == 0`, `"ev-freeze"`) is applied, then `Release` (`amount_cents == 100`, `"ev-rel-1"`) and `Refund` (`amount_cents == 100`, `"ev-ref-1"`) are attempted, then `Unfreeze` (`amount_cents == 0`, `"ev-unfreeze"`) is applied, then `Release` (`amount_cents == 100`, `"ev-rel-2"`) is applied
- **THEN** `Freeze` transitions state to `Frozen`; both payouts while `Frozen` return `Err`; `Unfreeze` transitions state back to `Funded`; and the subsequent `Release` succeeds with `held_cents == 400` and `released_cents == 100`.

#### Scenario: Freeze and Unfreeze reject non-zero amounts
- **GIVEN** a `Funded` escrow (for `Freeze`) or `Frozen` escrow (for `Unfreeze`)
- **WHEN** a `Freeze` or `Unfreeze` event with `amount_cents == 10` or `amount_cents == -1` is applied
- **THEN** `apply_escrow_event` returns `Err(EscrowError::InvalidAmount { .. })`.

#### Scenario: Release and Refund reject out-of-range amounts
- **GIVEN** a `Funded` escrow with `held_cents == 500`
- **WHEN** a `Release` or `Refund` event is applied with `amount_cents == 0`, `amount_cents == -50`, or `amount_cents == 501`
- **THEN** `apply_escrow_event` returns `Err(EscrowError::InvalidAmount { .. })`.

#### Scenario: Closed escrow rejects all new events
- **GIVEN** a `Closed` escrow (where `held_cents == 0`)
- **WHEN** any new (non-duplicate) `Release`, `Refund`, `Freeze`, or `Unfreeze` event is applied
- **THEN** `apply_escrow_event` returns `Err(EscrowError::LedgerClosed)`.

#### Scenario: Redundant Freeze or Unfreeze transitions are rejected
- **GIVEN** a `Frozen` escrow receiving a new `Freeze` (`amount_cents == 0`), or a `Funded` escrow receiving a new `Unfreeze` (`amount_cents == 0`)
- **WHEN** `apply_escrow_event` is called
- **THEN** it returns `Err(EscrowError::InvalidStateTransition { .. })`.
