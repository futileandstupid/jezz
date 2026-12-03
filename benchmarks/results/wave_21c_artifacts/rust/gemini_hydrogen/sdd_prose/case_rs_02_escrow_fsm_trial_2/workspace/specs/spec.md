# Specification: `escrow_rs`

## Overview

The `escrow_rs` crate (Rust 2024 edition, implemented in `src/lib.rs` with integration tests in `tests/escrow_test.rs`) provides a deterministic, pure-functional, integer-cent escrow ledger state machine. All monetary values are represented in exact `i64` cents to strictly conserve principal across holds, releases, and refunds without floating-point arithmetic or panicking library calls.

---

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
    // Explicit domain error variants (e.g., InvalidPrincipal, ClosedEscrow,
    // InvalidAmount, InvalidStateTransition)
}

pub fn open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>

pub fn apply_escrow_event(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError>
```

---

## Persona User Stories

1. **Escrow Originator**
   - As an escrow originator, I want to open an escrow ledger with a strictly positive integer principal in cents, so that funds are accurately initialized in the `Funded` state without rounding errors.
2. **Payment Processor (Idempotency)**
   - As a payment processor, I want duplicate `event_id` submissions to return the existing ledger unchanged regardless of current state, so that network retries never double-release or double-refund funds.
3. **Dispute / Compliance Operator**
   - As a compliance operator, I want to freeze and unfreeze an active escrow with zero-cent control events, so that payouts are blocked during disputes and resumed once resolved.
4. **Settlement Service**
   - As a settlement service, I want to release or refund partial or full held amounts while `Funded` and automatically transition to `Closed` when `held_cents` reaches `0`, so that principal is strictly conserved and closed escrows reject further mutations.

---

## EARS Requirements

### Initialization (`open_escrow`)
- **REQ-001**: WHEN `open_escrow(principal_cents)` is called with `principal_cents <= 0`, THE SYSTEM SHALL return `Err(EscrowError::...)` without panicking.
- **REQ-002**: WHEN `open_escrow(principal_cents)` is called with `principal_cents > 0`, THE SYSTEM SHALL return `Ok(EscrowLedger)` with `principal_cents` set to the input, `held_cents == principal_cents`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState::Funded`, and `applied_event_ids` empty.

### Idempotency & Terminal State (`apply_escrow_event`)
- **REQ-003**: WHEN `apply_escrow_event(ledger, event)` is called with an `event.event_id` already present in `ledger.applied_event_ids`, THE SYSTEM SHALL return `Ok(ledger.clone())` unchanged in any `EscrowState` (`Funded`, `Frozen`, or `Closed`).
- **REQ-004**: WHEN `apply_escrow_event(ledger, event)` is called with a non-duplicate `event.event_id` and `ledger.state == EscrowState::Closed`, THE SYSTEM SHALL return `Err(EscrowError::...)`.

### Control Actions (`Freeze` / `Unfreeze`)
- **REQ-005**: WHEN `event.action` is `ActionKind::Freeze` or `ActionKind::Unfreeze` and `event.amount_cents != 0`, THE SYSTEM SHALL return `Err(EscrowError::...)`.
- **REQ-006**: WHEN `event.action` is `ActionKind::Freeze`, `event.amount_cents == 0`, and `ledger.state == EscrowState::Funded`, THE SYSTEM SHALL transition the returned ledger's `state` to `EscrowState::Frozen` and append `event.event_id` to `applied_event_ids`.
- **REQ-007**: WHEN `event.action` is `ActionKind::Freeze` and `ledger.state == EscrowState::Frozen`, THE SYSTEM SHALL return `Err(EscrowError::...)`.
- **REQ-008**: WHEN `event.action` is `ActionKind::Unfreeze`, `event.amount_cents == 0`, and `ledger.state == EscrowState::Frozen`, THE SYSTEM SHALL transition the returned ledger's `state` to `EscrowState::Funded` and append `event.event_id` to `applied_event_ids`.
- **REQ-009**: WHEN `event.action` is `ActionKind::Unfreeze` and `ledger.state == EscrowState::Funded`, THE SYSTEM SHALL return `Err(EscrowError::...)`.

### Payout Actions (`Release` / `Refund`)
- **REQ-010**: WHEN `event.action` is `ActionKind::Release` or `ActionKind::Refund` and `ledger.state != EscrowState::Funded` (`Frozen` or `Closed`), THE SYSTEM SHALL return `Err(EscrowError::...)`.
- **REQ-011**: WHEN `event.action` is `ActionKind::Release` or `ActionKind::Refund` and `event.amount_cents < 1` or `event.amount_cents > ledger.held_cents`, THE SYSTEM SHALL return `Err(EscrowError::...)`.
- **REQ-012**: WHEN `event.action` is `ActionKind::Release` on a `Funded` ledger with `1 <= event.amount_cents <= ledger.held_cents`, THE SYSTEM SHALL subtract `event.amount_cents` from `held_cents`, add `event.amount_cents` to `released_cents`, append `event.event_id` to `applied_event_ids`, and set `state` to `EscrowState::Closed` if and only if the resulting `held_cents == 0` (otherwise keeping `EscrowState::Funded`).
- **REQ-013**: WHEN `event.action` is `ActionKind::Refund` on a `Funded` ledger with `1 <= event.amount_cents <= ledger.held_cents`, THE SYSTEM SHALL subtract `event.amount_cents` from `held_cents`, add `event.amount_cents` to `refunded_cents`, append `event.event_id` to `applied_event_ids`, and set `state` to `EscrowState::Closed` if and only if the resulting `held_cents == 0` (otherwise keeping `EscrowState::Funded`).

### Conservation & Safety
- **REQ-014**: THE SYSTEM SHALL maintain the exact integer invariant `principal_cents == held_cents + released_cents + refunded_cents` after `open_escrow` and every successful `apply_escrow_event`, using checked/exact integer arithmetic with no `unwrap()`, `expect()`, or `panic!` in `src/lib.rs`.

---

## Acceptance Scenarios

#### Scenario: Open escrow with valid principal
- GIVEN a positive principal of `10_000` cents
- WHEN `open_escrow(10_000)` is called
- THEN it returns `Ok(ledger)` with `principal_cents == 10_000`, `held_cents == 10_000`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState::Funded`, and `applied_event_ids.is_empty()`.

#### Scenario: Reject non-positive principal
- GIVEN a principal of `0` or `-500` cents
- WHEN `open_escrow(principal_cents)` is called
- THEN it returns `Err(EscrowError::...)`.

#### Scenario: Partial release followed by full refund closes escrow
- GIVEN a `Funded` ledger with `held_cents == 10_000`
- WHEN `apply_escrow_event` applies `Release` of `4_000` cents (`evt-1`), then `Refund` of `6_000` cents (`evt-2`)
- THEN after `evt-1`, `held_cents == 6_000`, `released_cents == 4_000`, `state == EscrowState::Funded`; after `evt-2`, `held_cents == 0`, `refunded_cents == 6_000`, `state == EscrowState::Closed`, and `principal_cents == held_cents + released_cents + refunded_cents`.

#### Scenario: Freeze blocks payouts until unfrozen
- GIVEN a `Funded` ledger with `held_cents == 5_000`
- WHEN `Freeze` with `amount_cents == 0` (`evt-freeze`) is applied, followed by `Release` of `1_000` (`evt-rel`), followed by `Unfreeze` with `amount_cents == 0` (`evt-unfreeze`), followed by `Release` of `1_000` (`evt-rel-2`)
- THEN `evt-freeze` transitions state to `Frozen`; `evt-rel` returns `Err`; `evt-unfreeze` transitions state to `Funded`; `evt-rel-2` succeeds with `held_cents == 4_000` and `released_cents == 1_000`.

#### Scenario: Freeze or Unfreeze with non-zero amount fails
- GIVEN a `Funded` or `Frozen` ledger
- WHEN `Freeze` or `Unfreeze` is called with `amount_cents != 0`
- THEN `apply_escrow_event` returns `Err`.

#### Scenario: Payout out of bounds fails
- GIVEN a `Funded` ledger with `held_cents == 5_000`
- WHEN `Release` or `Refund` is called with `amount_cents == 0`, `amount_cents == -100`, or `amount_cents == 5_001`
- THEN `apply_escrow_event` returns `Err`.

#### Scenario: Duplicate event_id is idempotent in any state
- GIVEN a ledger in `Funded`, `Frozen`, or `Closed` state where `"evt-1"` is already in `applied_event_ids`
- WHEN `apply_escrow_event` is called again with `event_id == "evt-1"` (even if the ledger is `Closed`)
- THEN it returns `Ok(ledger.clone())` unchanged.

#### Scenario: Closed escrow rejects new events
- GIVEN a `Closed` ledger where `"evt-new"` is not in `applied_event_ids`
- WHEN `apply_escrow_event` is called with `event_id == "evt-new"` for any `ActionKind`
- THEN it returns `Err`.
