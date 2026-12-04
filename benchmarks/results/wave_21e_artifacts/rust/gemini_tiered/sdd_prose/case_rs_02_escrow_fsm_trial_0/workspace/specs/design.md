# Design Document: `escrow_rs` Escrow Ledger Crate

## 1. Architecture & Crate Layout

`escrow_rs` is a zero-dependency Rust 2024 library crate implementing a pure-functional, deterministic escrow state machine with exact `i64` integer cent arithmetic.

### File Layout

- `Cargo.toml` — Package manifest (`name = "escrow_rs"`, `edition = "2024"`, no external runtime dependencies).
- `src/lib.rs` — Public data model (`EscrowState`, `ActionKind`, `EscrowEvent`, `EscrowLedger`, `EscrowError`), trait implementations (`Display`, `Error`), public functions (`open_escrow`, `apply_escrow_event`), and cohesive private helpers.
- `tests/escrow_test.rs` — Integration test suite verifying all EARS requirements (`REQ-01` through `REQ-13`), acceptance scenarios, error variants, and edge cases.

### Design Principles

- **Pure-Functional Transitions**: `apply_escrow_event` borrows `&EscrowLedger` and `&EscrowEvent` immutably and returns a new `EscrowLedger` on success, leaving the caller's ledger untouched (`REQ-13`).
- **Panic-Free Library Code**: `src/lib.rs` contains zero calls to `unwrap()`, `expect()`, `panic!`, unchecked indexing, or unchecked arithmetic (`REQ-13`).
- **Exact Integer Arithmetic**: All monetary fields use `i64` cents with `checked_sub` and `checked_add`. Floating-point types (`f32`/`f64`) are never used (`REQ-12`).
- **Idempotency-First Evaluation**: Duplicate `event_id` detection runs before state or payload validation so replays succeed identically in `Funded`, `Frozen`, and `Closed` states (`REQ-03`).

---

## 2. Public API Specification (`src/lib.rs`)

All public types, fields, derives, and function signatures match `spec.md` verbatim:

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
    EscrowFrozen,
    InvalidAmount(i64),
    ArithmeticOverflow,
}

pub fn open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>;

