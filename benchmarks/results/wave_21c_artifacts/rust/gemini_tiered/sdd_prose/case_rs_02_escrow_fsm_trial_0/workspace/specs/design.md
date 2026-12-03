# Design Document: `escrow_rs`

## 1. Architecture Overview

`escrow_rs` is a zero-dependency Rust 2024 edition library crate implementing a pure-functional, deterministic escrow ledger state machine with exact `i64` integer cent arithmetic.

### Crate Layout

```
escrow_rs/
├── Cargo.toml           # Crate manifest (name = "escrow_rs", edition = "2024", no external deps)
├── src/
│   └── lib.rs           # Public API types, error traits, open_escrow, apply_escrow_event, internal helpers
└── tests/
    └── escrow_test.rs   # Integration tests covering REQ-01..REQ-14, invariants, and edge cases
```

### Design Principles
- **Pure Functional State Transitions**: `apply_escrow_event` borrows `&EscrowLedger` and `&EscrowEvent` and produces a newly allocated `EscrowLedger` on success without mutating inputs.
- **Exact Integer Arithmetic**: All monetary values use `i64` cents with `checked_add` and `checked_sub`. Floating-point types (`f32`, `f64`) are never used.
- **Panic-Free Library Code**: `src/lib.rs` contains no `unwrap()`, `expect()`, `panic!()`, `todo!()`, `unimplemented!()`, or unchecked indexing. All fallible operations propagate `Result<T, EscrowError>`.
- **Cohesive Decomposition**: `apply_escrow_event` delegates transition logic to focused private helper functions (`apply_state_toggle` and `apply_payout`) so validation precedence and arithmetic remain concise and easy to audit.

---

## 2. Public API Definitions (`src/lib.rs`)

All public types and functions are exported at the crate root (`src/lib.rs`) matching `spec.md` verbatim:

```rust
use std::error::Error;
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
    EscrowClosed,
    InvalidState {
        state: EscrowState,
        action: ActionKind,
    },
    InvalidAmount {
        action: ActionKind,
        amount_cents: i64,
        held_cents: i64,
    },
    ArithmeticOverflow,
}

pub fn open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>;

pub fn apply_escrow_event(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError>;
```

### Error Trait Implementations

`EscrowError` implements `std::fmt::Display` and `std::error::Error`:
- `EscrowError::InvalidPrincipal(amount)` -> `"invalid escrow principal: {amount} cents (must be > 0)"`
- `EscrowError::EscrowClosed` -> `"escrow is closed and cannot accept new events"`
- `EscrowError::InvalidState { state, action }` -> `"action {action:?} is not permitted while escrow is in state {state:?}"`
- `EscrowError::InvalidAmount { action, amount_cents, held_cents }` -> `"invalid amount {amount_cents} cents for action {action:?} with {held_cents} cents held"`
- `EscrowError::ArithmeticOverflow` -> `"integer arithmetic overflow while updating escrow balances"`

```rust
impl Error for EscrowError {}
```

---

## 3. State Machine & Transition Matrix

### States
- `Funded`: Escrow holds positive funds (`held_cents > 0`) and accepts `Release`, `Refund`, and `Freeze`.
- `Frozen`: Escrow holds positive funds (`held_cents > 0`), blocks payouts, and accepts only `Unfreeze`.
- `Closed`: Terminal state (`held_cents == 0`); rejects all non-duplicate events.

### Transition Table (for non-duplicate `event_id`)

| Current `state` | `action` | Amount Constraint | Next `state` | Error on Violation |
| :--- | :--- | :--- | :--- | :--- |
| `Closed` | Any | N/A | — | `EscrowError::EscrowClosed` |
| `Funded` | `Freeze` | `amount_cents == 0` | `Frozen` | `InvalidAmount` if `amount_cents != 0` |
| `Frozen` | `Freeze` | `amount_cents == 0` | — | `InvalidAmount` if `amount_cents != 0`, else `InvalidState` |
| `Frozen` | `Unfreeze` | `amount_cents == 0` | `Funded` | `InvalidAmount` if `amount_cents != 0` |
| `Funded` | `Unfreeze` | `amount_cents == 0` | — | `InvalidAmount` if `amount_cents != 0`, else `InvalidState` |
| `Frozen` | `Release` / `Refund` | N/A | — | `EscrowError::InvalidState` |
| `Funded` | `Release` / `Refund` | `1 <= amount_cents <= held_cents` | `Closed` if `new_held == 0` else `Funded` | `InvalidAmount` or `ArithmeticOverflow` |

