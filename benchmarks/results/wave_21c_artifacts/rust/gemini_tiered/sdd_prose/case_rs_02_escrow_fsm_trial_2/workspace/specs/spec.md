# Specification: `escrow_rs` — Deterministic Integer-Cent Escrow Ledger

## 1. Overview

`escrow_rs` is a Rust 2024 edition library crate implementing an immutable, deterministic escrow ledger state machine. It tracks funds in exact integer cents (`i64`), enforces strict conservation of principal across held, released, and refunded balances, supports idempotent event replay by `event_id`, and returns explicit `Result<T, EscrowError>` values without panicking.

### Crate Layout
- `src/lib.rs` — Public types, error definitions, and pure escrow transition functions.
- `tests/escrow_test.rs` — Integration test suite verifying normal flows, state transitions, idempotency, cent conservation, and error edge cases.

---

## 2. Public API Signatures

The crate `escrow_rs` SHALL expose the following exact public types and functions from `src/lib.rs`:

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
    NonZeroAdministrativeAmount { action: ActionKind, amount_cents: i64 },
    InvalidPayoutAmount { amount_cents: i64, held_cents: i64 },
    ArithmeticOverflow,
}

pub fn open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>;

pub fn apply_escrow_event(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError>;
```

`EscrowError` SHALL also implement `std::fmt::Display` and `std::error::Error`.

---

## 3. Persona User Stories

### US-1: Opening a Funded Escrow
As a **marketplace platform integrator**, I want to open an escrow ledger with a strictly positive integer-cent principal, so that funds are safely held in the `Funded` state with exact cent accounting from the start.

### US-2: Partial and Full Payouts (Release & Refund)
As an **escrow settlement service**, I want to apply `Release` and `Refund` events against a `Funded` escrow for positive cent amounts up to `held_cents`, so that funds are disbursed accurately and the escrow automatically transitions to `Closed` when `held_cents` reaches `0`.

### US-3: Dispute Hold Management (Freeze & Unfreeze)
As a **risk and dispute operator**, I want to `Freeze` a `Funded` escrow and later `Unfreeze` a `Frozen` escrow using zero-cent administrative events, so that payouts are blocked during a dispute without altering balances.

### US-4: Idempotent Event Replay
As a **distributed message consumer**, I want replaying an event with an already-applied `event_id` to return an unchanged clone of the current ledger in any state (including `Closed`), so that at-least-once event delivery never double-spends or fails spuriously.

### US-5: Terminal Closed Enforcement & Panic-Free Safety
As a **financial auditor**, I want `Closed` escrows to reject all new events and all library functions to use checked integer arithmetic and explicit `Result` errors without `unwrap()`, `expect()`, or `panic!`, so that ledgers remain auditable, crash-free, and strictly cent-conserving.

---

## 4. EARS Requirements

### 4.1 Escrow Initialization (`open_escrow`)
- **REQ-001**: WHEN `open_escrow(principal_cents)` is called with `principal_cents <= 0`, THE SYSTEM SHALL return `Err(EscrowError::InvalidPrincipal { principal_cents })`.
- **REQ-002**: WHEN `open_escrow(principal_cents)` is called with `principal_cents > 0`, THE SYSTEM SHALL return `Ok(EscrowLedger)` with `principal_cents`, `held_cents == principal_cents`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState::Funded`, and `applied_event_ids` empty.

### 4.2 Idempotency (`apply_escrow_event`)
- **REQ-003**: WHEN `apply_escrow_event(ledger, event)` is called with an `event.event_id` that already exists in `ledger.applied_event_ids`, THE SYSTEM SHALL return `Ok(ledger.clone())` unchanged regardless of `ledger.state` (`Funded`, `Frozen`, or `Closed`) and regardless of `event.action` or `event.amount_cents`.

### 4.3 Closed State Rejection
- **REQ-004**: WHEN `apply_escrow_event(ledger, event)` is called on a ledger in `EscrowState::Closed` with an `event.event_id` not present in `ledger.applied_event_ids`, THE SYSTEM SHALL return `Err(EscrowError::EscrowClosed)`.

### 4.4 Freeze and Unfreeze Transitions
- **REQ-005**: WHEN `apply_escrow_event(ledger, event)` is called with `ActionKind::Freeze` or `ActionKind::Unfreeze` and `event.amount_cents != 0` on a non-closed ledger with a new `event_id`, THE SYSTEM SHALL return `Err(EscrowError::NonZeroAdministrativeAmount { action, amount_cents })`.
- **REQ-006**: WHEN `apply_escrow_event(ledger, event)` is called with `ActionKind::Freeze`, `event.amount_cents == 0`, and `ledger.state == EscrowState::Funded`, THE SYSTEM SHALL return `Ok(new_ledger)` with `state == EscrowState::Frozen`, unchanged balances, and `event.event_id` appended to `applied_event_ids`.
- **REQ-007**: WHEN `apply_escrow_event(ledger, event)` is called with `ActionKind::Freeze` while `ledger.state == EscrowState::Frozen`, THE SYSTEM SHALL return `Err(EscrowError::InvalidStateTransition { state: EscrowState::Frozen, action: ActionKind::Freeze })`.
- **REQ-008**: WHEN `apply_escrow_event(ledger, event)` is called with `ActionKind::Unfreeze`, `event.amount_cents == 0`, and `ledger.state == EscrowState::Frozen`, THE SYSTEM SHALL return `Ok(new_ledger)` with `state == EscrowState::Funded`, unchanged balances, and `event.event_id` appended to `applied_event_ids`.
- **REQ-009**: WHEN `apply_escrow_event(ledger, event)` is called with `ActionKind::Unfreeze` while `ledger.state == EscrowState::Funded`, THE SYSTEM SHALL return `Err(EscrowError::InvalidStateTransition { state: EscrowState::Funded, action: ActionKind::Unfreeze })`.

### 4.5 Release and Refund Payouts
- **REQ-010**: WHEN `apply_escrow_event(ledger, event)` is called with `ActionKind::Release` or `ActionKind::Refund` while `ledger.state == EscrowState::Frozen`, THE SYSTEM SHALL return `Err(EscrowError::InvalidStateTransition { state: EscrowState::Frozen, action })`.
- **REQ-011**: WHEN `apply_escrow_event(ledger, event)` is called with `ActionKind::Release` or `ActionKind::Refund` while `ledger.state == EscrowState::Funded` and (`event.amount_cents < 1` or `event.amount_cents > ledger.held_cents`), THE SYSTEM SHALL return `Err(EscrowError::InvalidPayoutAmount { amount_cents, held_cents })`.
- **REQ-012**: WHEN `apply_escrow_event(ledger, event)` is called with `ActionKind::Release`, `ledger.state == EscrowState::Funded`, and `1 <= event.amount_cents <= ledger.held_cents`, THE SYSTEM SHALL return `Ok(new_ledger)` with `held_cents == ledger.held_cents - event.amount_cents`, `released_cents == ledger.released_cents + event.amount_cents`, `refunded_cents == ledger.refunded_cents`, `state == EscrowState::Closed` if and only if `new_ledger.held_cents == 0` (otherwise `EscrowState::Funded`), and `event.event_id` appended to `applied_event_ids`.
- **REQ-013**: WHEN `apply_escrow_event(ledger, event)` is called with `ActionKind::Refund`, `ledger.state == EscrowState::Funded`, and `1 <= event.amount_cents <= ledger.held_cents`, THE SYSTEM SHALL return `Ok(new_ledger)` with `held_cents == ledger.held_cents - event.amount_cents`, `refunded_cents == ledger.refunded_cents + event.amount_cents`, `released_cents == ledger.released_cents`, `state == EscrowState::Closed` if and only if `new_ledger.held_cents == 0` (otherwise `EscrowState::Funded`), and `event.event_id` appended to `applied_event_ids`.

### 4.6 Invariants & Engineering Governance
- **REQ-014**: WHEN any valid sequence of operations is executed via `open_escrow` and `apply_escrow_event`, THE SYSTEM SHALL preserve the exact integer conservation invariant `held_cents + released_cents + refunded_cents == principal_cents` using checked `i64` arithmetic without floating-point operations.
- **REQ-015**: WHEN `src/lib.rs` is compiled and executed, THE SYSTEM SHALL contain no `unwrap()`, `expect()`, or `panic!` calls in library code and SHALL return `Err(EscrowError::ArithmeticOverflow)` if any checked integer operation overflows.

---

## 5. Acceptance Scenarios

#### Scenario: Open escrow with valid positive principal
- **GIVEN** a `principal_cents` value of `10_000`
- **WHEN** `open_escrow(10_000)` is called
- **THEN** it returns `Ok(ledger)` with `principal_cents == 10_000`, `held_cents == 10_000`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState::Funded`, and `applied_event_ids.is_empty()`

#### Scenario: Reject opening escrow with zero or negative principal
- **GIVEN** a `principal_cents` value of `0` or `-500`
- **WHEN** `open_escrow(principal_cents)` is called
- **THEN** it returns `Err(EscrowError::InvalidPrincipal { principal_cents })`

#### Scenario: Partial release followed by remaining refund closes the escrow
- **GIVEN** a `Funded` escrow ledger opened with `10_000` cents
- **WHEN** `apply_escrow_event` is called with `Release` (`event_id: "evt-1"`, `amount_cents: 6_000`) and then `Refund` (`event_id: "evt-2"`, `amount_cents: 4_000`)
- **THEN** after `evt-1`, `held_cents == 4_000`, `released_cents == 6_000`, `refunded_cents == 0`, and `state == EscrowState::Funded`
- **AND** after `evt-2`, `held_cents == 0`, `released_cents == 6_000`, `refunded_cents == 4_000`, `state == EscrowState::Closed`, and `applied_event_ids == vec!["evt-1", "evt-2"]`

#### Scenario: Freeze blocks payouts until Unfreeze restores Funded state
- **GIVEN** a `Funded` escrow ledger with `5_000` held cents
- **WHEN** `Freeze` (`event_id: "frz-1"`, `amount_cents: 0`) is applied
- **THEN** `state` becomes `EscrowState::Frozen` and balances are unchanged
- **AND** attempting `Release` or `Refund` with a new `event_id` returns `Err(EscrowError::InvalidStateTransition { .. })`
- **AND** applying `Unfreeze` (`event_id: "unfrz-1"`, `amount_cents: 0`) restores `state == EscrowState::Funded`, after which `Release` succeeds

#### Scenario: Reject Freeze or Unfreeze with non-zero amount
- **GIVEN** a `Funded` (or `Frozen`) escrow ledger
- **WHEN** `apply_escrow_event` is called with `ActionKind::Freeze` (or `ActionKind::Unfreeze`) and `amount_cents: 100` (or `-1`)
- **THEN** it returns `Err(EscrowError::NonZeroAdministrativeAmount { .. })`

#### Scenario: Reject payout with zero, negative, or exceeding amount
- **GIVEN** a `Funded` escrow ledger with `5_000` held cents
- **WHEN** `apply_escrow_event` is called with `Release` or `Refund` and `amount_cents` equal to `0`, `-10`, or `5_001`
- **THEN** it returns `Err(EscrowError::InvalidPayoutAmount { .. })`

#### Scenario: Duplicate event_id is idempotent in any state including Closed
- **GIVEN** an escrow ledger in `Funded`, `Frozen`, or `Closed` state where `"evt-1"` is already in `applied_event_ids`
- **WHEN** `apply_escrow_event` is called again with `event_id: "evt-1"`
- **THEN** it returns `Ok(ledger.clone())` with identical balances, state, and `applied_event_ids`

#### Scenario: Closed escrow rejects any new event
- **GIVEN** an escrow ledger in `EscrowState::Closed`
- **WHEN** `apply_escrow_event` is called with any action (`Release`, `Refund`, `Freeze`, or `Unfreeze`) and a new `event_id` not in `applied_event_ids`
- **THEN** it returns `Err(EscrowError::EscrowClosed)`