pub fn apply_escrow_event(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError>;
```

### Trait Implementations

- `impl fmt::Display for EscrowError`: Produces clear, non-panicking human-readable messages for each variant:
  - `InvalidPrincipal(cents)` -> `"invalid escrow principal: {cents} cents (must be > 0)"`
  - `EscrowClosed` -> `"escrow is closed and cannot accept new events"`
  - `EscrowFrozen` -> `"escrow is frozen and cannot process payouts"`
  - `InvalidAmount(cents)` -> `"invalid event amount: {cents} cents"`
  - `ArithmeticOverflow` -> `"arithmetic overflow while updating escrow balances"`
- `impl Error for EscrowError {}` (standard library error compatibility).

---

## 3. State Machine & Transition Matrix

### Evaluation Order in `apply_escrow_event`

1. **Idempotency Check (`REQ-03`)**:
   - Check `ledger.applied_event_ids.iter().any(|id| id == &event.event_id)`.
   - If `true`, return `Ok(ledger.clone())` immediately, regardless of `ledger.state`, `event.action`, or `event.amount_cents`.
2. **Terminal State Guard (`REQ-04`)**:
   - If `ledger.state == EscrowState::Closed`, return `Err(EscrowError::EscrowClosed)` for every `ActionKind`.
3. **Action Dispatch**:
   - **`ActionKind::Freeze` / `ActionKind::Unfreeze` (`REQ-05`, `REQ-06`, `REQ-07`)**:
     - Require `event.amount_cents == 0`; otherwise return `Err(EscrowError::InvalidAmount(event.amount_cents))`.
     - Target state is `EscrowState::Frozen` for `Freeze`, `EscrowState::Funded` for `Unfreeze`.
     - Preserve all cent fields unchanged; append `event.event_id.clone()` to `applied_event_ids`.
   - **`ActionKind::Release` / `ActionKind::Refund` (`REQ-08`, `REQ-09`, `REQ-10`, `REQ-11`)**:
     - Require `ledger.state == EscrowState::Funded`; if `EscrowState::Frozen`, return `Err(EscrowError::EscrowFrozen)`.
     - Require `1 <= event.amount_cents && event.amount_cents <= ledger.held_cents`; otherwise return `Err(EscrowError::InvalidAmount(event.amount_cents))`.
     - Execute checked arithmetic payout helper.

### State Transition Table (Non-Duplicate `event_id`)

| Current State | Action | Precondition | Next State | Balance Change | Error on Violation |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `Closed` | Any | — | — | — | `EscrowError::EscrowClosed` |
| `Funded` / `Frozen` | `Freeze` | `amount_cents == 0` | `Frozen` | None | `EscrowError::InvalidAmount(amount)` |
| `Funded` / `Frozen` | `Unfreeze` | `amount_cents == 0` | `Funded` | None | `EscrowError::InvalidAmount(amount)` |
| `Frozen` | `Release` / `Refund` | — | — | — | `EscrowError::EscrowFrozen` |
| `Funded` | `Release` | `1 <= amount <= held` | `Closed` if `held - amount == 0` else `Funded` | `held -= amount`, `released += amount` | `InvalidAmount(amount)` or `ArithmeticOverflow` |
| `Funded` | `Refund` | `1 <= amount <= held` | `Closed` if `held - amount == 0` else `Funded` | `held -= amount`, `refunded += amount` | `InvalidAmount(amount)` or `ArithmeticOverflow` |

---

## 4. Algorithms & Internal Helpers

### 4.1 `open_escrow(principal_cents: i64)`

1. Validate `principal_cents > 0`; if `principal_cents <= 0`, return `Err(EscrowError::InvalidPrincipal(principal_cents))` (`REQ-01`).
2. Construct and return `Ok(EscrowLedger { principal_cents, held_cents: principal_cents, released_cents: 0, refunded_cents: 0, state: EscrowState::Funded, applied_event_ids: Vec::new() })` (`REQ-02`).

### 4.2 Private Helper: `apply_control_transition`

```rust
fn apply_control_transition(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
    target_state: EscrowState,
) -> Result<EscrowLedger, EscrowError>
```

1. If `event.amount_cents != 0`, return `Err(EscrowError::InvalidAmount(event.amount_cents))`.
2. Clone `ledger` into `next`, set `next.state = target_state`, push `event.event_id.clone()` to `next.applied_event_ids`, and return `Ok(next)`.

### 4.3 Private Helper: `apply_payout`

```rust
fn apply_payout(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
    is_release: bool,
) -> Result<EscrowLedger, EscrowError>
```

1. If `ledger.state == EscrowState::Frozen`, return `Err(EscrowError::EscrowFrozen)`.
2. If `event.amount_cents < 1 || event.amount_cents > ledger.held_cents`, return `Err(EscrowError::InvalidAmount(event.amount_cents))`.
3. Compute `next_held = ledger.held_cents.checked_sub(event.amount_cents).ok_or(EscrowError::ArithmeticOverflow)?`.
4. Compute `(next_released, next_refunded)`:
   - When `is_release` is `true`: `(ledger.released_cents.checked_add(event.amount_cents).ok_or(EscrowError::ArithmeticOverflow)?, ledger.refunded_cents)`.
   - When `is_release` is `false`: `(ledger.released_cents, ledger.refunded_cents.checked_add(event.amount_cents).ok_or(EscrowError::ArithmeticOverflow)?)`.
5. Determine `next_state = if next_held == 0 { EscrowState::Closed } else { EscrowState::Funded }`.
6. Clone `ledger.applied_event_ids`, push `event.event_id.clone()`, and return `Ok(EscrowLedger { principal_cents: ledger.principal_cents, held_cents: next_held, released_cents: next_released, refunded_cents: next_refunded, state: next_state, applied_event_ids })`.

### 4.4 Monetary Conservation Invariant (`REQ-12`)

For any valid `EscrowLedger` originating from `open_escrow`:
- **Base case**: `held_cents + released_cents + refunded_cents == principal_cents + 0 + 0 == principal_cents`.
- **Control transitions (`Freeze`/`Unfreeze`) & Idempotent replays**: Cent fields are copied verbatim, preserving the sum.
- **Payout transitions (`Release`/`Refund`)**: Subtracting `a` from `held_cents` and adding `a` to either `released_cents` or `refunded_cents` preserves `(held - a) + (released + a) + refunded == principal_cents` (or symmetrically for `refunded`).
- **Overflow protection**: Even for manually constructed `EscrowLedger` structs with extreme `i64` values (e.g., `released_cents == i64::MAX`), `checked_sub` and `checked_add` return `Err(EscrowError::ArithmeticOverflow)` instead of wrapping or panicking.

### 4.5 Complexity

- `open_escrow`: `O(1)` time and space.
- `apply_escrow_event`: `O(N)` time and space where `N = ledger.applied_event_ids.len()` (linear scan for duplicate `event_id` and cloning `applied_event_ids` for pure-functional return).

---

## 5. Error-Handling Summary

| Error Variant | Trigger Condition | Requirement |
| :--- | :--- | :--- |
| `EscrowError::InvalidPrincipal(v)` | `open_escrow(v)` with `v <= 0` | `REQ-01` |
| `EscrowError::EscrowClosed` | Non-duplicate event when `ledger.state == EscrowState::Closed` | `REQ-04`, `REQ-08` |
| `EscrowError::EscrowFrozen` | Non-duplicate `Release` or `Refund` when `ledger.state == EscrowState::Frozen` | `REQ-08` |
| `EscrowError::InvalidAmount(v)` | Non-duplicate `Freeze`/`Unfreeze` with `v != 0`, or `Release`/`Refund` on `Funded` with `v < 1` or `v > held_cents` | `REQ-05`, `REQ-09` |
| `EscrowError::ArithmeticOverflow` | `checked_sub` or `checked_add` overflow on `i64` balances | `REQ-12` |

---

## 6. Verification & Test Plan (`tests/escrow_test.rs`)

Integration tests will validate:
1. **Opening (`REQ-01`, `REQ-02`)**: Positive principal initializes `Funded` ledger with conservation; `0`, `-1`, `i64::MIN` return `Err(EscrowError::InvalidPrincipal(_))`.
2. **Partial & Full Payouts (`REQ-10`, `REQ-11`, `REQ-12`)**: Partial `Release` and `Refund` keep state `Funded`; final payout draining `held_cents` to `0` transitions to `Closed`; conservation invariant holds at every step.
3. **Payout Amount Bounds (`REQ-09`)**: `0`, negative amounts, and `held_cents + 1` return `Err(EscrowError::InvalidAmount(_))`.
4. **Freeze / Unfreeze Lifecycle (`REQ-05`, `REQ-06`, `REQ-07`, `REQ-08`)**: `Freeze` blocks `Release`/`Refund` with `EscrowError::EscrowFrozen`; `Unfreeze` restores `Funded` and allows payouts; non-zero amount on `Freeze`/`Unfreeze` returns `Err(EscrowError::InvalidAmount(_))`; repeated `Freeze` while `Frozen` or `Unfreeze` while `Funded` with `amount_cents == 0` succeeds and records `event_id`.
5. **Closed Immutability (`REQ-04`)**: Every `ActionKind` with a new `event_id` on a `Closed` ledger returns `Err(EscrowError::EscrowClosed)`.
6. **Idempotent Replay (`REQ-03`)**: Replaying an existing `event_id` in `Funded`, `Frozen`, and `Closed` states—even with altered `action` or `amount_cents`—returns `Ok(ledger.clone())` unchanged.
7. **Immutability, Overflow & Trait Safety (`REQ-12`, `REQ-13`)**: Input `&EscrowLedger` is unchanged after calls; manually crafted overflow ledger returns `Err(EscrowError::ArithmeticOverflow)`; `EscrowError` implements `Display` and `std::error::Error`.