> **Note on `Freeze`/`Unfreeze` validation order**: Checking `event.amount_cents != 0` before checking `Funded`/`Frozen` state ensures that non-zero `Freeze` or `Unfreeze` events in either `Funded` or `Frozen` state consistently return `EscrowError::InvalidAmount` (satisfying REQ-05 and the acceptance scenario), while zero-amount disallowed transitions return `EscrowError::InvalidState` (REQ-07, REQ-09).

---

## 4. Algorithms & Control Flow

### 4.1 `open_escrow(principal_cents: i64)`
1. Validate `principal_cents > 0`; if `principal_cents <= 0`, return `Err(EscrowError::InvalidPrincipal(principal_cents))` (REQ-01).
2. Construct and return `Ok(EscrowLedger { principal_cents, held_cents: principal_cents, released_cents: 0, refunded_cents: 0, state: EscrowState::Funded, applied_event_ids: Vec::new() })` (REQ-02).

### 4.2 `apply_escrow_event(ledger: &EscrowLedger, event: &EscrowEvent)`
Strict evaluation precedence:

1. **Idempotency Deduplication (REQ-03)**:
   - Check `ledger.applied_event_ids.iter().any(|id| id == &event.event_id)`.
   - If `true`, immediately return `Ok(ledger.clone())` regardless of `ledger.state` (`Funded`, `Frozen`, or `Closed`) and without appending a duplicate `event_id`.
2. **Terminal Closed Guard (REQ-04)**:
   - If `ledger.state == EscrowState::Closed`, return `Err(EscrowError::EscrowClosed)` for every `ActionKind`.
3. **Action Dispatch**:
   - `ActionKind::Freeze` -> `apply_state_toggle(ledger, event, EscrowState::Funded, EscrowState::Frozen)`
   - `ActionKind::Unfreeze` -> `apply_state_toggle(ledger, event, EscrowState::Frozen, EscrowState::Funded)`
   - `ActionKind::Release` | `ActionKind::Refund` -> `apply_payout(ledger, event)`

### 4.3 Internal Helper: `apply_state_toggle`
```rust
fn apply_state_toggle(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
    required_state: EscrowState,
    next_state: EscrowState,
) -> Result<EscrowLedger, EscrowError>
```
1. If `event.amount_cents != 0`, return `Err(EscrowError::InvalidAmount { action: event.action, amount_cents: event.amount_cents, held_cents: ledger.held_cents })` (REQ-05).
2. If `ledger.state != required_state`, return `Err(EscrowError::InvalidState { state: ledger.state, action: event.action })` (REQ-07, REQ-09).
3. Clone `ledger`, set `state = next_state`, push `event.event_id.clone()` to `applied_event_ids`, and return `Ok(updated)` (REQ-06, REQ-08).

### 4.4 Internal Helper: `apply_payout`
```rust
fn apply_payout(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError>
```
1. If `ledger.state != EscrowState::Funded`, return `Err(EscrowError::InvalidState { state: ledger.state, action: event.action })` (REQ-10).
2. If `event.amount_cents < 1 || event.amount_cents > ledger.held_cents`, return `Err(EscrowError::InvalidAmount { action: event.action, amount_cents: event.amount_cents, held_cents: ledger.held_cents })` (REQ-11).
3. Compute updated balances using checked `i64` arithmetic (REQ-12, REQ-13, REQ-14):
   - `let new_held = ledger.held_cents.checked_sub(event.amount_cents).ok_or(EscrowError::ArithmeticOverflow)?;`
   - Match `event.action`:
     - `ActionKind::Release` -> `(ledger.released_cents.checked_add(event.amount_cents).ok_or(EscrowError::ArithmeticOverflow)?, ledger.refunded_cents)`
     - `ActionKind::Refund` -> `(ledger.released_cents, ledger.refunded_cents.checked_add(event.amount_cents).ok_or(EscrowError::ArithmeticOverflow)?)`
     - Other arms are unreachable here (or return `InvalidState` defensively without `unreachable!()` / `panic!()`).
