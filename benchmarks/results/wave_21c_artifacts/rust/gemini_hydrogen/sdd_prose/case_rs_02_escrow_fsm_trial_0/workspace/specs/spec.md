# Specification: `escrow_rs`

## 1. Overview
`escrow_rs` is a Rust 2024 edition library crate (`src/lib.rs`) with integration tests (`tests/escrow_test.rs`) that models an immutable-style, idempotent escrow ledger using exact integer cent arithmetic (`i64`) and explicit `Result<T, EscrowError>` error handling without `unwrap()`, `expect()`, or `panic!` in library code.

## 2. Public API Contract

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
    // Explicit error variants for invalid principal, closed state, frozen state,
    // invalid state transition, and invalid amount.
}

pub fn open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>;

pub fn apply_escrow_event(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError>;
```

## 3. Persona User Stories

### Story 1: Opening an Escrow Ledger
As a **Platform Settlement Service**, I want to open an escrow ledger with a strictly positive integer principal in cents, so that funds are tracked with exact conservation and no floating-point rounding errors.

### Story 2: Releasing and Refunding Funds
As an **Escrow Operator**, I want to release or refund partial or full held amounts while the escrow is `Funded`, so that payouts are accurately accounted for and the escrow automatically transitions to `Closed` when `held_cents` reaches zero.

### Story 3: Freezing and Unfreezing an Escrow
As a **Compliance Reviewer**, I want to freeze a `Funded` escrow and later unfreeze a `Frozen` escrow using zero-amount control events, so that payouts are blocked during disputes without altering held balances.

### Story 4: Idempotent Event Replay
As a **Distributed Event Consumer**, I want duplicate `event_id` deliveries to return the existing ledger unchanged in any state, so that at-least-once message delivery never double-applies payouts or fails on already-processed events.

## 4. EARS Requirements

- **REQ-1 (Opening Validation):** WHEN `open_escrow(principal_cents)` is called with `principal_cents <= 0`, THE SYSTEM SHALL return `Err(EscrowError)`. WHEN `principal_cents > 0`, THE SYSTEM SHALL return `Ok(EscrowLedger)` with `principal_cents`, `held_cents == principal_cents`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState::Funded`, and `applied_event_ids` empty.
- **REQ-2 (Idempotency Across All States):** WHEN `apply_escrow_event(ledger, event)` is called with an `event.event_id` already present in `ledger.applied_event_ids`, THE SYSTEM SHALL return `Ok(ledger.clone())` unchanged regardless of whether `ledger.state` is `Funded`, `Frozen`, or `Closed`.
- **REQ-3 (Closed State Immutability):** WHEN `apply_escrow_event(ledger, event)` is called on a ledger with `ledger.state == EscrowState::Closed` and a non-duplicate `event.event_id`, THE SYSTEM SHALL return `Err(EscrowError)`.
- **REQ-4 (Zero-Amount Control Events):** WHEN `event.action` is `ActionKind::Freeze` or `ActionKind::Unfreeze` and `event.amount_cents != 0`, THE SYSTEM SHALL return `Err(EscrowError)`.
- **REQ-5 (Freeze / Unfreeze Transitions):** WHEN `event.action == ActionKind::Freeze`, `event.amount_cents == 0`, and `ledger.state == EscrowState::Funded`, THE SYSTEM SHALL transition `state` to `EscrowState::Frozen` and record `event.event_id` in `applied_event_ids`. WHEN `event.action == ActionKind::Unfreeze`, `event.amount_cents == 0`, and `ledger.state == EscrowState::Frozen`, THE SYSTEM SHALL transition `state` to `EscrowState::Funded` and record `event.event_id` in `applied_event_ids`. WHEN `Freeze` is applied to `Frozen` or `Unfreeze` is applied to `Funded`, THE SYSTEM SHALL return `Err(EscrowError)`.
- **REQ-6 (Payout State & Bounds):** WHEN `event.action` is `ActionKind::Release` or `ActionKind::Refund`, THE SYSTEM SHALL require `ledger.state == EscrowState::Funded` and `1 <= event.amount_cents <= ledger.held_cents`; otherwise, THE SYSTEM SHALL return `Err(EscrowError)`.
- **REQ-7 (Balance Conservation & Auto-Close):** WHEN a valid `Release` or `Refund` event is applied, THE SYSTEM SHALL subtract `event.amount_cents` from `held_cents`, add `event.amount_cents` to `released_cents` (for `Release`) or `refunded_cents` (for `Refund`), append `event.event_id` to `applied_event_ids`, preserve `held_cents + released_cents + refunded_cents == principal_cents`, and set `state = EscrowState::Closed` if and only if the updated `held_cents == 0`.
- **REQ-8 (Safety & Error Discipline):** THE SYSTEM SHALL NOT use `unwrap()`, `expect()`, `panic!()`, or floating-point arithmetic in `src/lib.rs`.

## 5. Acceptance Scenarios

#### Scenario: Open valid escrow
GIVEN a positive principal of `10_000` cents
WHEN `open_escrow(10_000)` is called
THEN it returns `Ok(ledger)` with `held_cents == 10_000`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState::Funded`, and empty `applied_event_ids`.

#### Scenario: Reject non-positive principal
GIVEN a principal of `0` or `-500` cents
WHEN `open_escrow(principal_cents)` is called
THEN it returns `Err(EscrowError)`.

#### Scenario: Partial release and full refund closes escrow
GIVEN a `Funded` ledger with `principal_cents == 10_000` and `held_cents == 10_000`
WHEN a `Release` event `"ev-1"` for `4_000` cents is applied, followed by a `Refund` event `"ev-2"` for `6_000` cents
THEN after `"ev-1"`, `held_cents == 6_000`, `released_cents == 4_000`, and `state == EscrowState::Funded`
AND after `"ev-2"`, `held_cents == 0`, `refunded_cents == 6_000`, `state == EscrowState::Closed`, and `applied_event_ids == vec!["ev-1", "ev-2"]`.

#### Scenario: Duplicate event_id is idempotent in any state including Closed
GIVEN a `Closed` ledger whose `applied_event_ids` contains `"ev-2"`
WHEN `apply_escrow_event` is called again with `event_id == "ev-2"`
THEN it returns `Ok(ledger.clone())` unchanged.

#### Scenario: Closed ledger rejects new events
GIVEN a `Closed` ledger
WHEN `apply_escrow_event` is called with a new `event_id` not in `applied_event_ids`
THEN it returns `Err(EscrowError)`.

#### Scenario: Freeze blocks payouts until Unfreeze
GIVEN a `Funded` ledger with `held_cents == 5_000`
WHEN a `Freeze` event with `amount_cents == 0` is applied
THEN `state` becomes `EscrowState::Frozen`
AND a subsequent `Release` or `Refund` event returns `Err(EscrowError)`
AND an `Unfreeze` event with `amount_cents == 0` restores `state` to `EscrowState::Funded`.

#### Scenario: Reject non-zero Freeze/Unfreeze or out-of-bounds payout
GIVEN a `Funded` ledger with `held_cents == 5_000`
WHEN `Freeze` is called with `amount_cents == 100`, or `Release` is called with `amount_cents == 0` or `amount_cents == 5_001`
THEN `apply_escrow_event` returns `Err(EscrowError)`.