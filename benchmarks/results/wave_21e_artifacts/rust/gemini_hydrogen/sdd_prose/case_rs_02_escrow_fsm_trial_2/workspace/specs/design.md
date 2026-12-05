# Design Document: `escrow_rs` Escrow Ledger Crate

## 1. Architecture & Crate Layout

`escrow_rs` is a pure-Rust library crate targeting **Rust 2024 edition** (`edition = "2024"` in `Cargo.toml`) with zero external runtime dependencies. It models an immutable-style, event-driven escrow ledger using exact `i64` integer cent arithmetic and explicit `Result<T, EscrowError>` error handling.

### File Structure

- `Cargo.toml` — Package manifest specifying `name = "escrow_rs"` and `edition = "2024"`.
- `src/lib.rs` — Core library module containing all public types, enums, error definitions, and pure state-transition functions (`open_escrow`, `apply_escrow_event`), plus internal helpers. Contains zero `unwrap()`, `expect()`, or `panic!` calls.
- `tests/escrow_test.rs` — Integration test suite verifying all requirements (`REQ-1` through `REQ-12`) and acceptance scenarios.

### Design Principles

1. **Immutability by Value**: `open_escrow` and `apply_escrow_event` never mutate inputs in place; `apply_escrow_event` borrows `&EscrowLedger` and `&EscrowEvent` and returns a new `Result<EscrowLedger, EscrowError>`.
2. **Exact Integer Arithmetic**: All monetary values are represented in integer cents (`i64`). Checked arithmetic (`checked_sub`, `checked_add`) is used for every balance update.
3. **Strict Conservation Invariant**: At all times for any valid `EscrowLedger`, `held_cents + released_cents + refunded_cents == principal_cents`, with `principal_cents > 0`, `held_cents >= 0`, `released_cents >= 0`, and `refunded_cents >= 0`.
4. **Zero-Panic Library Code**: No `unwrap()`, `expect()`, `panic!`, or unchecked indexing/arithmetic in `src/lib.rs`.

---

## 2. Exact Public API & Type Definitions

All public items live in `src/lib.rs`:

```rust
use std::fmt;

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
    InvalidStateTransition {
        state: EscrowState,
        action: ActionKind,
    },
    InvalidAmount(i64),
    ArithmeticOverflow,
}

pub fn open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>

pub fn apply_escrow_event(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError>
```

`EscrowError` also implements `std::fmt::Display` and `std::error::Error` for idiomatic Rust error propagation without panics.

---

## 3. State Machine & Transition Rules

```text
               Freeze (amount == 0)
  +--------+ -------------------------> +--------+
  | Funded |                            | Frozen |
  +--------+ <------------------------- +--------+
      |        Unfreeze (amount == 0)
      |
      | Release / Refund (1 <= amount <= held_cents)
      |   - if new held_cents > 0  -> remains Funded
      |   - if new held_cents == 0 -> transitions to Closed
      v
  +--------+
  | Closed |  (Terminal state for new events; duplicate event_ids return Ok(ledger.clone()))
  +--------+
```

### Precedence of Evaluation in `apply_escrow_event`

The order of checks is critical to satisfy `REQ-3` through `REQ-11`:

1. **Idempotency Check (`REQ-3`)**: Check if `ledger.applied_event_ids.iter().any(|id| id == &event.event_id)`.
   - Applies in **any** state (`Funded`, `Frozen`, or `Closed`).
   - If found, immediately return `Ok(ledger.clone())` without altering balances, state, or `applied_event_ids`.
2. **Closed State Rejection (`REQ-4`)**: If `ledger.state == EscrowState::Closed`, return `Err(EscrowError::LedgerClosed)`.
3. **Action Dispatch**:
   - `ActionKind::Freeze`:
     - Validate `event.amount_cents == 0` (`REQ-5`); otherwise return `Err(EscrowError::InvalidAmount(event.amount_cents))`.
     - Validate `ledger.state == EscrowState::Funded` (`REQ-6`, `REQ-8`); otherwise return `Err(EscrowError::InvalidStateTransition { state: ledger.state, action: event.action })`.
     - Transition `state` to `EscrowState::Frozen` and append `event.event_id.clone()` to `applied_event_ids`.
   - `ActionKind::Unfreeze`:
     - Validate `event.amount_cents == 0` (`REQ-5`); otherwise return `Err(EscrowError::InvalidAmount(event.amount_cents))`.
     - Validate `ledger.state == EscrowState::Frozen` (`REQ-7`, `REQ-8`); otherwise return `Err(EscrowError::InvalidStateTransition { state: ledger.state, action: event.action })`.
     - Transition `state` to `EscrowState::Funded` and append `event.event_id.clone()` to `applied_event_ids`.
   - `ActionKind::Release` | `ActionKind::Refund`:
     - Validate `ledger.state == EscrowState::Funded` (`REQ-9`); otherwise return `Err(EscrowError::InvalidStateTransition { state: ledger.state, action: event.action })`.
     - Validate `event.amount_cents >= 1 && event.amount_cents <= ledger.held_cents` (`REQ-10`); otherwise return `Err(EscrowError::InvalidAmount(event.amount_cents))`.
     - Perform checked arithmetic (`REQ-11`, `REQ-12`) to update balances and auto-close when `new_held == 0`.

---

## 4. Algorithms

### 4.1 `open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>`

1. If `principal_cents <= 0`, return `Err(EscrowError::InvalidPrincipal(principal_cents))` (`REQ-2`).
2. Otherwise (`REQ-1`), construct and return:
   ```rust
   Ok(EscrowLedger {
       principal_cents,
       held_cents: principal_cents,
       released_cents: 0,
       refunded_cents: 0,
       state: EscrowState::Funded,
       applied_event_ids: Vec::new(),
   })
   ```

