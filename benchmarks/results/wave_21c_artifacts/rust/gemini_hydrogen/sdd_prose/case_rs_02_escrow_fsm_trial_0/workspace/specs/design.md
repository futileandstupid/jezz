# design.md
# Architecture & Design: `escrow_rs`

## 1. Module Architecture & Crate Layout

`escrow_rs` is a pure-Rust library crate targeting **Rust 2024 edition** with zero external runtime dependencies. All monetary values use exact signed 64-bit integer cents (`i64`), avoiding floating-point arithmetic (`f32`/`f64`) completely.

### File Layout
- `Cargo.toml`: Crate manifest (`name = "escrow_rs"`, `edition = "2024"`).
- `src/lib.rs`: Public domain types (`EscrowState`, `ActionKind`, `EscrowEvent`, `EscrowLedger`, `EscrowError`) and pure state-transition functions (`open_escrow`, `apply_escrow_event`), plus private helper functions for payout and control-event transitions.
- `tests/escrow_test.rs`: Integration test suite exercising all EARS requirements (`REQ-1` through `REQ-8`) and acceptance scenarios.

### Architectural Principles
1. **Immutable-Style Functional Transitions**: `open_escrow` constructs a new `EscrowLedger`, and `apply_escrow_event` borrows `&EscrowLedger` and `&EscrowEvent` and returns a new `Result<EscrowLedger, EscrowError>` without mutating inputs.
2. **No Panics in Library Code**: `src/lib.rs` contains zero calls to `unwrap()`, `expect()`, or `panic!()`, and uses checked integer arithmetic (`checked_sub`, `checked_add`) mapped to `EscrowError`.
3. **Exact Conservation Invariant**: For every valid `EscrowLedger` produced by the public API:
   - `principal_cents > 0`
   - `held_cents >= 0`, `released_cents >= 0`, `refunded_cents >= 0`
   - `held_cents + released_cents + refunded_cents == principal_cents`
   - `state == EscrowState::Closed` if and only if `held_cents == 0`

---

## 2. Exact Public API Definitions

All public types and functions in `src/lib.rs` preserve the exact names, derives, fields, and signatures from `spec.md`:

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
    InvalidPrincipal,
    ClosedState,
    FrozenState,
    InvalidStateTransition,
    InvalidAmount,
}

pub fn open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>;

