# Design Document: `escrow_rs` — Deterministic Integer-Cent Escrow Ledger

## 1. Architectural Overview

`escrow_rs` is a pure, zero-dependency Rust library crate targeting the **Rust 2024 edition**. It models an immutable-input, deterministic escrow state machine operating exclusively on exact `i64` integer cent values. Every state transition takes a shared reference `&EscrowLedger` and `&EscrowEvent`, validates invariants in a strict precedence order, performs checked integer arithmetic, and returns a new `EscrowLedger` or a strongly typed `EscrowError`.

### Design Principles
- **Specification Primacy**: All public enums, structs, fields, error variants, and function signatures match `spec.md` verbatim.
- **Zero Panics & Zero Floats**: No `unwrap()`, `expect()`, `panic!`, `todo!`, or floating-point types (`f32`/`f64`) exist anywhere in library code. All arithmetic uses `i64::checked_add` and `i64::checked_sub`.
- **Pure Functional Transitions**: `apply_escrow_event` never mutates its `&EscrowLedger` argument; failures leave the caller's state untouched.
- **Strict Conservation Invariant**: Every reachable `EscrowLedger` created through the public API satisfies:
  - `principal_cents > 0`
  - `held_cents >= 0`, `released_cents >= 0`, `refunded_cents >= 0`
  - `held_cents + released_cents + refunded_cents == principal_cents`
  - `state == EscrowState::Closed` if and only if `held_cents == 0`

---

## 2. Crate & Module Structure

```
escrow_rs/
├── Cargo.toml            # package name = "escrow_rs", edition = "2024", zero external dependencies
├── src/
│   └── lib.rs            # Public domain types, EscrowError (+ Display/Error), open_escrow, apply_escrow_event, internal helpers
└── tests/
    └── escrow_test.rs    # Integration #[test] suite covering all requirements and edge cases
```

### `Cargo.toml` Specification
```toml
[package]
name = "escrow_rs"
version = "0.1.0"
edition = "2024"
```

Keeping all library logic in `src/lib.rs` with small, cohesive private helper functions preserves simplicity and avoids unnecessary module fragmentation for a focused domain kernel.

---

## 3. Authoritative Public API Definitions (`src/lib.rs`)

### 3.1 Domain Types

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
```

### 3.2 Error Type & Trait Implementations

```rust
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum EscrowError {
    InvalidPrincipal(i64),
    LedgerClosed,
    InvalidAmount {
        action: ActionKind,
        amount_cents: i64,
        held_cents: i64,
    },
    InvalidStateTransition {
        state: EscrowState,
        action: ActionKind,
    },
    ArithmeticOverflow,
}
```

- `impl fmt::Display for EscrowError`: Formats a clear, deterministic human-readable diagnostic for each variant:
  - `InvalidPrincipal(p)` -> `"invalid escrow principal: {p} cents (must be > 0)"`
  - `LedgerClosed` -> `"escrow ledger is closed and cannot accept new events"`
  - `InvalidAmount { action, amount_cents, held_cents }` -> `"invalid amount {amount_cents} cents for action {action:?} with {held_cents} cents held"`
  - `InvalidStateTransition { state, action }` -> `"invalid state transition: cannot apply {action:?} in state {state:?}"`
  - `ArithmeticOverflow` -> `"integer arithmetic overflow while updating escrow balances"`
- `impl Error for EscrowError {}`: Standard error trait implementation for interoperability with `?` and error-handling ecosystems.

### 3.3 Public Functions

```rust
pub fn open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>

