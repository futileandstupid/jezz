# Design Document: `escrow_rs`

## 1. Architecture Overview

`escrow_rs` is a pure, deterministic, zero-dependency Rust 2024 edition library crate implementing an integer-cent escrow ledger state machine. All state transitions are modeled as pure functions (`open_escrow` and `apply_escrow_event`) that take immutable inputs and return `Result<EscrowLedger, EscrowError>` without mutating caller state in place.

### Crate Layout

- `Cargo.toml`: Package metadata (`name = "escrow_rs"`, `edition = "2024"`, no external runtime dependencies).
- `src/lib.rs`: Public domain types (`EscrowState`, `ActionKind`, `EscrowEvent`, `EscrowLedger`, `EscrowError`), `Display`/`Error` trait implementations, and the state machine functions `open_escrow` and `apply_escrow_event`.
- `tests/escrow_test.rs`: Integration test suite verifying all functional requirements (REQ-1 through REQ-10) and acceptance scenarios.

## 2. Public Types & Function Signatures

All public symbols live at the crate root (`src/lib.rs`) and match `spec.md` verbatim:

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
    InvalidPrincipal,
    ClosedLedger,
    InvalidState,
    InvalidAmount,
    InsufficientHeldFunds,
}

pub fn open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>

pub fn apply_escrow_event(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError>
```

`EscrowError` also implements `std::fmt::Display` and `std::error::Error` for idiomatic error propagation without panicking.

## 3. State Machine & Algorithms

### 3.1 `open_escrow(principal_cents: i64)` (REQ-1, REQ-2)

1. Validate `principal_cents > 0`. If `principal_cents <= 0`, return `Err(EscrowError::InvalidPrincipal)`.
2. Construct and return `Ok(EscrowLedger { principal_cents, held_cents: principal_cents, released_cents: 0, refunded_cents: 0, state: EscrowState::Funded, applied_event_ids: Vec::new() })`.

### 3.2 `apply_escrow_event(ledger: &EscrowLedger, event: &EscrowEvent)`

Evaluation proceeds in a strict guard order so idempotency always takes precedence over terminal-state and validation checks:

1. **Idempotency Guard (REQ-3):**
   - Check `ledger.applied_event_ids.iter().any(|id| id == &event.event_id)`.
   - If found, immediately return `Ok(ledger.clone())` regardless of whether `ledger.state` is `Funded`, `Frozen`, or `Closed`.
2. **Terminal Closed Guard (REQ-4):**
   - If `ledger.state == EscrowState::Closed`, return `Err(EscrowError::ClosedLedger)`.
3. **Action Dispatch:**
   - **Control Actions (`ActionKind::Freeze` / `ActionKind::Unfreeze`) (REQ-5, REQ-6, REQ-7):**
     - Validate `event.amount_cents == 0`; otherwise return `Err(EscrowError::InvalidAmount)`.
     - Determine required prior state and target state:
       - `Freeze`: requires `ledger.state == EscrowState::Funded`, transitions to `EscrowState::Frozen`.
       - `Unfreeze`: requires `ledger.state == EscrowState::Frozen`, transitions to `EscrowState::Funded`.
     - If `ledger.state` does not match the required state, return `Err(EscrowError::InvalidState)`.
     - Clone `ledger`, update `state`, push `event.event_id.clone()` to `applied_event_ids`, and return `Ok(updated)`.
   - **Payout Actions (`ActionKind::Release` / `ActionKind::Refund`) (REQ-8, REQ-9, REQ-10):**
     - Validate `ledger.state == EscrowState::Funded`; otherwise return `Err(EscrowError::InvalidState)`.
     - Validate `event.amount_cents > 0`; otherwise return `Err(EscrowError::InvalidAmount)`.
     - Validate `event.amount_cents <= ledger.held_cents`; otherwise return `Err(EscrowError::InsufficientHeldFunds)`.
     - Perform exact `i64` integer arithmetic using checked operations (`checked_sub` on `held_cents`, `checked_add` on `released_cents` or `refunded_cents`), mapping any hypothetical overflow to `Err(EscrowError::InvalidAmount)` so `src/lib.rs` contains zero `unwrap()`, `expect()`, or `panic!` calls.
     - Compute `next_state`: `if next_held_cents == 0 { EscrowState::Closed } else { EscrowState::Funded }`.
     - Clone `ledger`, apply updated balances and `next_state`, push `event.event_id.clone()` to `applied_event_ids`, and return `Ok(updated)`.

### 3.3 Shared Helper Design

To avoid duplicating transition-finalization logic across `Freeze`, `Unfreeze`, `Release`, and `Refund`, internal helpers in `src/lib.rs` (e.g., `apply_control_transition` and `apply_payout`) encapsulate the shared validation and `applied_event_ids` recording.

## 4. Invariants & Error Handling

- **Cent Conservation Invariant:** Every successful `open_escrow` and `apply_escrow_event` call preserves `principal_cents == held_cents + released_cents + refunded_cents` using exact `i64` arithmetic.
- **No Panics:** Library code in `src/lib.rs` forbids `unwrap()`, `expect()`, `panic!`, and unchecked indexing.
- **Error Mapping Summary:**
  - `principal_cents <= 0` -> `EscrowError::InvalidPrincipal`
  - New event on `Closed` ledger -> `EscrowError::ClosedLedger`
  - `Freeze` when not `Funded`, `Unfreeze` when not `Frozen`, `Release`/`Refund` when `Frozen` -> `EscrowError::InvalidState`
  - Non-zero amount on `Freeze`/`Unfreeze`, or non-positive (`<= 0`) amount on `Release`/`Refund` -> `EscrowError::InvalidAmount`
  - Payout `amount_cents > ledger.held_cents` -> `EscrowError::InsufficientHeldFunds`

## 5. Verification Plan (`tests/escrow_test.rs`)

Integration tests in `tests/escrow_test.rs` will cover:
1. Opening an escrow with positive `principal_cents` and rejecting `0` or negative values.
2. Partial `Release` and `Refund` payouts conserving total cents and keeping state `Funded`.
3. Full payout (`held_cents == 0`) transitioning state to `Closed`.
4. Idempotent replay of duplicate `event_id` in `Funded`, `Frozen`, and `Closed` states.
5. `Freeze` and `Unfreeze` transitions with `amount_cents == 0`, rejection of non-zero amounts, and rejection of invalid source states (`Freeze` on `Frozen`, `Unfreeze` on `Funded`).
6. Rejection of `Release` and `Refund` while `Frozen`.
7. Rejection of any new `event_id` while `Closed`.
8. Rejection of payout amounts `<= 0` or `> held_cents`.