pub fn apply_escrow_event(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError>;
```

`EscrowError` also implements `std::fmt::Display` and `std::error::Error` so callers can propagate or log errors idiomatically without altering variant names or `PartialEq` semantics.

---

## 3. Algorithms & State Machine

### 3.1 `open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>`
1. Validate `principal_cents > 0`. If `principal_cents <= 0`, return `Err(EscrowError::InvalidPrincipal)` (`REQ-1`).
2. Construct and return `Ok(EscrowLedger { ... })` with:
   - `principal_cents`
   - `held_cents: principal_cents`
   - `released_cents: 0`
   - `refunded_cents: 0`
   - `state: EscrowState::Funded`
   - `applied_event_ids: Vec::new()`

### 3.2 `apply_escrow_event(ledger: &EscrowLedger, event: &EscrowEvent) -> Result<EscrowLedger, EscrowError>`

Evaluation order is strictly defined so that idempotency takes precedence over all state/amount checks:

1. **Idempotency Check (`REQ-2`)**:
   - Search `ledger.applied_event_ids` for `event.event_id` (`ledger.applied_event_ids.iter().any(|id| id == &event.event_id)`).
   - If found, immediately return `Ok(ledger.clone())` unchanged, regardless of whether `ledger.state` is `Funded`, `Frozen`, or `Closed`.

2. **Closed State Guard (`REQ-3`)**:
   - If `ledger.state == EscrowState::Closed`, return `Err(EscrowError::ClosedState)`.

3. **Action Dispatch (`REQ-4`, `REQ-5`, `REQ-6`, `REQ-7`)**:
   Match on `(ledger.state, event.action)`:
   - **Control Events (`ActionKind::Freeze`, `ActionKind::Unfreeze`)**:
     - First validate `event.amount_cents == 0`. If `event.amount_cents != 0`, return `Err(EscrowError::InvalidAmount)` (`REQ-4`).
     - `(EscrowState::Funded, ActionKind::Freeze)` -> clone `ledger`, set `state = EscrowState::Frozen`, push `event.event_id.clone()` to `applied_event_ids`, return `Ok(next)` (`REQ-5`).
     - `(EscrowState::Frozen, ActionKind::Unfreeze)` -> clone `ledger`, set `state = EscrowState::Funded`, push `event.event_id.clone()` to `applied_event_ids`, return `Ok(next)` (`REQ-5`).
     - `(EscrowState::Frozen, ActionKind::Freeze)` or `(EscrowState::Funded, ActionKind::Unfreeze)` -> return `Err(EscrowError::InvalidStateTransition)` (`REQ-5`).
   - **Payout Events (`ActionKind::Release`, `ActionKind::Refund`)**:
     - If `ledger.state == EscrowState::Frozen`, return `Err(EscrowError::FrozenState)` (`REQ-6`).
     - When `ledger.state == EscrowState::Funded`, delegate to a shared internal helper `apply_payout(ledger, event)`:
       1. Validate `event.amount_cents >= 1 && event.amount_cents <= ledger.held_cents`; otherwise return `Err(EscrowError::InvalidAmount)` (`REQ-6`).
       2. Compute `new_held = ledger.held_cents.checked_sub(event.amount_cents).ok_or(EscrowError::InvalidAmount)?`.
       3. Update the target accumulator using `checked_add(event.amount_cents)`:
          - `ActionKind::Release` -> `released_cents`
          - `ActionKind::Refund` -> `refunded_cents`
          (Overflow maps to `Err(EscrowError::InvalidAmount)`.)
       4. Determine next state: `if new_held == 0 { EscrowState::Closed } else { EscrowState::Funded }` (`REQ-7`).
       5. Append `event.event_id.clone()` to `applied_event_ids` and return `Ok(next)`.

### State Transition Diagram

```text
open_escrow(>0) ──► [Funded]
                      │   ▲
     Freeze (0)       │   │ Unfreeze (0)
                      ▼   │
                    [Frozen]

[Funded] ──Release/Refund (1..held)──► held > 0 ? [Funded] : [Closed]
```

---

## 4. Error-Handling Behavior

| Condition | Error Variant | Requirement |
| --- | --- | --- |
| `open_escrow(principal_cents)` with `principal_cents <= 0` | `EscrowError::InvalidPrincipal` | `REQ-1` |
| Non-duplicate event applied when `state == EscrowState::Closed` | `EscrowError::ClosedState` | `REQ-3` |
| `Freeze` or `Unfreeze` with `amount_cents != 0` | `EscrowError::InvalidAmount` | `REQ-4` |
| `Freeze` on `Frozen`, or `Unfreeze` on `Funded` | `EscrowError::InvalidStateTransition` | `REQ-5` |
| `Release` or `Refund` when `state == EscrowState::Frozen` | `EscrowError::FrozenState` | `REQ-6` |
| `Release` or `Refund` with `amount_cents <= 0` or `amount_cents > held_cents` | `EscrowError::InvalidAmount` | `REQ-6` |
| Checked integer overflow/underflow | `EscrowError::InvalidAmount` | `REQ-8` |

---

## 5. Verification Strategy (`tests/escrow_test.rs`)

Integration tests in `tests/escrow_test.rs` will verify:
1. Opening valid escrows (`principal_cents > 0`) and rejecting `0` and negative principals (`EscrowError::InvalidPrincipal`).
2. Partial `Release` and full `Refund` sequences verifying exact balance conservation (`held_cents + released_cents + refunded_cents == principal_cents`) and automatic transition to `EscrowState::Closed` when `held_cents == 0`.
3. Idempotent replay of an already-applied `event_id` in `Funded`, `Frozen`, and `Closed` states, returning `Ok(ledger.clone())` unchanged.
4. Rejection of new (non-duplicate) events on a `Closed` ledger (`EscrowError::ClosedState`).
5. `Freeze` / `Unfreeze` transitions, blocking payouts while `Frozen` (`EscrowError::FrozenState`), rejecting `Freeze` on `Frozen` and `Unfreeze` on `Funded` (`EscrowError::InvalidStateTransition`), and rejecting non-zero `Freeze`/`Unfreeze` amounts (`EscrowError::InvalidAmount`).
6. Rejection of out-of-bounds payout amounts (`0`, negative, or `> held_cents`) with `EscrowError::InvalidAmount`.