pub fn apply_escrow_event(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError>
```

---

## 4. State Machine & Transition Matrix

### 4.1 Valid Lifecycle Transitions

```text
                 Freeze (amount == 0)
             ┌───────────────────────────┐
             ▼                           │
          [Funded] ◄───────────────── [Frozen]
             │       Unfreeze (amount == 0)
             │
             ├── Release / Refund (1 <= amount < held_cents) ──► [Funded]
             │
             └── Release / Refund (amount == held_cents) ──────► [Closed] (terminal)
```

### 4.2 Decision Table (Non-Duplicate `event_id`)

| Current `state` | `action` | `amount_cents` Condition | Outcome |
|---|---|---|---|
| Any (`Funded`, `Frozen`, `Closed`) | Any | *(Duplicate `event_id`)* | `Ok(ledger.clone())` (checked before all other rules) |
| `Closed` | Any | Any | `Err(EscrowError::LedgerClosed)` |
| `Funded` | `Freeze` | `!= 0` | `Err(EscrowError::InvalidAmount { action, amount_cents, held_cents })` |
| `Funded` | `Freeze` | `== 0` | `Ok` -> `state = Frozen`, append `event_id` |
| `Frozen` | `Freeze` | `!= 0` | `Err(EscrowError::InvalidAmount { action, amount_cents, held_cents })` |
| `Frozen` | `Freeze` | `== 0` | `Err(EscrowError::InvalidStateTransition { state: Frozen, action: Freeze })` |
| `Frozen` | `Unfreeze` | `!= 0` | `Err(EscrowError::InvalidAmount { action, amount_cents, held_cents })` |
| `Frozen` | `Unfreeze` | `== 0` | `Ok` -> `state = Funded`, append `event_id` |
| `Funded` | `Unfreeze` | `!= 0` | `Err(EscrowError::InvalidAmount { action, amount_cents, held_cents })` |
| `Funded` | `Unfreeze` | `== 0` | `Err(EscrowError::InvalidStateTransition { state: Funded, action: Unfreeze })` |
| `Frozen` | `Release` / `Refund` | Any | `Err(EscrowError::InvalidStateTransition { state: Frozen, action })` |
| `Funded` | `Release` / `Refund` | `< 1` or `> held_cents` | `Err(EscrowError::InvalidAmount { action, amount_cents, held_cents })` |
| `Funded` | `Release` | `1..=held_cents` | `Ok` -> `held_cents -= amount`, `released_cents += amount`, `state = if held == 0 { Closed } else { Funded }`, append `event_id` |
| `Funded` | `Refund` | `1..=held_cents` | `Ok` -> `held_cents -= amount`, `refunded_cents += amount`, `state = if held == 0 { Closed } else { Funded }`, append `event_id` |

---

## 5. Algorithms & Control Flow

### 5.1 `open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>`

1. Validate `principal_cents > 0`. If `principal_cents <= 0`, return `Err(EscrowError::InvalidPrincipal(principal_cents))` (REQ-01).
2. Construct and return `Ok(EscrowLedger { principal_cents, held_cents: principal_cents, released_cents: 0, refunded_cents: 0, state: EscrowState::Funded, applied_event_ids: Vec::new() })` (REQ-02).

### 5.2 `apply_escrow_event(ledger: &EscrowLedger, event: &EscrowEvent) -> Result<EscrowLedger, EscrowError>`

The function executes a deterministic, ordered pipeline:

1. **Idempotency Check (REQ-03)**:
   - Check `ledger.applied_event_ids.iter().any(|id| id == &event.event_id)`.
   - If found, immediately return `Ok(ledger.clone())` without evaluating state or amount guards. This guarantees idempotency across `Funded`, `Frozen`, and `Closed` states.

2. **Terminal Closed Guard (REQ-04)**:
   - If `ledger.state == EscrowState::Closed`, return `Err(EscrowError::LedgerClosed)`.

3. **Action Dispatch**:
   - **`ActionKind::Freeze` | `ActionKind::Unfreeze`** -> delegate to private helper `apply_control_action(ledger, event)`:
     - If `event.amount_cents != 0`, return `Err(EscrowError::InvalidAmount { action: event.action, amount_cents: event.amount_cents, held_cents: ledger.held_cents })` (REQ-05).
     - Match `(ledger.state, event.action)`:
       - `(EscrowState::Funded, ActionKind::Freeze)` => `next_state = EscrowState::Frozen` (REQ-06)
       - `(EscrowState::Frozen, ActionKind::Unfreeze)` => `next_state = EscrowState::Funded` (REQ-08)
       - `(state, action)` => return `Err(EscrowError::InvalidStateTransition { state, action })` (REQ-07, REQ-09)
     - Clone `ledger`, set `state = next_state`, push `event.event_id.clone()` to `applied_event_ids`, and return `Ok(next)`.
   - **`ActionKind::Release` | `ActionKind::Refund`** -> delegate to private helper `apply_payout_action(ledger, event)`:
     - If `ledger.state != EscrowState::Funded`, return `Err(EscrowError::InvalidStateTransition { state: ledger.state, action: event.action })` (REQ-10).
     - If `event.amount_cents < 1 || event.amount_cents > ledger.held_cents`, return `Err(EscrowError::InvalidAmount { action: event.action, amount_cents: event.amount_cents, held_cents: ledger.held_cents })` (REQ-11).
     - Compute `next_held = ledger.held_cents.checked_sub(event.amount_cents).ok_or(EscrowError::ArithmeticOverflow)?` (REQ-15).
     - Compute updated payout bucket:
       - For `ActionKind::Release`: `next_released = ledger.released_cents.checked_add(event.amount_cents).ok_or(EscrowError::ArithmeticOverflow)?`, `next_refunded = ledger.refunded_cents` (REQ-12).
       - For `ActionKind::Refund`: `next_refunded = ledger.refunded_cents.checked_add(event.amount_cents).ok_or(EscrowError::ArithmeticOverflow)?`, `next_released = ledger.released_cents` (REQ-13).
     - Compute `next_state = if next_held == 0 { EscrowState::Closed } else { EscrowState::Funded }`.
     - Clone `ledger.applied_event_ids`, append `event.event_id.clone()`, and return `Ok(EscrowLedger { principal_cents: ledger.principal_cents, held_cents: next_held, released_cents: next_released, refunded_cents: next_refunded, state: next_state, applied_event_ids })`.

### 5.3 Complexity & Bounds
- **Time Complexity**: $O(N)$ per event where $N = \text{applied\_event\_ids.len()}$ due to linear membership scan and `Vec<String>` cloning; no unbounded loops or recursion.
- **Space Complexity**: $O(N)$ for the returned `EscrowLedger`.

---

## 6. Error Handling & Safety Guarantees

| Error Variant | Trigger Condition | Mutation Impact |
|---|---|---|
| `EscrowError::InvalidPrincipal(v)` | `open_escrow(v)` with `v <= 0` (including `0`, `-1`, `i64::MIN`) | No ledger created |
| `EscrowError::LedgerClosed` | Non-duplicate event applied when `ledger.state == EscrowState::Closed` | Caller ledger untouched |
| `EscrowError::InvalidAmount { action, amount_cents, held_cents }` | `Freeze`/`Unfreeze` with `amount_cents != 0` (on non-closed ledger); or `Release`/`Refund` on `Funded` ledger with `amount_cents < 1` or `amount_cents > held_cents` | Caller ledger untouched |
| `EscrowError::InvalidStateTransition { state, action }` | `Freeze` when `Frozen` (with `amount_cents == 0`), `Unfreeze` when `Funded` (with `amount_cents == 0`), or `Release`/`Refund` when `Frozen` | Caller ledger untouched |
| `EscrowError::ArithmeticOverflow` | `checked_sub` or `checked_add` returns `None` (defensive guard against externally constructed extreme `EscrowLedger` values such as `released_cents == i64::MAX`) | Caller ledger untouched |

### Panic-Free Guarantee
- No indexing (`slice[i]`), no `.unwrap()`, no `.expect()`, no `panic!()`, and no unchecked `+`/`-` operators in `src/lib.rs`.
- All integer transitions use `checked_sub` and `checked_add` mapped to `EscrowError::ArithmeticOverflow`.

---

## 7. Verification Strategy (`tests/escrow_test.rs`)

Integration tests in `tests/escrow_test.rs` will verify all public types, traits, requirements (`REQ-01` through `REQ-16`), and acceptance scenarios:

1. **Initialization (`REQ-01`, `REQ-02`)**:
   - Positive principals (`1`, `10_000`, `i64::MAX`) produce `Funded` ledgers with zero released/refunded and empty `applied_event_ids`.
   - Non-positive principals (`0`, `-1`, `-500`, `i64::MIN`) return `Err(EscrowError::InvalidPrincipal(v))`.
2. **Payouts & Auto-Close (`REQ-12`, `REQ-13`, `REQ-14`)**:
   - Partial `Release` + remaining `Refund` (and vice versa) strictly conserve `held_cents + released_cents + refunded_cents == principal_cents` and transition to `Closed` only when `held_cents == 0`.
   - Single full `Release` or single full `Refund` transitions directly from `Funded` to `Closed`.
3. **Idempotency Across All States (`REQ-03`)**:
   - Replaying an already-applied `event_id` in `Funded`, `Frozen`, and `Closed` states returns `Ok(ledger.clone())` without altering balances, state, or `applied_event_ids`.
4. **Freeze / Unfreeze Lifecycle (`REQ-05`–`REQ-10`)**:
   - `Freeze` on `Funded` with `0` cents transitions to `Frozen`.
   - `Release` and `Refund` while `Frozen` return `Err(EscrowError::InvalidStateTransition { .. })`.
   - `Unfreeze` on `Frozen` with `0` cents restores `Funded` and re-enables payouts.
   - Non-zero amounts on `Freeze` / `Unfreeze` return `Err(EscrowError::InvalidAmount { .. })`.
   - Redundant `Freeze` on `Frozen` and `Unfreeze` on `Funded` return `Err(EscrowError::InvalidStateTransition { .. })`.
5. **Out-of-Range Payout Amounts (`REQ-11`)**:
   - `Release` and `Refund` with `0`, `-50`, and `held_cents + 1` return `Err(EscrowError::InvalidAmount { .. })`.
6. **Terminal Closed Enforcement (`REQ-04`)**:
   - New `Release`, `Refund`, `Freeze`, and `Unfreeze` events on a `Closed` ledger all return `Err(EscrowError::LedgerClosed)`.
7. **Checked Arithmetic Overflow & Immutability (`REQ-15`, `REQ-16`)**:
   - Externally constructed `EscrowLedger` with `released_cents = i64::MAX` or `refunded_cents = i64::MAX` returns `Err(EscrowError::ArithmeticOverflow)` instead of panicking or wrapping.
   - Input `&EscrowLedger` remains identical before and after both `Ok` and `Err` calls.
   - `EscrowError` implements `std::fmt::Display` and `std::error::Error` with non-empty formatted messages for every variant.