4. Determine next state: `let new_state = if new_held == 0 { EscrowState::Closed } else { EscrowState::Funded };`.
5. Clone `ledger.applied_event_ids` and push `event.event_id.clone()`.
6. Return `Ok(EscrowLedger { principal_cents: ledger.principal_cents, held_cents: new_held, released_cents: new_released, refunded_cents: new_refunded, state: new_state, applied_event_ids })`.

---

## 5. Invariant Preservation & Edge Cases

1. **Exact Conservation (`held + released + refunded == principal`)**:
   - Base case: `open_escrow(p)` sets `held = p, released = 0, refunded = 0`, so `p + 0 + 0 == p`.
   - Inductive step: `Freeze`/`Unfreeze` leave balances unchanged; `Release`/`Refund` subtract `a` from `held` and add `a` to `released` or `refunded`, conserving the sum exactly.
2. **Closure Biconditional (`state == Closed <=> held_cents == 0`)**:
   - `open_escrow` requires `principal_cents > 0`, so initial `held_cents > 0` and `state == Funded`.
   - `apply_payout` transitions to `Closed` if and only if `new_held == 0`, and stays `Funded` otherwise.
3. **Overflow Protection on External/Manual Struct Construction**:
   - Because `EscrowLedger` fields are `pub`, a caller could construct a ledger with `released_cents = i64::MAX` and `held_cents = 10`. Checked `checked_add` and `checked_sub` catch this and return `Err(EscrowError::ArithmeticOverflow)` instead of panicking or wrapping.
4. **Zero-Panic Guarantee**:
   - Even defensive fallback branches return `Err(...)` rather than calling `unreachable!()`.

---

## 6. Verification & Test Plan (`tests/escrow_test.rs`)

The integration test suite under `tests/escrow_test.rs` will verify all requirements and edge cases using `cargo test`:

- **Opening (`REQ-01`, `REQ-02`)**: Valid positive principal (`1`, `10_000`, `i64::MAX`); invalid principals (`0`, `-1`, `-500`, `i64::MIN`).
- **Payouts & Closure (`REQ-11`, `REQ-12`, `REQ-13`)**: Partial release, partial refund, interleaved release + refund closing the escrow, full single-step release/refund, out-of-bounds amounts (`0`, `-10`, `held + 1`), exact cent conservation invariant.
- **Freeze / Unfreeze (`REQ-05`..`REQ-10`)**: `Funded -> Frozen -> Funded`, blocking `Release`/`Refund` while `Frozen`, rejecting `Freeze` while `Frozen`, rejecting `Unfreeze` while `Funded`, rejecting non-zero `amount_cents` (`1`, `-1`) for `Freeze` and `Unfreeze` in both `Funded` and `Frozen` states.
- **Idempotency (`REQ-03`)**: Replaying previously applied `event_id`s in `Funded`, `Frozen`, and `Closed` states returns `Ok(ledger.clone())` with no duplicate IDs appended, even if the replayed event carries a different action or amount.
- **Closed State (`REQ-04`)**: Rejecting new `Release`, `Refund`, `Freeze`, and `Unfreeze` events on a `Closed` ledger with `Err(EscrowError::EscrowClosed)`.
- **Overflow (`REQ-14`)**: Constructed ledger with `released_cents = i64::MAX` / `refunded_cents = i64::MAX` and `held_cents = 10` returns `Err(EscrowError::ArithmeticOverflow)`.
- **Purity & Error Traits**: Verify original `EscrowLedger` is untouched after `apply_escrow_event`, and verify `Display` and `std::error::Error` implementations for every `EscrowError` variant.