### 4.2 `apply_escrow_event(ledger: &EscrowLedger, event: &EscrowEvent) -> Result<EscrowLedger, EscrowError>`

1. **Idempotency**:
   ```rust
   if ledger.applied_event_ids.iter().any(|id| id == &event.event_id) {
       return Ok(ledger.clone());
   }
   ```
2. **Closed Guard**:
   ```rust
   if ledger.state == EscrowState::Closed {
       return Err(EscrowError::LedgerClosed);
   }
   ```
3. **Control Events (`Freeze` / `Unfreeze`)**:
   - Shared validation helper or unified match arm:
     - If `event.amount_cents != 0`, return `Err(EscrowError::InvalidAmount(event.amount_cents))`.
     - Determine target state from `(ledger.state, event.action)`:
       - `(EscrowState::Funded, ActionKind::Freeze) => EscrowState::Frozen`
       - `(EscrowState::Frozen, ActionKind::Unfreeze) => EscrowState::Funded`
       - `_ => return Err(EscrowError::InvalidStateTransition { state: ledger.state, action: event.action })`
     - Clone `ledger`, set `next.state = target_state`, push `event.event_id.clone()` to `next.applied_event_ids`, and return `Ok(next)`.
4. **Payout Events (`Release` / `Refund`)**:
   - If `ledger.state != EscrowState::Funded`, return `Err(EscrowError::InvalidStateTransition { state: ledger.state, action: event.action })`.
   - If `event.amount_cents < 1 || event.amount_cents > ledger.held_cents`, return `Err(EscrowError::InvalidAmount(event.amount_cents))`.
   - Compute `new_held = ledger.held_cents.checked_sub(event.amount_cents).ok_or(EscrowError::ArithmeticOverflow)?`.
   - Update the respective counter using `checked_add`:
     - For `ActionKind::Release`: `new_released = ledger.released_cents.checked_add(event.amount_cents).ok_or(EscrowError::ArithmeticOverflow)?`, `new_refunded = ledger.refunded_cents`.
     - For `ActionKind::Refund`: `new_refunded = ledger.refunded_cents.checked_add(event.amount_cents).ok_or(EscrowError::ArithmeticOverflow)?`, `new_released = ledger.released_cents`.
   - Compute `next_state = if new_held == 0 { EscrowState::Closed } else { EscrowState::Funded }`.
   - Clone `ledger`, update `held_cents`, `released_cents`, `refunded_cents`, `state`, push `event.event_id.clone()` to `applied_event_ids`, and return `Ok(next)`.

---

## 5. Error Handling Behavior

| Condition | Returned Error |
| --- | --- |
| `open_escrow(p)` with `p <= 0` | `Err(EscrowError::InvalidPrincipal(p))` |
| Non-duplicate event on `EscrowState::Closed` | `Err(EscrowError::LedgerClosed)` |
| `Freeze` or `Unfreeze` with `amount_cents != 0` | `Err(EscrowError::InvalidAmount(amount_cents))` |
| `Freeze` while `Frozen`, or `Unfreeze` while `Funded` | `Err(EscrowError::InvalidStateTransition { state, action })` |
| `Release` or `Refund` while `Frozen` | `Err(EscrowError::InvalidStateTransition { state: EscrowState::Frozen, action })` |
| `Release` or `Refund` with `amount_cents < 1` or `> held_cents` | `Err(EscrowError::InvalidAmount(amount_cents))` |
| Any `checked_add` / `checked_sub` returning `None` | `Err(EscrowError::ArithmeticOverflow)` |

- Note: If a `Closed` ledger receives a non-duplicate event, `LedgerClosed` is returned before checking action-specific rules.
- Note: If a `Funded` or `Frozen` ledger receives a duplicate `event_id`—even if the payload differs—idempotency (`REQ-3`) returns `Ok(ledger.clone())` immediately.

---

## 6. Verification Plan (`tests/escrow_test.rs`)

Integration tests in `tests/escrow_test.rs` will cover:

1. **Opening Escrows (`REQ-1`, `REQ-2`)**: Positive principal initializes fields accurately; `0` and negative principals (`-1`, `-500`, `i64::MIN`) return `Err(EscrowError::InvalidPrincipal(_))`.
2. **Partial & Full Payouts (`REQ-10`, `REQ-11`)**: Partial `Release` + remaining `Refund` (and vice versa) conserve `held_cents + released_cents + refunded_cents == principal_cents` and transition to `Closed` only when `held_cents == 0`.
3. **Payout Bounds & State Restrictions (`REQ-9`, `REQ-10`)**: Reject `amount_cents <= 0` and `amount_cents > held_cents`; reject `Release`/`Refund` in `Frozen` and `Closed` states.
4. **Freeze / Unfreeze Lifecycle (`REQ-5`, `REQ-6`, `REQ-7`, `REQ-8`)**: `Freeze` from `Funded` -> `Frozen`, `Unfreeze` from `Frozen` -> `Funded`, non-zero amounts rejected, invalid state transitions (`Freeze` on `Frozen`, `Unfreeze` on `Funded`) rejected.
5. **Idempotency Across All States (`REQ-3`)**: Duplicate `event_id` returns `Ok(ledger.clone())` in `Funded`, `Frozen`, and `Closed` states without duplicating `applied_event_ids` or altering balances.
6. **Closed Ledger Immutability (`REQ-4`)**: Any non-duplicate event (`Release`, `Refund`, `Freeze`, `Unfreeze`) on a `Closed` ledger returns `Err(EscrowError::LedgerClosed)`.
7. **Overflow Protection (`REQ-12`)**: `i64::MAX` principal and large checked operations execute without panicking.